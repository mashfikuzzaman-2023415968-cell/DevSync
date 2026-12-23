"""Coding challenges for developers: the list, practice, runs, and judging (D312–D314).

Every run is a row in `coding_attempts`, judged by the job `coding.judge`: untrusted code never
runs inside a web request. Rows are written only under the SYSTEM context, after the developer's
own context has decided what they may see. Hidden tests are read only inside the job.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authz import authorize
from app.core.coding_labels import JUDGE_BUSY, RUN_GOING, STATUS_LABELS
from app.core.coding_rules import (
    CODING_GRACE,
    FREE_ERRORS,
    JUDGE_ABANDONED,
    JUDGE_UNAVAILABLE,
    POOL_MIN,
    RETAKE_DAYS,
    RULES_VERSION,
    RUN_RETENTION,
    SNAPSHOT_RETENTION,
    STUCK_QUEUED,
    STUCK_RUNNING,
    JudgeCase,
    Judged,
    TestOutcome,
    normalise_output,
    score_of,
)
from app.core.coding_types import ChallengePurpose, CodingStatus
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.logging import get_logger
from app.db.context import DbContext
from app.db.session import open_session
from app.models.coding import ChallengeTest, CodingAttempt, CodingAttemptSnapshot
from app.models.content import CodingChallenge
from app.models.profiles import EvidenceSource, Skill, SkillEvidence
from app.schemas.coding import (
    AttemptQueued,
    CodeTestResult,
    CodingAttemptOut,
    CodingOverview,
    OpenSession,
    PracticeItem,
    PracticeOut,
    RunIn,
    SampleOut,
    SkillCoding,
)
from app.services import job_records, judging
from app.services.context import Ctx

log = get_logger(__name__)
JUDGE_JOB = "coding.judge"
SIMILARITY_JOB = "coding.similarity"
# Longer than the job may run (§11: 30 s): the worker that claimed the attempt is gone.
CLAIM_LEASE = timedelta(seconds=30)
OWN_INPUT = 0


async def overview(ctx: Ctx) -> CodingOverview:
    """`GET /coding-challenges`: practice challenges, and per skill whether a scored session is
    offered and from when."""
    authorize(ctx.principal, "coding.take")
    names = {s.id: s.name for s in await ctx.db.scalars(select(Skill).where(Skill.active))}
    offers = (await ctx.db.execute(select(func.coding_assessment_skills(
        ctx.now, RETAKE_DAYS, FREE_ERRORS, POOL_MIN).table_valued(
            "skill_id", "available", "next_allowed_at")))).all()  # fmt: skip
    last: dict[uuid.UUID, CodingAttempt] = {}
    for a in await ctx.db.scalars(
        select(CodingAttempt)
        .where(CodingAttempt.user_id == ctx.uid, CodingAttempt.scored.is_(True),
               CodingAttempt.score.is_not(None), CodingAttempt.voided_at.is_(None))
        .order_by(CodingAttempt.judged_at)
    ):  # fmt: skip
        last[a.skill_id] = a
    skills = [
        SkillCoding(
            skill_id=o.skill_id, skill=names[o.skill_id], available=o.available,
            next_allowed_at=o.next_allowed_at,
            last_score=last[o.skill_id].score if o.skill_id in last else None,
            last_at=last[o.skill_id].judged_at if o.skill_id in last else None,
        )
        for o in offers if o.skill_id in names
    ]  # fmt: skip
    rows = await ctx.db.execute(
        select(CodingChallenge, Skill.name)
        .join(Skill, Skill.id == CodingChallenge.skill_id)
        .where(CodingChallenge.active, CodingChallenge.purpose == ChallengePurpose.PRACTICE)
        .order_by(Skill.name, CodingChallenge.title, CodingChallenge.id)
    )
    going = await ctx.db.scalar(
        select(CodingAttempt).where(
            CodingAttempt.user_id == ctx.uid,
            CodingAttempt.status == CodingStatus.IN_PROGRESS,
            CodingAttempt.deadline_at + CODING_GRACE > ctx.now,
        )
    )
    return CodingOverview(
        open_session=None
        if going is None or going.deadline_at is None
        else OpenSession(
            attempt_id=going.id, skill=names.get(going.skill_id, ""), deadline_at=going.deadline_at
        ),
        rules_version=RULES_VERSION,
        skills=sorted(skills, key=lambda s: s.skill),
        practice=[_item(c, name) for c, name in rows.all()],
    )


def _item(c: CodingChallenge, skill: str) -> PracticeItem:
    return PracticeItem(id=c.id, title=c.title, skill=skill, language_id=c.language_id)


async def _practice(db: AsyncSession, cid: uuid.UUID) -> CodingChallenge:
    """An active practice challenge. RLS shows a developer no other kind; saying so here too
    keeps the rule when the reader's policy changes."""
    c = await db.scalar(select(CodingChallenge).where(
        CodingChallenge.id == cid, CodingChallenge.active,
        CodingChallenge.purpose == ChallengePurpose.PRACTICE))  # fmt: skip
    if c is None:
        raise NotFoundError
    return c


async def challenge(ctx: Ctx, cid: uuid.UUID) -> PracticeOut:
    """`GET /coding-challenges/{id}`: an active practice challenge with its sample tests."""
    authorize(ctx.principal, "coding.take")
    c = await _practice(ctx.db, cid)
    skill = await ctx.db.get_one(Skill, c.skill_id)
    samples = (await ctx.db.execute(select(func.coding_practice_samples(cid).table_valued(
        "ordinal", "stdin", "expected_stdout")))).all()  # fmt: skip
    return PracticeOut(
        **_item(c, skill.name).model_dump(), statement_md=c.statement_md,
        starter_code=c.starter_code, time_limit_ms=c.time_limit_ms,
        memory_limit_kb=c.memory_limit_kb,
        samples=[SampleOut(ordinal=s.ordinal, stdin=s.stdin, expected_stdout=s.expected_stdout)
                 for s in samples],
    )  # fmt: skip


async def run(ctx: Ctx, cid: uuid.UUID, body: RunIn) -> AttemptQueued:
    """`POST /coding-challenges/{id}/runs`: against the samples, or the developer's own input.
    Never scored."""
    c = await _practice(ctx.db, cid)
    return await queue_run(ctx, c.id, c.skill_id, body, session_id=None)


async def queue_run(ctx: Ctx, cid: uuid.UUID, skill_id: uuid.UUID, body: RunIn, *,
                    session_id: uuid.UUID | None) -> AttemptQueued:  # fmt: skip
    attempt = CodingAttempt(
        id=uuid.uuid4(), challenge_id=cid, skill_id=skill_id, user_id=ctx.uid,
        session_id=session_id, scored=False, status=CodingStatus.QUEUED, source=body.source,
        stdin=body.stdin, started_at=ctx.now, submitted_at=ctx.now,
    )  # fmt: skip
    async with open_session(DbContext.system(), job=True) as db:
        db.add(attempt)
        try:
            await db.commit()
        except IntegrityError:  # `uq_coding_attempts_one_run` (D312)
            await db.rollback()
            raise DomainError(RUN_GOING, code=ErrorCode.INVALID_STATE) from None
    return await send_to_judge(ctx.uid, attempt.id)


async def send_to_judge(requested_by: uuid.UUID | None, attempt_id: uuid.UUID) -> AttemptQueued:
    return AttemptQueued(
        attempt_id=attempt_id,
        job_id=await job_records.queue(JUDGE_JOB, requested_by, attempt_id),
    )


async def own_attempt(ctx: Ctx, attempt_id: uuid.UUID) -> CodingAttempt:
    """The caller's attempt, or any for an admin; everyone else's is 404."""
    attempt = await ctx.db.get(CodingAttempt, attempt_id, populate_existing=True)
    if attempt is None:
        raise NotFoundError
    authorize(ctx.principal, "coding.view", attempt)
    return attempt


def attempt_out(a: CodingAttempt, skill: str) -> CodingAttemptOut:
    """The part every attempt has; `coding_sessions` adds a session's own."""
    message = None
    if a.status is CodingStatus.ERROR:
        busy = a.error_code == JUDGE_UNAVAILABLE and not a.scored
        message = JUDGE_BUSY if busy else STATUS_LABELS[CodingStatus.ERROR]
    return CodingAttemptOut(
        id=a.id, skill=skill, scored=a.scored, status=a.status.value,
        custom_input=a.stdin is not None,
        results=[CodeTestResult.model_validate(r) for r in a.sample_results], passed=a.passed,
        total=a.total, compile_output=a.compile_output, message=message,
        submitted_at=a.submitted_at, judged_at=a.judged_at,
    )  # fmt: skip


# --------------------------------------------------------------------------- the job


async def _claim(attempt_id: uuid.UUID, now: datetime) -> CodingAttempt | None:
    """Take a queued attempt, or one whose worker died. None: someone else has it or it's done,
    so a retry never judges twice."""
    async with open_session(DbContext.system(), job=True) as db:
        a = await db.scalar(select(CodingAttempt).where(CodingAttempt.id == attempt_id)
                            .with_for_update())  # fmt: skip
        if a is None:
            return None
        dead = a.claimed_at is not None and a.claimed_at <= now - CLAIM_LEASE
        if a.status is not CodingStatus.QUEUED and not (a.status is CodingStatus.RUNNING and dead):
            return None
        a.status, a.claimed_at = CodingStatus.RUNNING, now
        await db.commit()
        db.expunge(a)
        return a


async def _cases(db: AsyncSession, a: CodingAttempt) -> list[JudgeCase]:
    """A session is judged on every test; a run on the samples, or on the developer's input."""
    if a.stdin is not None:
        return [JudgeCase(a.stdin)]
    q = select(ChallengeTest).where(ChallengeTest.challenge_id == a.challenge_id)
    if not a.scored:
        q = q.where(ChallengeTest.hidden.is_(False))
    return [JudgeCase(t.stdin, t.expected_stdout, t.hidden)
            for t in await db.scalars(q.order_by(ChallengeTest.position))]  # fmt: skip


async def judge_attempt(attempt_id: uuid.UUID, now: datetime) -> bool:
    """`coding.judge`, idempotent by attempt id. If it breaks, the attempt goes back to the queue
    so the retry can take it; the scheduled `attempts.expire` ends whatever is left behind."""
    a = await _claim(attempt_id, now)
    if a is None:
        return False
    try:
        async with open_session(DbContext.system(), job=True) as db:
            c = await db.get_one(CodingChallenge, a.challenge_id)
            cases = await _cases(db, a)
            limits = {"time_limit_ms": c.time_limit_ms, "memory_limit_kb": c.memory_limit_kb}
            language, starter = c.language_id, c.starter_code
        untouched = normalise_output(a.source) == normalise_output(starter)
        if a.scored and untouched:
            judged = Judged(CodingStatus.FAILED)  # nothing was written: 0.000 (D314)
        else:
            judged = await judging.judge(subject=str(a.id), source=a.source, language_id=language,
                                         cases=cases, **limits)  # fmt: skip
        async with open_session(DbContext.system(), job=True) as db:
            row = await _mine(db, a)
            if row is None:
                return False
            _store(row, judged, now)
            if row.scored:
                _score(db, row, judged, len(cases), now)
            compare = row.scored and judged.status is not CodingStatus.ERROR and not untouched
            await db.commit()
    except BaseException:
        await _give_back(a)
        raise
    log.info("coding_attempt_judged", attempt_id=str(a.id), status=judged.status.value)
    if compare:
        await job_records.queue(SIMILARITY_JOB, None, a.id)
    return True


async def _mine(db: AsyncSession, claim: CodingAttempt) -> CodingAttempt | None:
    """The row, locked, if this worker still holds it."""
    row = await db.scalar(select(CodingAttempt).where(
        CodingAttempt.id == claim.id, CodingAttempt.status == CodingStatus.RUNNING,
        CodingAttempt.claimed_at == claim.claimed_at).with_for_update())  # fmt: skip
    return row


async def _give_back(claim: CodingAttempt) -> None:
    async with open_session(DbContext.system(), job=True) as db:
        row = await _mine(db, claim)
        if row is not None:
            row.status, row.claimed_at = CodingStatus.QUEUED, None
            await db.commit()


def _sample(o: TestOutcome, custom: bool) -> dict[str, Any]:
    r = o.result
    return CodeTestResult(
        ordinal=OWN_INPUT if custom else o.position, verdict=o.verdict.value, time_ms=r.time_ms,
        memory_kb=r.memory_kb, stdout=r.stdout, stderr=r.stderr, truncated=r.truncated,
    ).model_dump(mode="json")  # fmt: skip


def _store(row: CodingAttempt, judged: Judged, now: datetime) -> None:
    """Of a hidden test only the verdict, time and memory are kept: its output could hold its
    input (D348)."""
    custom = row.stdin is not None
    row.status, row.judged_at, row.error_code = judged.status, now, judged.error_code
    row.compile_output = judged.compile_output or None
    row.sample_results = [_sample(o, custom) for o in judged.outcomes if not o.hidden]
    row.hidden_results = [
        {"ordinal": o.position, "verdict": o.verdict.value, "time_ms": o.result.time_ms,
         "memory_kb": o.result.memory_kb}
        for o in judged.outcomes if o.hidden
    ]  # fmt: skip
    if judged.outcomes and not custom:
        row.passed, row.total = judged.passed, len(judged.outcomes)


def _score(db: AsyncSession, row: CodingAttempt, judged: Judged, total: int, now: datetime) -> None:
    """A session's score and its evidence, in the transaction that ends it, so a retry can't add
    a second row. An ERROR is ours and leaves neither (D314)."""
    if judged.status is CodingStatus.ERROR:
        return
    row.passed, row.total = judged.passed, total
    row.score = score_of(judged.passed, total)
    db.add(SkillEvidence(user_id=row.user_id, skill_id=row.skill_id, source=EvidenceSource.CODING,
                         score=row.score, coding_attempt_id=row.id, at=now))  # fmt: skip


# --------------------------------------------------------------------------- upkeep


async def end_stuck(db: AsyncSession, now: datetime) -> int:
    """Attempts no worker will finish end as ERROR, or "one run at a time" would lock their
    developer out (D339). Part of `attempts.expire`."""
    done = await db.execute(
        update(CodingAttempt)
        .where(or_(
            (CodingAttempt.status == CodingStatus.RUNNING)
            & (CodingAttempt.claimed_at < now - STUCK_RUNNING),
            (CodingAttempt.status == CodingStatus.QUEUED)
            & (CodingAttempt.submitted_at < now - STUCK_QUEUED),
        ))
        .values(status=CodingStatus.ERROR, judged_at=now, error_code=JUDGE_ABANDONED)
    )  # fmt: skip
    await db.commit()
    return int(done.rowcount or 0)  # type: ignore[attr-defined]


async def delete_old_snapshots(db: AsyncSession, now: datetime) -> int:
    """A session's saved versions go 180 days after judging, unless it is flagged and no admin has
    looked yet (D331). Part of `lifecycle.expire`."""
    waiting = (
        CodingAttempt.flagged
        & CodingAttempt.admin_reviewed_at.is_(None)
        & CodingAttempt.voided_at.is_(None)
    )
    done = await db.execute(
        delete(CodingAttemptSnapshot).where(
            CodingAttemptSnapshot.attempt_id.in_(
                select(CodingAttempt.id).where(
                    CodingAttempt.judged_at < now - SNAPSHOT_RETENTION, ~waiting
                )
            )
        )
    )
    return int(done.rowcount or 0)  # type: ignore[attr-defined]


async def delete_old_runs(db: AsyncSession, now: datetime) -> int:
    """Runs are kept 30 days (§14.12); sessions stay, because evidence points at them."""
    done = await db.execute(delete(CodingAttempt).where(
        CodingAttempt.scored.is_(False),
        CodingAttempt.started_at < now - RUN_RETENTION))  # fmt: skip
    return int(done.rowcount or 0)  # type: ignore[attr-defined]
