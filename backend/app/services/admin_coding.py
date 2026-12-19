"""Reviewing scored coding sessions (D331): the queue, one session in full (focus events, gaps,
saved versions, every test's verdict, similarity matches side by side), mark reviewed, and void
with a fresh authenticator code. Every action is audited."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.coding_types import CodingStatus
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.db.context import DbContext
from app.db.session import open_session
from app.models.coding import ChallengeSolution, CodingAttempt, CodingAttemptSnapshot
from app.models.content import CodingChallenge
from app.models.identity import User
from app.models.profiles import Skill
from app.models.reviews import FlagRule, IntegrityFlag
from app.schemas.admin_coding import (
    SessionDetail,
    SessionItem,
    SimilarityMatch,
    SnapshotItem,
    SnapshotOut,
    TestVerdict,
    VoidIn,
)
from app.services import coding_void
from app.services.context import Ctx, require_step_up

MAX_LIST = 200


def _ended_by(a: CodingAttempt) -> str | None:
    if a.status is CodingStatus.IN_PROGRESS:
        return None
    return a.terminated_reason.value if a.terminated_reason else "SUBMITTED"


def _item(a: CodingAttempt, name: str, skill: str, challenge: str) -> dict[str, Any]:
    return {
        "attempt_id": a.id, "candidate_id": a.user_id, "candidate_name": name, "skill": skill,
        "challenge": challenge, "status": a.status.value, "started_at": a.started_at,
        "submitted_at": a.submitted_at, "score": a.score, "ended_by": _ended_by(a),
        "flagged": a.flagged, "focus_leaves": a.focus_leaves,
        "offline_seconds": a.offline_seconds, "large_inserts": a.large_inserts,
        "reviewed_at": a.admin_reviewed_at, "voided": a.voided_at is not None,
    }  # fmt: skip


def _rows() -> Any:
    return (
        select(CodingAttempt, User.display_name, Skill.name, CodingChallenge.title)
        .join(User, User.id == CodingAttempt.user_id)
        .join(Skill, Skill.id == CodingAttempt.skill_id)
        .join(CodingChallenge, CodingChallenge.id == CodingAttempt.challenge_id)
        .where(CodingAttempt.scored.is_(True))
    )


async def sessions(ctx: Ctx, *, flagged: bool | None, skill_id: uuid.UUID | None
                   ) -> list[SessionItem]:  # fmt: skip
    """`GET /admin/coding-attempts`: newest first."""
    authorize(ctx.principal, "admin.coding.read")
    q = _rows()
    if flagged is not None:
        q = q.where(CodingAttempt.flagged.is_(flagged))
    if skill_id is not None:
        q = q.where(CodingAttempt.skill_id == skill_id)
    q = q.order_by(CodingAttempt.started_at.desc(), CodingAttempt.id).limit(MAX_LIST)
    return [SessionItem(**_item(*r)) for r in (await ctx.db.execute(q)).all()]


async def _matches(db: AsyncSession, a: CodingAttempt) -> list[SimilarityMatch]:
    out = []
    flags = await db.scalars(
        select(IntegrityFlag)
        .where(IntegrityFlag.rule == FlagRule.CODE_SIMILARITY,
               IntegrityFlag.details["attempt_id"].astext == str(a.id))
        .order_by(IntegrityFlag.created_at, IntegrityFlag.id)
    )  # fmt: skip
    for f in flags.all():
        other_id = f.details.get("other_attempt_id")
        other = await db.get(CodingAttempt, uuid.UUID(str(other_id))) if other_id else None
        author = await db.get(User, other.user_id) if other else None
        reference = None if other_id else await db.get(ChallengeSolution, a.challenge_id)
        source = other.source if other else reference.source if reference else None
        out.append(SimilarityMatch.model_validate({
            "flag_id": f.id, "status": f.status.value, "similarity": f.details["similarity"],
            "reference": other_id is None, "other_attempt_id": other_id,
            "other_name": author.display_name if author else None,
            "other_submitted_at": other.submitted_at if other else None, "other_source": source,
        }))  # fmt: skip
    return out


async def detail(ctx: Ctx, attempt_id: uuid.UUID) -> SessionDetail:
    """`GET /admin/coding-attempts/{id}`."""
    authorize(ctx.principal, "admin.coding.read")
    row = (
        await ctx.db.execute(
            _rows().where(CodingAttempt.id == attempt_id).execution_options(populate_existing=True)
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError
    a, _name, _skill, _title = row
    challenge = await ctx.db.get_one(CodingChallenge, a.challenge_id)
    saved = await ctx.db.execute(
        select(CodingAttemptSnapshot.seq, CodingAttemptSnapshot.at)
        .where(CodingAttemptSnapshot.attempt_id == a.id)
        .order_by(CodingAttemptSnapshot.seq)
    )
    results = [(False, r) for r in a.sample_results] + [(True, r) for r in a.hidden_results]
    return SessionDetail(
        **_item(*row), language_id=challenge.language_id, deadline_at=a.deadline_at,
        extra_time_seconds=a.extra_time_seconds, passed=a.passed, total=a.total,
        focus_events=list(a.focus_events), connection_gaps=a.connection_gaps,
        paste_blocked=a.paste_blocked, source=a.source, compile_output=a.compile_output,
        tests=sorted((TestVerdict(ordinal=r["ordinal"], hidden=hidden, verdict=r["verdict"],
                                  time_ms=r["time_ms"], memory_kb=r["memory_kb"])
                      for hidden, r in results), key=lambda t: t.ordinal),
        snapshots=[SnapshotItem(seq=s.seq, at=s.at) for s in saved.all()],
        matches=await _matches(ctx.db, a), void_reason=a.void_reason,
        can_void=a.judged_at is not None and a.voided_at is None,
    )  # fmt: skip


async def snapshot(ctx: Ctx, attempt_id: uuid.UUID, seq: int) -> SnapshotOut:
    """`GET /admin/coding-attempts/{id}/snapshots/{seq}`: one saved version, for the replay."""
    authorize(ctx.principal, "admin.coding.read")
    s = await ctx.db.scalar(
        select(CodingAttemptSnapshot).where(
            CodingAttemptSnapshot.attempt_id == attempt_id, CodingAttemptSnapshot.seq == seq
        )
    )
    if s is None:
        raise NotFoundError
    return SnapshotOut(seq=s.seq, at=s.at, source=s.source)


async def mark_reviewed(ctx: Ctx, attempt_id: uuid.UUID) -> SessionDetail:
    """`POST …/review`: an admin looked. Repeating it changes nothing."""
    authorize(ctx.principal, "admin.coding.review")
    async with open_session(DbContext.system(), job=True) as db:
        a = await db.scalar(
            select(CodingAttempt)
            .where(CodingAttempt.id == attempt_id, CodingAttempt.scored.is_(True))
            .with_for_update()
        )
        if a is None:
            raise NotFoundError
        if a.judged_at is None:
            raise DomainError("This session isn't finished yet.", code=ErrorCode.INVALID_STATE)
        if a.admin_reviewed_at is None:
            a.admin_reviewed_at, a.admin_reviewed_by = ctx.now, ctx.uid
            await write_audit(
                db, action="coding_session.review", entity_type="coding_attempt",
                entity_id=attempt_id, actor_id=ctx.uid, actor_role=ctx.principal.role,
            )  # fmt: skip
        await db.commit()
    return await detail(ctx, attempt_id)


async def void(ctx: Ctx, attempt_id: uuid.UUID, body: VoidIn) -> SessionDetail:
    """`POST …/void` (step-up): the score stops counting and the developer may start again now."""
    authorize(ctx.principal, "admin.coding.void")
    require_step_up(ctx)
    voided = await coding_void.void_in(
        ctx.db, attempt_id, body.reason, admin_id=ctx.uid, now=ctx.now
    )
    if voided is None:
        raise DomainError(
            "Only a finished session that wasn't voided before can be voided.",
            code=ErrorCode.INVALID_STATE,
        )
    await ctx.db.commit()
    await coding_void.tell(voided)
    return await detail(ctx, attempt_id)
