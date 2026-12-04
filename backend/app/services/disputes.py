"""The dispute hold: Phase 10's part of §8's DISPUTED (spec §7.8, §8; D189, D201, D212).

One path opens a dispute, used two ways:
- the client's "Open dispute" on a SUBMITTED milestone (MILESTONE_QUALITY): the milestone becomes
  DISPUTED, its pending submission DISPUTED (so it no longer auto-approves) and its escrow FROZEN;
- a member's split objection (PAYMENT_SPLIT), from `/splits/{id}/object` or `POST /disputes`: the
  split becomes DISPUTED and the escrow FROZEN; the milestone keeps its state, so review and
  auto-approval go on and an approval simply releases nothing (D187).

The project stays IN_PROGRESS (D201). Status stays OPEN: statements, evidence, the 72-hour window,
withdrawal and the admin's decision are Phase 12's, which unfreezes and then calls
`payouts.dispute_partial`, the release or `payouts.refund_unstarted`. Nothing is ever released from
a FROZEN escrow. Every opening is audited; 5 a day per person (`ratelimit.dispute`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
    PHASE10_DISPUTES,
    DisputeCategory,
    EscrowStatus,
    SubmissionDecision,
)
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.money import Dispute, Escrow, MilestoneSubmission
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.schemas.money import DisputeIn, DisputeOut
from app.services import money_notify, monitoring
from app.services.context import Ctx

HOLDABLE = frozenset({EscrowStatus.FUNDED, EscrowStatus.FROZEN})


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


async def open_hold(
    db: AsyncSession,
    *,
    project: Project,
    milestone: Milestone,
    escrow: Escrow,
    category: DisputeCategory,
    claim: str,
    requested_outcome: str,
    opened_by: uuid.UUID,
    actor_role: str,
    now: datetime,
) -> Dispute:
    """Freeze the money (and, for MILESTONE_QUALITY, the milestone). Runs under the caller's
    locks (project → milestones → escrows → submission → split)."""
    if project.status != ProjectStatus.IN_PROGRESS:
        raise InvalidStateTransition(project.status.value, [], "The project isn't in progress.")
    if escrow.status not in HOLDABLE:
        raise InvalidStateTransition(
            escrow.status.value, [], "There is no money held for this milestone to dispute."
        )
    if category is DisputeCategory.MILESTONE_QUALITY:
        if milestone.status != MilestoneStatus.SUBMITTED:
            raise InvalidStateTransition(
                milestone.status.value, [], "Open a dispute on a milestone that is in review."
            )
        pending = await db.scalar(
            select(MilestoneSubmission)
            .where(
                MilestoneSubmission.milestone_id == milestone.id,
                MilestoneSubmission.decision == SubmissionDecision.PENDING,
            )
            .with_for_update()
        )
        if pending is not None:
            pending.decision = SubmissionDecision.DISPUTED
            pending.decided_at = now
            pending.decided_by = opened_by
        milestone.status = MilestoneStatus.DISPUTED
        milestone.auto_approve_at = None
    escrow.status = EscrowStatus.FROZEN
    escrow.frozen_reason = (
        "Dispute about the work" if category is DisputeCategory.MILESTONE_QUALITY
        else "Objection to the split"
    )  # fmt: skip
    lead = await db.scalar(
        select(TeamMember.developer_id)
        .join(Team, Team.id == TeamMember.team_id)
        .where(
            Team.project_id == project.id,
            TeamMember.is_lead,
            TeamMember.status == MemberStatus.ACTIVE,
            TeamMember.developer_id != opened_by,
        )
    )
    dispute = Dispute(
        project_id=project.id,
        milestone_id=milestone.id,
        opened_by=opened_by,
        respondent_id=lead or project.client_id,  # D266: the other side (the lead answers)
        category=category,
        claim=claim,
        requested_outcome=requested_outcome,
    )
    db.add(dispute)
    await db.flush()
    await write_audit(
        db,
        action="dispute.open",
        entity_type="dispute",
        entity_id=dispute.id,
        actor_id=opened_by,
        actor_role=actor_role,
        after={
            "category": category.value,
            "milestone_id": str(milestone.id),
            "escrow": "FROZEN",
            "milestone_status": milestone.status.value,
        },
    )
    return dispute


def _out(d: Dispute, uid: uuid.UUID) -> DisputeOut:
    return DisputeOut(
        id=d.id,
        project_id=d.project_id,
        milestone_id=d.milestone_id,
        category=d.category.value,
        status=d.status.value,
        claim=d.claim,
        requested_outcome=d.requested_outcome,
        opened_by_you=d.opened_by == uid,
        created_at=d.created_at,
    )


async def open_dispute(ctx: Ctx, body: DisputeIn) -> DisputeOut:
    """`POST /disputes` (D189, D212): the client's MILESTONE_QUALITY hold, or a split member's
    PAYMENT_SPLIT objection (the same as `/splits/{id}/object`, without If-Match)."""
    authorize(ctx.principal, "dispute.open")
    category = DisputeCategory(body.category)
    if category not in PHASE10_DISPUTES:
        raise DomainError(
            "This kind of dispute arrives in Phase 12.",
            code=ErrorCode.VALIDATION_ERROR,
            fields={"category": "Not available yet"},
        )
    if category is DisputeCategory.PAYMENT_SPLIT:
        from app.services import splits  # noqa: PLC0415 - splits imports this module

        return await splits.object_by_milestone(
            ctx, body.milestone_id, claim=body.claim, requested_outcome=body.requested_outcome
        )
    from app.services.submissions import lock_project_money  # noqa: PLC0415

    async with _system() as db:
        project_id = await db.scalar(
            select(Milestone.project_id).where(Milestone.id == body.milestone_id)
        )
        if project_id is None:
            raise NotFoundError
        locked = await lock_project_money(db, project_id)
        project = locked.project
        if project.client_id != ctx.uid:
            member = await db.scalar(
                select(TeamMember.id).where(
                    TeamMember.team_id == locked.team.id,
                    TeamMember.developer_id == ctx.uid,
                    TeamMember.status == MemberStatus.ACTIVE,
                )
            )
            if member is None:
                raise NotFoundError
            raise ForbiddenError("The client opens a dispute about the work; members object to "
                                 "the split.")  # fmt: skip
        dispute = await open_hold(
            db,
            project=project,
            milestone=locked.milestones[body.milestone_id],
            escrow=locked.escrows[body.milestone_id],
            category=category,
            claim=body.claim,
            requested_outcome=body.requested_outcome,
            opened_by=ctx.uid,
            actor_role="CLIENT",
            now=ctx.now,
        )
        await money_notify.dispute_opened(
            db, project, locked.team, locked.milestones[body.milestone_id], opened_by=ctx.uid,
            already_told=set(), now=ctx.now,
        )  # fmt: skip
        out = _out(dispute, ctx.uid)
        await db.commit()
    money_notify.queue_admin_notice(out.id)
    await monitoring.mark_dirty(project_id, ctx.now)
    return out


async def get_dispute(ctx: Ctx, dispute_id: uuid.UUID) -> DisputeOut:
    """The parties (the opener, the project's client and its members) and admins; 404 otherwise."""
    authorize(ctx.principal, "dispute.read")
    async with _system() as db:
        d = await db.get(Dispute, dispute_id)
        if d is None:
            raise NotFoundError
        project = await db.get(Project, d.project_id)
        party = d.opened_by == ctx.uid or (project is not None and project.client_id == ctx.uid)
        if not party and not ctx.principal.is_admin:
            member = await db.scalar(
                select(TeamMember.id)
                .join(Team, Team.id == TeamMember.team_id)
                .where(
                    Team.project_id == d.project_id,
                    TeamMember.developer_id == ctx.uid,
                    TeamMember.status.in_([MemberStatus.ACTIVE, MemberStatus.COMPLETED]),
                )
                .limit(1)
            )
            party = member is not None
        if not party and not ctx.principal.is_admin:
            raise NotFoundError
        return _out(d, ctx.uid)
