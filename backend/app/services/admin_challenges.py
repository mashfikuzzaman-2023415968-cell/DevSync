"""Coding challenges for admins (spec §7.2, §13.5 screen 53; D281, D312, D313, D327, D345).

A challenge is created inactive. It goes live only with a list of tests that is allowed as a set
(`problem_with_tests`) and a reference solution that passed every one of them: the job
`coding.verify` stores the hash of the tests it proved, and activation compares it with the tests
as they are now. What a score means can't change afterwards: while a challenge is active, or a
session on it is open or being judged, everything that decides a score is locked.

Hidden tests and the reference solution are admin-only (RLS); no audit entry or log holds them.
"""

from __future__ import annotations

import hmac
import uuid
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, exists, select

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.coding_rules import (
    CODING_LANGUAGES,
    CPU_LIMIT_MS,
    MEMORY_LIMIT_KB,
    JudgeCase,
    Judged,
    hash_of_tests,
    problem_with_tests,
)
from app.core.coding_types import CodingStatus
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.logging import get_logger
from app.db.context import DbContext
from app.db.session import open_session
from app.models.coding import ChallengeSolution, ChallengeTest, CodingAttempt
from app.models.content import CodingChallenge
from app.models.profiles import Skill
from app.schemas.admin_challenges import (
    ChallengeIn,
    ChallengeOut,
    ChallengePatch,
    CheckedTest,
    SolutionOut,
    TestIn,
    TestOut,
    VerificationOut,
)
from app.schemas.jobs import JobRef
from app.services import job_records, judging
from app.services.context import Ctx

log = get_logger(__name__)
VERIFY_JOB = "coding.verify"
UNFINISHED = (CodingStatus.IN_PROGRESS, CodingStatus.QUEUED, CodingStatus.RUNNING)
# D345: changing one of these changes what a score means, so it also ends the verification.
SCORING_FIELDS = frozenset(
    {"purpose", "statement_md", "language_id", "starter_code", "time_limit_ms", "memory_limit_kb"}
)


def _in_session() -> Any:
    """A scored session on this challenge that is open or being judged."""
    return exists().where(
        CodingAttempt.challenge_id == CodingChallenge.id,
        CodingAttempt.scored.is_(True),
        CodingAttempt.status.in_(UNFINISHED),
    )


async def _tests(db: Any, cid: uuid.UUID) -> list[ChallengeTest]:
    return list(await db.scalars(select(ChallengeTest).where(ChallengeTest.challenge_id == cid)
                                 .order_by(ChallengeTest.position)))  # fmt: skip


def _hash(tests: Sequence[ChallengeTest]) -> str:
    return hash_of_tests([(t.stdin, t.expected_stdout, t.hidden) for t in tests])


def _is_verified(solution: ChallengeSolution | None, tests: Sequence[ChallengeTest]) -> bool:
    proven = solution.verified_tests_hash if solution is not None else None
    return proven is not None and hmac.compare_digest(proven, _hash(tests))


def _out(c: CodingChallenge, skill: str, tests: Sequence[ChallengeTest],
         solution: ChallengeSolution | None, in_session: bool) -> ChallengeOut:  # fmt: skip
    return ChallengeOut(
        id=c.id, skill_id=c.skill_id, skill=skill, title=c.title, statement_md=c.statement_md,
        language_id=c.language_id, starter_code=c.starter_code, time_limit_ms=c.time_limit_ms,
        memory_limit_kb=c.memory_limit_kb, purpose=c.purpose, duration_minutes=c.duration_minutes,
        active=c.active, samples=sum(not t.hidden for t in tests),
        hidden=sum(t.hidden for t in tests), has_solution=solution is not None,
        verified=_is_verified(solution, tests), locked=c.active or in_session,
        updated_at=c.updated_at,
    )  # fmt: skip


async def challenges(ctx: Ctx) -> list[ChallengeOut]:
    """`GET /admin/coding-challenges`: every challenge, with what it still needs to go live."""
    authorize(ctx.principal, "admin.content.read")
    rows = (await ctx.db.execute(select(CodingChallenge, Skill.name, _in_session())
                                 .join(Skill, Skill.id == CodingChallenge.skill_id)
                                 .order_by(Skill.name, CodingChallenge.title,
                                           CodingChallenge.id))).all()  # fmt: skip
    by_challenge: dict[uuid.UUID, list[ChallengeTest]] = {}
    for t in await ctx.db.scalars(select(ChallengeTest).order_by(ChallengeTest.position)):
        by_challenge.setdefault(t.challenge_id, []).append(t)
    solutions = {s.challenge_id: s for s in await ctx.db.scalars(select(ChallengeSolution))}
    return [_out(c, n, by_challenge.get(c.id, []), solutions.get(c.id), busy)
            for c, n, busy in rows]  # fmt: skip


async def _one(ctx: Ctx, cid: uuid.UUID) -> ChallengeOut:
    row = (await ctx.db.execute(select(CodingChallenge, Skill.name, _in_session())
                                .join(Skill, Skill.id == CodingChallenge.skill_id)
                                .where(CodingChallenge.id == cid)
                                .execution_options(populate_existing=True))).first()  # fmt: skip
    if row is None:
        raise NotFoundError
    return _out(
        row[0],
        row[1],
        await _tests(ctx.db, cid),
        await ctx.db.get(ChallengeSolution, cid, populate_existing=True),
        row[2],
    )


async def _locked(ctx: Ctx, cid: uuid.UUID) -> CodingChallenge:
    """The challenge, locked: starting a session takes a share lock on the same row, so no
    session can start while one of these changes is in progress."""
    c = await ctx.db.scalar(select(CodingChallenge).where(CodingChallenge.id == cid)
                            .with_for_update())  # fmt: skip
    if c is None:
        raise NotFoundError
    return c


async def _require_editable(ctx: Ctx, c: CodingChallenge) -> None:
    if c.active:
        raise DomainError("Deactivate this challenge first. A score must always mean the same "
                          "tests.", code=ErrorCode.INVALID_STATE)  # fmt: skip
    busy = await ctx.db.scalar(select(_in_session()).select_from(CodingChallenge)
                               .where(CodingChallenge.id == c.id))  # fmt: skip
    if busy:
        raise DomainError("A developer's session on this challenge isn't finished. Try again "
                          "when it is.", code=ErrorCode.INVALID_STATE)  # fmt: skip


async def _unverify(ctx: Ctx, cid: uuid.UUID) -> None:
    solution = await ctx.db.get(ChallengeSolution, cid)
    if solution is not None:
        solution.verified_tests_hash = solution.verified_at = solution.last_check = None


async def _audit(ctx: Ctx, action: str, cid: uuid.UUID) -> None:
    await write_audit(ctx.db, action=f"challenge.{action}", entity_type="coding_challenge",
                      entity_id=cid, actor_id=ctx.uid, actor_role="ADMIN")  # fmt: skip


async def create(ctx: Ctx, body: ChallengeIn) -> ChallengeOut:
    """`POST /admin/coding-challenges`: inactive, without tests."""
    authorize(ctx.principal, "admin.content.update")
    if await ctx.db.get(Skill, body.skill_id) is None:
        raise DomainError("Unknown skill.", code=ErrorCode.VALIDATION_ERROR,
                          fields={"skill_id": "Unknown"})  # fmt: skip
    c = CodingChallenge(**body.model_dump(), active=False)
    ctx.db.add(c)
    await ctx.db.flush()
    await _audit(ctx, "create", c.id)
    await ctx.db.commit()
    return await _one(ctx, c.id)


async def update(ctx: Ctx, cid: uuid.UUID, body: ChallengePatch) -> ChallengeOut:
    """`PATCH /admin/coding-challenges/{id}`. The title and the duration can always change."""
    authorize(ctx.principal, "admin.content.update")
    c = await _locked(ctx, cid)
    changed = {k: v for k, v in body.model_dump(exclude_none=True).items() if getattr(c, k) != v}
    if SCORING_FIELDS & set(changed):
        await _require_editable(ctx, c)
        await _unverify(ctx, cid)
    for k, v in changed.items():
        setattr(c, k, v)
    if changed:
        await _audit(ctx, "update", cid)
    await ctx.db.commit()
    return await _one(ctx, cid)


async def tests(ctx: Ctx, cid: uuid.UUID) -> list[TestOut]:
    """`GET /admin/coding-challenges/{id}/tests`: hidden ones included."""
    authorize(ctx.principal, "admin.content.read")
    if await ctx.db.get(CodingChallenge, cid) is None:
        raise NotFoundError
    return [TestOut(position=t.position, stdin=t.stdin, expected_stdout=t.expected_stdout,
                    hidden=t.hidden) for t in await _tests(ctx.db, cid)]  # fmt: skip


async def save_tests(ctx: Ctx, cid: uuid.UUID, body: list[TestIn]) -> list[TestOut]:
    """`PUT …/tests`: the whole ordered list at once, checked as a set (D313)."""
    authorize(ctx.principal, "admin.content.update")
    c = await _locked(ctx, cid)
    await _require_editable(ctx, c)
    problem = problem_with_tests([t.hidden for t in body])
    if problem is not None:
        raise DomainError(problem, code=ErrorCode.VALIDATION_ERROR, fields={"tests": problem})
    await ctx.db.execute(delete(ChallengeTest).where(ChallengeTest.challenge_id == cid))
    ctx.db.add_all([ChallengeTest(challenge_id=cid, position=i, **t.model_dump())
                    for i, t in enumerate(body, start=1)])  # fmt: skip
    await _unverify(ctx, cid)
    await _audit(ctx, "tests", cid)
    await ctx.db.commit()
    return await tests(ctx, cid)


async def solution(ctx: Ctx, cid: uuid.UUID) -> SolutionOut:
    """`GET …/solution`: the reference solution and how its last check went."""
    authorize(ctx.principal, "admin.content.read")
    if await ctx.db.get(CodingChallenge, cid) is None:
        raise NotFoundError
    s = await ctx.db.get(ChallengeSolution, cid, populate_existing=True)
    if s is None:
        return SolutionOut(source="", verified=False, verified_at=None, last_check=None)
    return SolutionOut(
        source=s.source, verified=_is_verified(s, await _tests(ctx.db, cid)),
        verified_at=s.verified_at,
        last_check=VerificationOut.model_validate(s.last_check) if s.last_check else None,
    )  # fmt: skip


async def save_solution(ctx: Ctx, cid: uuid.UUID, source: str) -> SolutionOut:
    """`PUT …/solution`."""
    authorize(ctx.principal, "admin.content.update")
    c = await _locked(ctx, cid)
    await _require_editable(ctx, c)
    s = await ctx.db.get(ChallengeSolution, cid)
    if s is None:
        ctx.db.add(ChallengeSolution(challenge_id=cid, source=source))
    else:
        s.source = source
        await _unverify(ctx, cid)
    await _audit(ctx, "solution", cid)
    await ctx.db.commit()
    return await solution(ctx, cid)


async def request_verification(ctx: Ctx, cid: uuid.UUID) -> JobRef:
    """`POST …/verify`: run the reference solution against every test, in a job."""
    authorize(ctx.principal, "admin.content.update")
    if await ctx.db.get(CodingChallenge, cid) is None:
        raise NotFoundError
    if problem_with_tests([t.hidden for t in await _tests(ctx.db, cid)]) is not None:
        raise DomainError("Add the tests first.", code=ErrorCode.INVALID_STATE)
    if await ctx.db.get(ChallengeSolution, cid) is None:
        raise DomainError("Add the reference solution first.", code=ErrorCode.INVALID_STATE)
    await _audit(ctx, "verify", cid)
    await ctx.db.commit()
    return JobRef(job_id=await job_records.queue(VERIFY_JOB, ctx.uid, cid))


async def activate(ctx: Ctx, cid: uuid.UUID) -> ChallengeOut:
    """`POST …/activate`: only a challenge whose tests were proven goes live (D327)."""
    authorize(ctx.principal, "admin.content.update")
    c = await _locked(ctx, cid)
    problem = await _why_not_active(ctx, c)
    if problem is not None:
        raise DomainError(problem, code=ErrorCode.INVALID_STATE)
    if not c.active:
        c.active = True
        await _audit(ctx, "activate", cid)
        await ctx.db.commit()
    return await _one(ctx, cid)


async def _why_not_active(ctx: Ctx, c: CodingChallenge) -> str | None:
    skill = await ctx.db.get(Skill, c.skill_id)
    if skill is None or not skill.active:
        return "Its skill is inactive."
    if c.language_id not in CODING_LANGUAGES:
        return "Its language can't be run."
    if c.time_limit_ms > CPU_LIMIT_MS or c.memory_limit_kb > MEMORY_LIMIT_KB:
        return (f"Its limits are above what the code runner allows ({CPU_LIMIT_MS} ms, "
                f"{MEMORY_LIMIT_KB} KB).")  # fmt: skip
    found = await _tests(ctx.db, c.id)
    problem = problem_with_tests([t.hidden for t in found])
    if problem is not None:
        return problem
    if not _is_verified(await ctx.db.get(ChallengeSolution, c.id), found):
        return "Verify the reference solution against the current tests first."
    return None


async def deactivate(ctx: Ctx, cid: uuid.UUID) -> ChallengeOut:
    """`POST …/deactivate`: always allowed; open sessions go on."""
    authorize(ctx.principal, "admin.content.update")
    c = await _locked(ctx, cid)
    if c.active:
        c.active = False
        await _audit(ctx, "deactivate", cid)
        await ctx.db.commit()
    return await _one(ctx, cid)


# --------------------------------------------------------------------------- the job


async def verify(cid: uuid.UUID, now: datetime) -> bool:
    """`coding.verify`: store the hash of the tests only if every one passed, and only if neither
    the tests nor the solution changed while the code ran."""
    async with open_session(DbContext.system(), job=True) as db:
        c = await db.get(CodingChallenge, cid)
        s = await db.get(ChallengeSolution, cid)
        found = await _tests(db, cid)
        if c is None or s is None:
            return False
        source, tests_hash = s.source, _hash(found)
        stamp = c.updated_at
        cases = [JudgeCase(t.stdin, t.expected_stdout, t.hidden) for t in found]
        language, time_ms, memory_kb = c.language_id, c.time_limit_ms, c.memory_limit_kb
    judged = await judging.judge(subject=str(cid), source=source, language_id=language,
                                 cases=cases, time_limit_ms=time_ms,
                                 memory_limit_kb=memory_kb)  # fmt: skip
    async with open_session(DbContext.system(), job=True) as db:
        c = await db.scalar(select(CodingChallenge).where(CodingChallenge.id == cid)
                            .with_for_update())  # fmt: skip
        s = await db.get(ChallengeSolution, cid)
        if c is None or s is None or s.source != source or c.updated_at != stamp \
                or not hmac.compare_digest(_hash(await _tests(db, cid)), tests_hash):  # fmt: skip
            log.info("challenge_changed_while_verifying", challenge_id=str(cid))
            return False
        passed = judged.status is CodingStatus.PASSED
        s.last_check = _check(judged, now)
        if not c.active:  # a live challenge keeps the proof it went live with
            s.verified_tests_hash = tests_hash if passed else None
            s.verified_at = now if passed else None
        await db.commit()
    log.info("challenge_verified", challenge_id=str(cid), status=judged.status.value,
             verdicts=dict(Counter(o.verdict.value for o in judged.outcomes)))  # fmt: skip
    return passed


def _check(judged: Judged, now: datetime) -> dict[str, Any]:
    return VerificationOut(
        status=judged.status, at=now, compile_output=judged.compile_output or None,
        tests=[CheckedTest(position=o.position, verdict=o.verdict, time_ms=o.result.time_ms,
                           memory_kb=o.result.memory_kb) for o in judged.outcomes],
    ).model_dump(mode="json")  # fmt: skip
