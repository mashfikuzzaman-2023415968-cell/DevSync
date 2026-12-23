"""Scored coding sessions (D312–D314, D331): start, resume, autosave, leaves, one submission.

A session is a `coding_attempts` row with `scored`. The server owns the clock, the choice of the
problem and the end of the session; what the browser reports (leaves, pastes, large insertions)
only counts towards a human review, except the third leave, which the rules announce. Every write
locks the row under SYSTEM after the developer's own context has found it, and carries the
window's token, stored hashed and compared in constant time as role assessments do.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.coding_labels import NO_POOL
from app.core.coding_rules import (
    AUTOSAVES_PER_MINUTE,
    CODING_GRACE,
    CODING_LEAVE_LIMIT,
    FOCUS_EVENTS_KEPT,
    FREE_ERRORS,
    GAP,
    HEARTBEAT,
    LARGE_INSERT_FLAG,
    OFFLINE_FLAG,
    POOL_MIN,
    RETAKE_DAYS,
    RETIRED_TOKENS,
    RULES_VERSION,
    SIMILARITY_BLOCK_DAYS,
    SNAPSHOT_CAP,
)
from app.core.coding_types import ChallengePurpose, CodingStatus
from app.core.errors import DomainError, ErrorCode, NotFoundError, WindowTokenError
from app.core.logging import get_logger
from app.core.ratelimit import RateLimiter, Rule, hash_key
from app.core.redis import get_redis
from app.core.review_types import FlagRule, FlagStatus
from app.db.context import DbContext
from app.db.session import open_session
from app.models.assessment import TerminatedReason
from app.models.coding import CodingAttempt, CodingAttemptSnapshot
from app.models.content import CodingChallenge
from app.models.identity import User
from app.models.profiles import Skill
from app.models.reviews import IntegrityFlag
from app.repositories import role_assessments as role_repo
from app.repositories import skill_tests as tests_repo
from app.schemas.coding import (
    AttemptQueued,
    AutosaveIn,
    AutosaveOut,
    CodeSubmitIn,
    CodingAttemptOut,
    RunIn,
    SampleOut,
    SessionContent,
    SessionPulse,
    SessionResult,
    SessionStarted,
    SessionStartIn,
)
from app.schemas.role_assessments import FocusEventIn
from app.services import coding
from app.services.coding_void import lifts_at
from app.services.context import Ctx

log = get_logger(__name__)
TOKEN_BYTES = 32  # 256 bits
MAX_TOKEN_LENGTH = 200
CLIENT_CLOCK_WINDOW = timedelta(hours=24)


def _token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _check_token(a: CodingAttempt, token: str | None) -> None:
    if not token:
        raise WindowTokenError(code=ErrorCode.ATTEMPT_TOKEN_REQUIRED)
    given = _token_hash(token[:MAX_TOKEN_LENGTH])
    if hmac.compare_digest(given, a.attempt_token_hash or b""):
        return
    moved = any(hmac.compare_digest(given, old) for old in a.retired_token_hashes)
    raise WindowTokenError(
        code=ErrorCode.ATTEMPT_MOVED if moved else ErrorCode.ATTEMPT_TOKEN_INVALID
    )


def _overdue(a: CodingAttempt, now: datetime) -> bool:
    return a.deadline_at is not None and now > a.deadline_at + CODING_GRACE


def _closed(code: ErrorCode = ErrorCode.ATTEMPT_CLOSED) -> DomainError:
    return DomainError(code=code)


# ------------------------------------------------------------------------------- start


@dataclass(frozen=True)
class _Pick:
    challenge: CodingChallenge
    extra_seconds: int


async def _refuse_open(db: AsyncSession, ctx: Ctx) -> uuid.UUID | None:
    """One open assessment of any kind per developer (D312). Returns an own coding session whose
    time ran out: it has to be closed first."""
    mine = await db.scalar(
        select(CodingAttempt).where(
            CodingAttempt.user_id == ctx.uid, CodingAttempt.status == CodingStatus.IN_PROGRESS
        )
    )
    if mine is not None and not _overdue(mine, ctx.now):
        raise DomainError("You already have a coding session open.", code=ErrorCode.ATTEMPT_OPEN,
                          extra={"attempt_id": str(mine.id), "kind": "CODING"})  # fmt: skip
    other = await tests_repo.open_attempt_any_kind(db, ctx.uid, ctx.now,
                                                   CODING_GRACE.total_seconds())  # fmt: skip
    if other is not None:
        raise DomainError(
            code=ErrorCode.ATTEMPT_OPEN,
            extra={"attempt_id": str(other.id), "kind": other.kind.value},
        )
    return mine.id if mine is not None else None


async def _refuse_unverified(db: AsyncSession, ctx: Ctx) -> None:
    """Email and phone both verified right now (D331)."""
    user = await db.get_one(User, ctx.uid)
    if user.email_verified_at is None or user.phone_verified_at is None:
        raise DomainError(
            "Verify your email and phone number before a scored coding assessment.",
            code=ErrorCode.ROLE_NOT_ALLOWED,
        )


async def _refuse_blocked(db: AsyncSession, ctx: Ctx) -> None:
    """A confirmed CODE_SIMILARITY flag blocks new sessions for 180 days (D331)."""
    since = ctx.now - timedelta(days=SIMILARITY_BLOCK_DAYS)
    decided = await db.scalar(
        select(func.max(IntegrityFlag.decided_at)).where(
            IntegrityFlag.rule == FlagRule.CODE_SIMILARITY,
            IntegrityFlag.status == FlagStatus.CONFIRMED,
            IntegrityFlag.subject_ids.contains([ctx.uid]),
            IntegrityFlag.decided_at > since,
        )
    )
    if decided is not None:
        lifts = lifts_at(decided)
        raise DomainError(
            f"Scored coding assessments are paused for your account until {lifts:%d %b %Y}.",
            code=ErrorCode.ROLE_NOT_ALLOWED, extra={"blocked_until": lifts.isoformat()},
        )  # fmt: skip


async def _pick(db: AsyncSession, ctx: Ctx, skill_id: uuid.UUID) -> _Pick:
    """A random active problem of the skill, one this developer hasn't been shown if there is one.
    Share locks: an admin's edit waits until the session exists, and then finds it."""
    pool = list(await db.scalars(
        select(CodingChallenge)
        .where(CodingChallenge.skill_id == skill_id, CodingChallenge.active,
               CodingChallenge.purpose == ChallengePurpose.ASSESSMENT)
        .order_by(CodingChallenge.id).with_for_update(read=True)
    ))  # fmt: skip
    if len(pool) < POOL_MIN:
        raise DomainError(NO_POOL, code=ErrorCode.INVALID_STATE)
    seen = set(await db.scalars(select(CodingAttempt.challenge_id).where(
        CodingAttempt.user_id == ctx.uid, CodingAttempt.scored.is_(True))))  # fmt: skip
    choice = [c for c in pool if c.id not in seen] or pool
    c = choice[secrets.randbelow(len(choice))]
    extra = await role_repo.accommodation(db, ctx.uid)
    pct = extra.extra_time_pct if extra is not None else 0
    return _Pick(c, c.duration_minutes * 60 * pct // 100)


async def start(ctx: Ctx, body: SessionStartIn) -> SessionStarted:
    """`POST /coding-assessments`: the rules accepted, then a problem chosen by the server."""
    authorize(ctx.principal, "coding.take")
    if not body.accept_rules or body.rules_version != RULES_VERSION:
        raise DomainError(code=ErrorCode.CONSENT_REQUIRED, extra={"rules_version": RULES_VERSION})
    skill = await ctx.db.get(Skill, body.skill_id)
    if skill is None or not skill.active:
        raise NotFoundError
    async with open_session(DbContext.system(), job=True) as db:
        await _refuse_unverified(db, ctx)
        due = await _refuse_open(db, ctx)
    if due is not None:
        await _close_due(due, ctx.now)
    token = secrets.token_urlsafe(TOKEN_BYTES)
    async with open_session(DbContext.system(), job=True) as db:
        # The lock both start functions of role assessments and timed tests take (D351).
        await db.execute(select(func.pg_advisory_xact_lock(
            func.hashtextextended(f"{ctx.uid}|attempt-start", 0))))  # fmt: skip
        await _refuse_open(db, ctx)
        await _refuse_blocked(db, ctx)
        next_at = await db.scalar(select(func.coding_next_allowed(
            ctx.uid, skill.id, ctx.now, RETAKE_DAYS, FREE_ERRORS)))  # fmt: skip
        if next_at is not None and next_at > ctx.now:
            raise DomainError(
                f"You can take this assessment again from {next_at:%d %b %Y}.",
                code=ErrorCode.RETAKE_LOCKED, extra={"next_allowed_at": next_at.isoformat()},
            )  # fmt: skip
        pick = await _pick(db, ctx, skill.id)
        c = pick.challenge
        seconds = c.duration_minutes * 60 + pick.extra_seconds
        a = CodingAttempt(
            id=uuid.uuid4(), challenge_id=c.id, skill_id=skill.id, user_id=ctx.uid, scored=True,
            status=CodingStatus.IN_PROGRESS, source=c.starter_code, started_at=ctx.now,
            deadline_at=ctx.now + timedelta(seconds=seconds),
            extra_time_seconds=pick.extra_seconds, attempt_token_hash=_token_hash(token),
            consent_at=ctx.now, rules_version=RULES_VERSION, last_heartbeat_at=ctx.now,
        )  # fmt: skip
        db.add(a)
        deadline, attempt_id = a.deadline_at, a.id
        await db.flush()
        await _audit(db, "start", a.id, ctx.uid, skill_id=str(skill.id))
        try:
            await db.commit()
        except IntegrityError:  # pragma: no cover - the advisory lock serialises starts
            raise DomainError(code=ErrorCode.ATTEMPT_OPEN) from None
    if deadline is None:  # pragma: no cover - set above
        raise NotFoundError
    return SessionStarted(attempt_id=attempt_id, token=token, deadline_at=deadline)


async def _audit(db: AsyncSession, action: str, attempt_id: uuid.UUID, actor: uuid.UUID | None,
                 **after: object) -> None:  # fmt: skip
    await write_audit(
        db, action=f"coding_session.{action}", entity_type="coding_attempt",
        entity_id=attempt_id, actor_id=actor, actor_role="DEVELOPER" if actor else "SYSTEM",
        after=dict(after) or None,
    )  # fmt: skip


# ------------------------------------------------------------------------------- an open session


def _touch(a: CodingAttempt, now: datetime) -> None:
    """The time since the last sign of life; only a silence over a minute counts as a gap."""
    last = a.last_heartbeat_at or a.started_at
    silence = min(now, a.deadline_at or now) - last
    if silence > GAP:
        a.connection_gaps += 1
        a.offline_seconds += int((silence - HEARTBEAT).total_seconds())
    a.last_heartbeat_at = max(last, now)


def _close(a: CodingAttempt, now: datetime, reason: TerminatedReason | None) -> None:
    """End a session with the code it has; the judge takes it from there."""
    _touch(a, now)
    a.status, a.submitted_at, a.terminated_reason = CodingStatus.QUEUED, now, reason
    a.flagged = (
        reason is TerminatedReason.FOCUS_LIMIT
        or a.offline_seconds > OFFLINE_FLAG.total_seconds()
        or a.large_inserts >= LARGE_INSERT_FLAG
    )


async def _close_due(attempt_id: uuid.UUID, now: datetime) -> bool:
    """Time is up: the last saved code is submitted (D314)."""
    async with open_session(DbContext.system(), job=True) as db:
        a = await _lock(db, attempt_id)
        if a is None or a.status is not CodingStatus.IN_PROGRESS or not _overdue(a, now):
            return False
        _close(a, now, TerminatedReason.EXPIRED)
        owner = a.user_id
        await _audit(db, "expire", a.id, None)
        await db.commit()
    await coding.send_to_judge(owner, attempt_id)
    return True


async def _lock(db: AsyncSession, attempt_id: uuid.UUID) -> CodingAttempt | None:
    row = await db.scalar(
        select(CodingAttempt)
        .where(CodingAttempt.id == attempt_id, CodingAttempt.scored.is_(True))
        .with_for_update()
    )
    return row


@asynccontextmanager
async def _open(
    ctx: Ctx, attempt_id: uuid.UUID, token: str | None, *, resume: bool = False
) -> AsyncIterator[tuple[AsyncSession, CodingAttempt]]:
    """The caller's open session, locked, with its window's token checked. 404 when it isn't
    theirs, 403 for the token, 409 when it has ended; one whose time ran out is ended here."""
    mine = await coding.own_attempt(ctx, attempt_id)
    authorize(ctx.principal, "coding.take", mine)
    if not mine.scored:
        raise NotFoundError
    due = False
    async with open_session(DbContext.system(), job=True) as db:
        a = await _lock(db, attempt_id)
        if a is None:  # pragma: no cover - sessions are never deleted while open
            raise NotFoundError
        if a.status is not CodingStatus.IN_PROGRESS:
            raise _closed()
        if not resume:
            _check_token(a, token)
        due = _overdue(a, ctx.now)
        if not due:
            _touch(a, ctx.now)
            yield db, a
            return
    if due:
        await _close_due(attempt_id, ctx.now)
        raise _closed(ErrorCode.DEADLINE_PASSED)


async def resume(ctx: Ctx, attempt_id: uuid.UUID) -> SessionStarted:
    """`POST …/resume`: a new window token; the old window is told the session moved."""
    async with _open(ctx, attempt_id, None, resume=True) as (db, a):
        token = secrets.token_urlsafe(TOKEN_BYTES)
        old = [a.attempt_token_hash] if a.attempt_token_hash else []
        a.retired_token_hashes = [*a.retired_token_hashes, *old][-RETIRED_TOKENS:]
        a.attempt_token_hash = _token_hash(token)
        await _audit(db, "resume", a.id, ctx.uid)
        deadline = a.deadline_at
        await db.commit()
    if deadline is None:  # pragma: no cover - ck_coding_attempts_session_complete
        raise NotFoundError
    return SessionStarted(attempt_id=attempt_id, token=token, deadline_at=deadline)


async def _save(db: AsyncSession, a: CodingAttempt, source: str, now: datetime) -> None:
    """Keep the code and a snapshot of it. Unchanged code adds none. Past the cap every other
    older snapshot goes, so the history stays even (D331)."""
    if source == a.source:
        return
    a.source = source
    rows = (await db.execute(
        select(CodingAttemptSnapshot.id, CodingAttemptSnapshot.seq)
        .where(CodingAttemptSnapshot.attempt_id == a.id).order_by(CodingAttemptSnapshot.seq)
    )).all()  # fmt: skip
    if len(rows) >= SNAPSHOT_CAP:
        await db.execute(
            delete(CodingAttemptSnapshot).where(
                CodingAttemptSnapshot.id.in_([r.id for r in rows[1::2]])
            )
        )
    db.add(CodingAttemptSnapshot(attempt_id=a.id, seq=rows[-1].seq + 1 if rows else 1, at=now,
                                 source=source))  # fmt: skip


async def autosave(ctx: Ctx, attempt_id: uuid.UUID, body: AutosaveIn,
                   token: str | None) -> AutosaveOut:  # fmt: skip
    """`PUT …/autosave`, at most 6 a minute."""
    await RateLimiter(get_redis()).hit("coding_autosave", hash_key(str(ctx.uid)),
                                       [Rule(AUTOSAVES_PER_MINUTE, 60)])  # fmt: skip
    async with _open(ctx, attempt_id, token) as (db, a):
        await _save(db, a, body.source, ctx.now)
        a.paste_blocked = max(a.paste_blocked, body.paste_blocked)
        a.large_inserts = max(a.large_inserts, body.large_inserts)
        await db.commit()
    return AutosaveOut(saved_at=ctx.now)


def _client_time(value: datetime | None, now: datetime) -> str | None:
    if value is None or value.tzinfo is None or abs(value - now) > CLIENT_CLOCK_WINDOW:
        return None
    return value.isoformat()


def _pulse(a: CodingAttempt, now: datetime, status: str) -> SessionPulse:
    return SessionPulse.model_validate({
        "status": status, "focus_leaves": a.focus_leaves, "leave_limit": CODING_LEAVE_LIMIT,
        "deadline_at": a.deadline_at, "server_now": now,
    })  # fmt: skip


async def focus_event(ctx: Ctx, attempt_id: uuid.UUID, body: FocusEventIn,
                      token: str | None) -> SessionPulse:  # fmt: skip
    """One leave, counted once by its number: two warnings, then the session ends (D331)."""
    async with _open(ctx, attempt_id, token) as (db, a):
        if body.seq <= a.last_focus_seq:  # repeated or late: already counted
            await db.commit()
            return _pulse(a, ctx.now, "OPEN")
        a.last_focus_seq, a.focus_leaves = body.seq, a.focus_leaves + 1
        event = {"seq": body.seq, "type": body.type, "server_at": ctx.now.isoformat(),
                 "client_at": _client_time(body.client_at, ctx.now)}  # fmt: skip
        if body.fullscreen_supported is not None:
            event["fullscreen_supported"] = body.fullscreen_supported
        a.focus_events = [*a.focus_events, event][:FOCUS_EVENTS_KEPT]
        ended = a.focus_leaves >= CODING_LEAVE_LIMIT
        if ended:
            _close(a, ctx.now, TerminatedReason.FOCUS_LIMIT)
        await _audit(db, "terminate" if ended else "focus_leave", a.id, ctx.uid, seq=body.seq)
        pulse = _pulse(a, ctx.now, "ENDED" if ended else "WARNING")
        await db.commit()
    if ended:
        await coding.send_to_judge(ctx.uid, attempt_id)
    return pulse


async def heartbeat(ctx: Ctx, attempt_id: uuid.UUID, token: str | None) -> SessionPulse:
    async with _open(ctx, attempt_id, token) as (db, a):
        pulse = _pulse(a, ctx.now, "OPEN")
        await db.commit()
    return pulse


async def run(ctx: Ctx, cid: uuid.UUID, body: RunIn, token: str | None) -> AttemptQueued:
    """`POST /coding-challenges/{id}/runs`: on a practice challenge, or inside the caller's open
    session with `session_id`, where every run also saves the code."""
    authorize(ctx.principal, "coding.take")
    if body.session_id is None:
        return await coding.run(ctx, cid, body)
    async with _open(ctx, body.session_id, token) as (db, a):
        if a.challenge_id != cid:
            raise NotFoundError
        await _save(db, a, body.source, ctx.now)
        skill_id = a.skill_id
        await db.commit()
    return await coding.queue_run(ctx, cid, skill_id, body, session_id=body.session_id)


async def submit(ctx: Ctx, cid: uuid.UUID, body: CodeSubmitIn, token: str | None) -> AttemptQueued:
    """`POST /coding-challenges/{id}/submissions`: the one final submission."""
    async with _open(ctx, body.attempt_id, token) as (db, a):
        if a.challenge_id != cid:
            raise NotFoundError
        await _save(db, a, body.source, ctx.now)
        _close(a, ctx.now, None)
        await _audit(db, "submit", a.id, ctx.uid)
        await db.commit()
    return await coding.send_to_judge(ctx.uid, body.attempt_id)


# ------------------------------------------------------------------------------- reading


async def attempt(ctx: Ctx, attempt_id: uuid.UUID) -> CodingAttemptOut:
    """`GET /coding-attempts/{id}`: a run's result, an open session's problem (its developer
    only), or how the session ended."""
    a = await coding.own_attempt(ctx, attempt_id)
    if a.scored and a.status is CodingStatus.IN_PROGRESS and _overdue(a, ctx.now):
        await _close_due(a.id, ctx.now)
        a = await coding.own_attempt(ctx, attempt_id)
    skill = await ctx.db.get_one(Skill, a.skill_id)
    out = coding.attempt_out(a, skill.name)
    if not a.scored:
        return out
    if a.status is CodingStatus.IN_PROGRESS:
        out.content = await _content(ctx, a)
    elif a.judged_at is not None:
        out.session = await _result(a, ctx.now)
    return out


async def _content(ctx: Ctx, a: CodingAttempt) -> SessionContent | None:
    row = (await ctx.db.execute(select(func.coding_session_content(a.id).table_valued(
        "challenge_id", "title", "statement_md", "starter_code", "source", "language_id",
        "time_limit_ms", "memory_limit_kb", "tests_total", "samples")))).one_or_none()  # fmt: skip
    if row is None or a.deadline_at is None:  # an admin: the problem is its developer's to see
        return None
    return SessionContent(
        challenge_id=row.challenge_id, title=row.title, statement_md=row.statement_md,
        starter_code=row.starter_code, source=row.source, language_id=row.language_id,
        time_limit_ms=row.time_limit_ms, memory_limit_kb=row.memory_limit_kb,
        tests_total=row.tests_total, samples=[SampleOut.model_validate(s) for s in row.samples],
        deadline_at=a.deadline_at, server_now=ctx.now, focus_leaves=a.focus_leaves,
        leave_limit=CODING_LEAVE_LIMIT,
    )  # fmt: skip


async def _result(a: CodingAttempt, now: datetime) -> SessionResult:
    async with open_session(DbContext.system(), job=True) as db:
        next_at = await db.scalar(select(func.coding_next_allowed(
            a.user_id, a.skill_id, now, RETAKE_DAYS, FREE_ERRORS)))  # fmt: skip
    hidden = a.hidden_results
    return SessionResult(
        score=a.score,
        hidden_passed=sum(h["verdict"] == "PASSED" for h in hidden) if hidden else None,
        hidden_total=len(hidden) or None,
        ended_by=a.terminated_reason.value if a.terminated_reason else "SUBMITTED",
        voided=a.voided_at is not None, next_allowed_at=next_at,
    )  # fmt: skip


async def close_expired(now: datetime, limit: int = 200) -> int:
    """Part of `attempts.expire`: sessions whose time (+ grace) ran out."""
    async with open_session(DbContext.system(), job=True) as db:
        ids = list(await db.scalars(
            select(CodingAttempt.id)
            .where(CodingAttempt.status == CodingStatus.IN_PROGRESS,
                   CodingAttempt.deadline_at < now - CODING_GRACE)
            .order_by(CodingAttempt.deadline_at).limit(limit)
        ))  # fmt: skip
    return sum([await _close_due(i, now) for i in ids])
