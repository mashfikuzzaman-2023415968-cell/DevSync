"""Milestone submission and review (spec §8 Milestone, §10.2 Milestones, §13.5 screen 32; D182,
D185, D186, D189).

- **Submit** (the lead): an ACTIVE or CHANGES_REQUESTED milestone with its escrow funded (frozen by
  a split objection is fine: the work goes on, D187), a description and evidence from this
  project's tasks or files (D173). The next round; the milestone is SUBMITTED and auto-approves
  `pay.auto_approve_days` later. Unfinished tasks don't block it (they're counted).
- **Request changes** (the client): the pending round becomes CHANGES, the milestone
  CHANGES_REQUESTED with one more revision, and its countdown stops.
- **Approve** (the client, Idempotency-Key): the round APPROVED with its rating; the milestone
  APPROVED with `actual_finish` = the Asia/Dhaka date of this round's submission (review time
  never makes a team late, D185); then the release (D188) → PAID, the successors' activation,
  and — when every milestone is paid — the review window. A fresh key after a success is
  INVALID_STATE (D182).

Every write is one SYSTEM transaction with locks in one order: project → milestones (by id) →
escrows (by milestone id) → the submission → the split → balances (D202, §14.11). Racing
approvals, auto-approval or a request for changes leave exactly one outcome.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms import weeks
from app.algorithms.risks import AUTO_APPROVAL_WINDOW_HOURS
from app.core import idempotency
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.money_types import (
    AUTO_APPROVAL_RATING,
    ChangesReason,
    EscrowStatus,
    SubmissionDecision,
)
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.identity import User
from app.models.money import Escrow, MilestoneSubmission, Payout
from app.models.profiles import FileKind, StoredFile
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.models.workspace import Task, TaskEvidence, TaskStatus
from app.schemas.money import (
    ApprovalOut,
    ApproveIn,
    ChangesIn,
    PayoutForClient,
    PayoutForMember,
    PolicyOut,
    SubmissionOut,
    SubmitIn,
    UnmetCriterion,
)
from app.services import (
    activity,
    agreements,
    client_trust,
    escrow,
    money_notify,
    monitoring,
    payouts,
    platform_settings,
    reviews,
)
from app.services import workspace as wsp
from app.services.context import Ctx

SUBMITTABLE = frozenset({MilestoneStatus.ACTIVE, MilestoneStatus.CHANGES_REQUESTED})
SUBMIT_ESCROW = frozenset({EscrowStatus.FUNDED, EscrowStatus.FROZEN})
HOLDABLE = frozenset({EscrowStatus.FUNDED, EscrowStatus.FROZEN})


def may_submit(
    project: Project, milestone: Milestone, escrow_status: EscrowStatus, pending: bool
) -> bool:
    """The lead's Submit button (D199): the same conditions `submit` checks, in order."""
    return (
        project.status == ProjectStatus.IN_PROGRESS
        and milestone.status in SUBMITTABLE
        and escrow_status in SUBMIT_ESCROW
        and not pending
    )


def may_review(project: Project, milestone: Milestone, pending: bool) -> bool:
    """The client's Approve / Request changes (D199): `_check_pending`'s conditions."""
    return (
        project.status == ProjectStatus.IN_PROGRESS
        and milestone.status == MilestoneStatus.SUBMITTED
        and pending
    )


def may_request_changes(project: Project, milestone: Milestone, pending: bool) -> bool:
    """A review while the agreement still includes a revision (§25.5.3)."""
    return (
        may_review(project, milestone, pending)
        and milestone.revision_count < milestone.revisions_included
    )


def may_dispute(project: Project, milestone: Milestone, escrow_status: EscrowStatus) -> bool:
    """The client's Open dispute (D189, D199): `disputes.open_hold`'s MILESTONE_QUALITY
    conditions."""
    return (
        project.status == ProjectStatus.IN_PROGRESS
        and milestone.status == MilestoneStatus.SUBMITTED
        and escrow_status in HOLDABLE
    )


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


@dataclass
class Locked:
    project: Project
    team: Team
    milestones: dict[uuid.UUID, Milestone]
    escrows: dict[uuid.UUID, Escrow]


async def lock_project_money(db: AsyncSession, project_id: uuid.UUID) -> Locked:
    """The project, its milestones (by id) and escrows (by milestone id), locked FOR UPDATE in the
    one order every money write uses."""
    project = await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
    team = await db.scalar(select(Team).where(Team.project_id == project_id))
    if project is None or team is None:
        raise NotFoundError
    milestones = list(
        await db.scalars(
            select(Milestone)
            .where(Milestone.project_id == project_id)
            .order_by(Milestone.id)
            .with_for_update()
        )
    )
    escrows = await escrow.ensure_escrows(db, project_id, milestones)
    return Locked(project, team, {m.id: m for m in milestones}, escrows)


async def _unfinished(db: AsyncSession, milestone_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(Task)
            .where(Task.milestone_id == milestone_id, Task.status != TaskStatus.DONE)
        )
        or 0
    )


def _out(s: MilestoneSubmission, unfinished: int, now: datetime) -> SubmissionOut:
    return SubmissionOut(
        id=s.id,
        milestone_id=s.milestone_id,
        round=s.round,
        description=s.description,
        evidence_ids=list(s.evidence_ids),
        decision=s.decision.value,
        rating=s.rating,
        reason=s.reason.value if s.reason else None,
        comment=s.comment,
        third_party_components=s.third_party_components,
        unmet_criteria=[UnmetCriterion(**u) for u in s.unmet_criteria or []],
        submitted_at=s.submitted_at,
        auto_approve_at=s.auto_approve_at,
        decided_at=s.decided_at,
        auto=s.auto,
        unfinished_tasks=unfinished,
        server_time=now,
    )


async def check_evidence(db: AsyncSession, project_id: uuid.UUID, ids: list[uuid.UUID]) -> None:
    """Evidence must be this project's task evidence or live project files (D173)."""
    wanted = set(ids)
    if len(wanted) != len(ids):
        raise DomainError("Each piece of evidence once.", code=ErrorCode.VALIDATION_ERROR,
                          fields={"evidence_ids": "Repeated"})  # fmt: skip
    if not wanted:
        return
    found = set(
        await db.scalars(
            select(TaskEvidence.id).where(
                TaskEvidence.id.in_(wanted), TaskEvidence.project_id == project_id
            )
        )
    )
    found |= set(
        await db.scalars(
            select(StoredFile.id).where(
                StoredFile.id.in_(wanted - found),
                StoredFile.project_id == project_id,
                StoredFile.kind == FileKind.PROJECT_FILE,
                StoredFile.deleted_at.is_(None),
            )
        )
    )
    if found != wanted:
        raise DomainError(
            "Evidence must come from this project's tasks or files.",
            code=ErrorCode.VALIDATION_ERROR,
            fields={"evidence_ids": "Not in this project"},
        )


# --------------------------------------------------------------------------- submit


def _is_last(locked: Locked, milestone_id: uuid.UUID) -> bool:
    """Every other milestone is done: this submission closes the project's work (§25.5.1)."""
    return all(
        m.status in escrow.PREDECESSOR_DONE
        for mid, m in locked.milestones.items()
        if mid != milestone_id
    )


async def _auto_approve_days(db: AsyncSession, project_id: uuid.UUID) -> int:
    """The automatic approval time the two sides agreed on; the setting for a project that has no
    agreement."""
    agreement = await agreements.current(db, project_id)
    if agreement is not None:
        return int(agreement.terms["auto_approve_days"])
    _version, values = await platform_settings.get_active(db)
    return values.pay.auto_approve_days


async def submit(ctx: Ctx, milestone_id: uuid.UUID, body: SubmitIn) -> SubmissionOut:
    """The lead submits a milestone for review (D185)."""
    authorize(ctx.principal, "milestone.submit")
    async with _system() as db:
        project_id = await db.scalar(
            select(Milestone.project_id).where(Milestone.id == milestone_id)
        )
        if project_id is None:
            raise NotFoundError
        locked = await lock_project_money(db, project_id)
        me = await db.scalar(
            select(TeamMember).where(
                TeamMember.team_id == locked.team.id,
                TeamMember.developer_id == ctx.uid,
                TeamMember.status == MemberStatus.ACTIVE,
            )
        )
        if me is None:
            raise NotFoundError
        if not me.is_lead:
            raise ForbiddenError("Only the team lead submits milestones.")
        project, milestone = locked.project, locked.milestones[milestone_id]
        if project.status != ProjectStatus.IN_PROGRESS:
            raise InvalidStateTransition(project.status.value, [], "The project isn't in progress.")
        if milestone.status not in SUBMITTABLE:
            raise InvalidStateTransition(
                milestone.status.value,
                [],
                "Only a milestone in progress or with changes requested can be submitted.",
            )  # fmt: skip
        if locked.escrows[milestone_id].status not in SUBMIT_ESCROW:
            raise DomainError("Fund this milestone first.", code=ErrorCode.ESCROW_NOT_FUNDED)
        await check_evidence(db, project.id, body.evidence_ids)
        last = await db.scalar(
            select(func.max(MilestoneSubmission.round)).where(
                MilestoneSubmission.milestone_id == milestone_id
            )
        )
        if body.third_party_components is None and _is_last(locked, milestone_id):
            raise DomainError(
                "List the third-party components and their licences with the last milestone, or "
                "write “None”.",
                code=ErrorCode.VALIDATION_ERROR,
                fields={"third_party_components": "Needed with the last milestone."},
            )
        auto_days = await _auto_approve_days(db, project.id)
        sub = MilestoneSubmission(
            project_id=project.id,
            milestone_id=milestone_id,
            round=(last or 0) + 1,
            submitted_by=ctx.uid,
            description=body.description,
            evidence_ids=list(body.evidence_ids),
            submitted_at=ctx.now,
            auto_approve_at=ctx.now + timedelta(days=auto_days),
            third_party_components=body.third_party_components,
        )
        db.add(sub)
        milestone.status = MilestoneStatus.SUBMITTED
        milestone.submitted_at = ctx.now
        milestone.auto_approve_at = sub.auto_approve_at
        await db.flush()
        activity.record_system(
            db,
            project_id=project.id,
            type="milestone.submitted",
            entity_type="MILESTONE",
            entity_id=milestone_id,
            actor_id=ctx.uid,
            subject_id=None,
            data={"milestone_id": milestone_id, "round": sub.round},
            at=ctx.now,
        )
        await write_audit(
            db, action="milestone.submit", entity_type="milestone", entity_id=milestone_id,
            actor_id=ctx.uid, actor_role="DEVELOPER",
            after={"round": sub.round, "evidence": len(body.evidence_ids)},
        )  # fmt: skip
        await money_notify.submitted(db, project, milestone, sub)
        out = _out(sub, await _unfinished(db, milestone_id), ctx.now)
        await db.commit()
    await monitoring.mark_dirty(project_id, ctx.now)
    client_trust.touch(project_id)
    return out


# --------------------------------------------------------------------------- review


async def _load_for_review(
    db: AsyncSession, ctx_uid: uuid.UUID, submission_id: uuid.UUID
) -> tuple[Locked, Milestone, MilestoneSubmission]:
    """Locks in order, then the client check (404 for anyone else) and the pending state."""
    found = await db.execute(
        select(MilestoneSubmission.project_id, MilestoneSubmission.milestone_id).where(
            MilestoneSubmission.id == submission_id
        )
    )
    row = found.first()
    if row is None:
        raise NotFoundError
    locked = await lock_project_money(db, row[0])
    if locked.project.client_id != ctx_uid:
        raise NotFoundError
    sub = await db.scalar(
        select(MilestoneSubmission).where(MilestoneSubmission.id == submission_id).with_for_update()
    )
    if sub is None:  # pragma: no cover - read just above
        raise NotFoundError
    return locked, locked.milestones[row[1]], sub


def _check_pending(locked: Locked, milestone: Milestone, sub: MilestoneSubmission) -> None:
    if locked.project.status != ProjectStatus.IN_PROGRESS:
        raise InvalidStateTransition(
            locked.project.status.value, [], "The project isn't in progress."
        )
    if (
        sub.decision is not SubmissionDecision.PENDING
        or milestone.status != MilestoneStatus.SUBMITTED
    ):
        raise InvalidStateTransition(sub.decision.value, [], "This submission was already decided.")


def check_unmet(milestone: Milestone, unmet: list[UnmetCriterion]) -> None:
    """Each criterion once, and only this milestone's (§25.5.3)."""
    known = {c["id"] for c in milestone.acceptance_criteria}
    ids = [u.criterion_id for u in unmet]
    if len(set(ids)) != len(ids) or not set(ids) <= known:
        raise DomainError(
            "Choose this milestone's acceptance criteria, once each.",
            code=ErrorCode.VALIDATION_ERROR,
            fields={"unmet_criteria": "Not a criterion of this milestone, or repeated"},
        )


async def request_changes(ctx: Ctx, submission_id: uuid.UUID, body: ChangesIn) -> SubmissionOut:
    """The client asks for changes (D185): one more revision; the countdown stops."""
    authorize(ctx.principal, "milestone.review")
    async with _system() as db:
        locked, milestone, sub = await _load_for_review(db, ctx.uid, submission_id)
        _check_pending(locked, milestone, sub)
        if milestone.revision_count >= milestone.revisions_included:
            raise DomainError(
                code=ErrorCode.REVISION_LIMIT_REACHED,
                extra={"revisions_included": milestone.revisions_included},
            )
        check_unmet(milestone, body.unmet_criteria)
        sub.unmet_criteria = [
            {"criterion_id": u.criterion_id, "explanation": u.explanation}
            for u in body.unmet_criteria
        ]
        sub.decision = SubmissionDecision.CHANGES
        sub.reason = ChangesReason(body.reason)
        sub.comment = body.comment
        sub.decided_at = ctx.now
        sub.decided_by = ctx.uid
        milestone.status = MilestoneStatus.CHANGES_REQUESTED
        milestone.revision_count += 1
        milestone.auto_approve_at = None
        await db.flush()
        activity.record_system(
            db, project_id=locked.project.id, type="milestone.changes_requested",
            entity_type="MILESTONE", entity_id=milestone.id, actor_id=ctx.uid, subject_id=None,
            data={"milestone_id": milestone.id, "round": sub.round}, at=ctx.now,
        )  # fmt: skip
        await write_audit(
            db, action="milestone.request_changes", entity_type="milestone",
            entity_id=milestone.id, actor_id=ctx.uid, actor_role="CLIENT",
            after={"round": sub.round, "reason": body.reason,
                   "revisions": milestone.revision_count,
                   "unmet_criteria": [u.criterion_id for u in body.unmet_criteria]},
        )  # fmt: skip
        await money_notify.changes_requested(db, locked.project, locked.team, milestone, ctx.now)
        if milestone.revision_count >= milestone.revisions_included:
            await money_notify.revision_limit(db, locked.project, locked.team, milestone, ctx.now)
        out = _out(sub, await _unfinished(db, milestone.id), ctx.now)
        project_id = locked.project.id
        await db.commit()
    await monitoring.mark_dirty(project_id, ctx.now)
    client_trust.touch(project_id)
    return out


@dataclass(frozen=True)
class Decision:
    result: payouts.ReleaseResult
    milestone: Milestone
    escrow: Escrow


async def decide_approval(
    db: AsyncSession,
    locked: Locked,
    milestone: Milestone,
    sub: MilestoneSubmission,
    *,
    rating: int,
    comment: str | None,
    auto: bool,
    now: datetime,
    actor: uuid.UUID | None,
) -> Decision:
    """The approval itself, under the caller's locks (shared with auto-approval, D186)."""
    sub.decision = SubmissionDecision.AUTO_APPROVED if auto else SubmissionDecision.APPROVED
    sub.rating = rating
    sub.comment = comment
    sub.decided_at = now
    sub.decided_by = actor
    sub.auto = auto
    milestone.status = MilestoneStatus.AUTO_APPROVED if auto else MilestoneStatus.APPROVED
    milestone.approved_at = now
    milestone.actual_finish = weeks.dhaka_date(sub.submitted_at)  # D185
    milestone.auto_approve_at = None
    await db.flush()
    esc = locked.escrows[milestone.id]
    result = await payouts.release(
        db,
        project=locked.project,
        team=locked.team,
        milestone=milestone,
        escrow=esc,
        submission=sub,
        rating=rating,
        now=now,
        actor=actor,
    )
    # Phase 11 (D227): the rating becomes an internal slot of Eq. 6, in this transaction.
    await reviews.record_milestone_rating(db, locked.project, locked.team, milestone, sub)
    # Held (a disputed split): the milestone stays APPROVED / AUTO_APPROVED with its escrow
    # frozen until Phase 12's decision; nothing was released (D187, D189).
    waiting: list[Milestone] = []
    if locked.project.status == ProjectStatus.IN_PROGRESS:
        _activated, waiting = await escrow.activate_ready(
            db, locked.project, weeks.dhaka_date(now), now
        )
    activity.record_system(
        db, project_id=locked.project.id,
        type="milestone.auto_approved" if auto else "milestone.approved",
        entity_type="MILESTONE", entity_id=milestone.id, actor_id=actor, subject_id=None,
        data={"milestone_id": milestone.id, "round": sub.round}, at=now,
    )  # fmt: skip
    await write_audit(
        db, action="milestone.auto_approve" if auto else "milestone.approve",
        entity_type="milestone", entity_id=milestone.id, actor_id=actor,
        actor_role="SYSTEM" if auto else "CLIENT",
        after={"round": sub.round, "rating": rating, "released": result.released,
               "actual_finish": milestone.actual_finish.isoformat()},
    )  # fmt: skip
    await money_notify.approved(
        db, locked.project, locked.team, milestone, auto=auto, released=result.released, now=now
    )
    if result.released:
        await money_notify.payments(
            db, locked.project, milestone, result.payouts, refund_paisa=result.refund_paisa,
            rewards_paisa=result.rewards_paisa, now=now,
        )  # fmt: skip
    await money_notify.waiting_for_funding(db, locked.project, waiting)
    return Decision(result, milestone, esc)


async def payouts_for_client(db: AsyncSession, rows: list[Payout]) -> list[PayoutForClient]:
    names = await _names(db, [p.developer_id for p in rows])
    return [
        PayoutForClient(
            milestone_id=p.milestone_id,
            member_id=p.member_id,
            developer_id=p.developer_id,
            name=names.get(p.developer_id, "Developer"),
            share_bp=p.share_bp,
            base_paisa=p.base_paisa,
            paid_paisa=p.paid_paisa,
            reward_paisa=p.adjustment_paisa if p.adjustment_paisa > 0 else 0,
            adjustment_paisa=p.adjustment_paisa,
            case=p.payout_case.value,
            policy=policy_out(p),
        )
        for p in sorted(rows, key=lambda r: str(r.member_id))
    ]


async def payouts_for_member(
    db: AsyncSession, rows: list[Payout], uid: uuid.UUID
) -> list[PayoutForMember]:
    """A member's view (D181): their own payouts in full; a teammate's share, base and case
    only, never their reward, V or c (sealed bid prices, D130)."""
    names = await _names(db, [p.developer_id for p in rows])
    out = []
    for p in sorted(rows, key=lambda r: str(r.member_id)):
        mine = p.developer_id == uid
        out.append(
            PayoutForMember(
                milestone_id=p.milestone_id,
                member_id=p.member_id,
                name=names.get(p.developer_id, "Developer"),
                is_you=mine,
                share_bp=p.share_bp,
                base_paisa=p.base_paisa,
                case=p.payout_case.value,
                paid_paisa=p.paid_paisa if mine else None,
                reward_paisa=max(p.adjustment_paisa, 0) if mine else None,
                adjustment_paisa=p.adjustment_paisa if mine else None,
                policy=policy_out(p) if mine else None,
            )
        )
    return out


def policy_out(p: Payout) -> PolicyOut:
    pol = p.policy
    return PolicyOut(
        q=str(pol["q_i"]),
        branch=int(pol["branch"]),
        case=pol["case"],
        reason=str(pol["reason"]),
        u=str(pol["u"]),
        epsilon=pol.get("epsilon"),
        v_paisa=pol.get("V_i"),
        c_reward_paisa=pol.get("c_reward"),
        on_time=bool(pol["on_time"]),
        rating=int(pol["rating"]),
        revisions=int(pol["revisions"]),
        scaled=bool(pol["scaled"]),
    )


async def _names(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
    return {row[0]: row[1] for row in rows.all()}


async def approve(
    ctx: Ctx, submission_id: uuid.UUID, body: ApproveIn, idempotency_key: str | None
) -> ApprovalOut:
    """The client approves and releases payment (D185, D188)."""
    authorize(ctx.principal, "milestone.review")
    key = idempotency.parse_key(idempotency_key)
    fingerprint = idempotency.request_fingerprint(
        "POST", f"/api/v1/submissions/{submission_id}/approve", body.model_dump(mode="json")
    )
    async with _system() as db:
        stored = await idempotency.begin(
            db, user_id=ctx.uid, key=key, fingerprint=fingerprint, now=ctx.now
        )
        if stored is not None:
            await db.rollback()
            return ApprovalOut.model_validate(stored.body)
        locked, milestone, sub = await _load_for_review(db, ctx.uid, submission_id)
        _check_pending(locked, milestone, sub)
        decision = await decide_approval(
            db, locked, milestone, sub, rating=body.rating, comment=body.comment, auto=False,
            now=ctx.now, actor=ctx.uid,
        )  # fmt: skip
        result = decision.result
        out = ApprovalOut(
            milestone_id=milestone.id,
            milestone_status=milestone.status.value,
            payment_stage=escrow.payment_stage(decision.escrow, milestone).value,
            project_status=locked.project.status.value,
            held=not result.released,
            payouts=await payouts_for_client(db, result.payouts),
            refund_paisa=result.refund_paisa,
            rewards_paisa=result.rewards_paisa,
            rewards_scaled=result.scaled,
        )
        await idempotency.complete(
            db, user_id=ctx.uid, key=key, status_code=200, body=out.model_dump(mode="json")
        )
        project_id = locked.project.id
        await db.commit()
    await monitoring.mark_dirty(project_id, ctx.now)
    client_trust.touch(project_id)
    return out


# --------------------------------------------------------------------------- history


async def history(ctx: Ctx, milestone_id: uuid.UUID) -> list[SubmissionOut]:
    """Every round of a milestone, newest first (participants and admins; 404 otherwise)."""
    project_id = await _project_of(milestone_id)
    if project_id is None:
        raise NotFoundError
    await wsp.load(ctx, project_id, admin_read=True)
    async with _system() as db:
        rows = list(
            await db.scalars(
                select(MilestoneSubmission)
                .where(MilestoneSubmission.milestone_id == milestone_id)
                .order_by(MilestoneSubmission.round.desc())
            )
        )
        unfinished = await _unfinished(db, milestone_id)
        return [_out(s, unfinished if s.decision is SubmissionDecision.PENDING else 0, ctx.now)
                for s in rows]  # fmt: skip


async def _project_of(milestone_id: uuid.UUID) -> uuid.UUID | None:
    async with _system() as db:
        value = await db.scalar(select(Milestone.project_id).where(Milestone.id == milestone_id))
    return uuid.UUID(str(value)) if value is not None else None


# --------------------------------------------------------------------------- auto-approval


async def auto_approve_due(now: datetime) -> int:
    """`lifecycle.expire` (D186): every SUBMITTED milestone whose countdown has passed is approved
    automatically at 4 stars (r̂ = 0.75) and paid through the same release. SYSTEM, one
    transaction per submission, everything re-checked under the locks: a client's decision a
    moment earlier wins, two workers release once, a run missed while the scheduler was down
    catches up on the next one."""
    async with _system() as db:
        due = (
            await db.execute(
                select(MilestoneSubmission.id, MilestoneSubmission.project_id)
                .where(
                    MilestoneSubmission.decision == SubmissionDecision.PENDING,
                    MilestoneSubmission.auto_approve_at <= now,
                )
                .order_by(MilestoneSubmission.auto_approve_at, MilestoneSubmission.id)
            )
        ).all()
    done = 0
    for submission_id, project_id in due:
        async with _system() as db:
            locked = await lock_project_money(db, project_id)
            sub = await db.scalar(
                select(MilestoneSubmission)
                .where(MilestoneSubmission.id == submission_id)
                .with_for_update()
            )
            if (
                sub is None
                or sub.decision is not SubmissionDecision.PENDING
                or sub.auto_approve_at is None
                or sub.auto_approve_at > now
                or locked.project.status != ProjectStatus.IN_PROGRESS
            ):
                continue
            milestone = locked.milestones[sub.milestone_id]
            if milestone.status != MilestoneStatus.SUBMITTED:
                continue
            await decide_approval(
                db, locked, milestone, sub, rating=AUTO_APPROVAL_RATING, comment=None, auto=True,
                now=now, actor=None,
            )  # fmt: skip
            await db.commit()
        await monitoring.mark_dirty(project_id, now)
        client_trust.touch(project_id)
        done += 1
    return done


async def warn_auto_approval_soon(now: datetime) -> int:
    """`lifecycle.expire` (D186, D213): tell the client once per round when a submission
    approves itself within 2 days. `warned_at` is stamped in the same transaction; rows another
    worker holds are skipped (it is warning them)."""
    horizon = now + timedelta(hours=AUTO_APPROVAL_WINDOW_HOURS)
    told = 0
    async with _system() as db:
        rows = list(
            await db.scalars(
                select(MilestoneSubmission)
                .where(
                    MilestoneSubmission.decision == SubmissionDecision.PENDING,
                    MilestoneSubmission.warned_at.is_(None),
                    MilestoneSubmission.auto_approve_at > now,
                    MilestoneSubmission.auto_approve_at <= horizon,
                )
                .order_by(MilestoneSubmission.auto_approve_at, MilestoneSubmission.id)
                .with_for_update(skip_locked=True)
            )
        )
        for sub in rows:
            project = await db.get(Project, sub.project_id)
            milestone = await db.get(Milestone, sub.milestone_id)
            if project is None or milestone is None or project.status != ProjectStatus.IN_PROGRESS:
                continue
            await money_notify.auto_approval_soon(db, project, milestone, sub, now)
            told += 1
        await db.commit()
    return told
