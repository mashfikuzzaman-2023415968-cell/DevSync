"""Cases as they were opened before Phase 14 (`process_version = 1`, D409): development and test
only, behind `/__test__`.

Such cases still exist in the database, so their evidence window, statements, withdrawal and
one-step decision must keep working and keep their tests. Nothing in the product opens one any
more; this module writes them the way Phase 12 did."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from pydantic import Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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
    DISPUTE_EVIDENCE_HOURS,
    DisputeCategory,
    DisputeOrigin,
    DisputeStatus,
    EscrowStatus,
    SplitStatus,
    SubmissionDecision,
)
from app.core.notification_types import NotificationType
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.money import ContributionSplit, Dispute, Escrow, MilestoneSubmission
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.models.reviews import Review
from app.schemas.common import StrictRequest
from app.schemas.money import DisputeCategoryName, DisputeOut
from app.services import (
    activity,
    client_trust,
    dispute_evidence,
    disputes,
    money_notify,
    monitoring,
    splits,
)
from app.services.context import Ctx
from app.services.notifications import EmailSpec, notify

REVIEW_CLAIM_MAX = 2000


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


class DisputeIn(StrictRequest):
    """Open a dispute (D266): MILESTONE_QUALITY (the client, a submitted milestone), PAYMENT_SPLIT
    (a member objects to the milestone's split), UNFAIR_REVIEW (the reviewee, a revealed review),
    MEMBER_LEFT (the client or lead, about a member who left) and OTHER (the client or a member,
    with or without a milestone). The project comes from the milestone or the review when one is
    named, else `project_id` is required."""

    category: DisputeCategoryName
    milestone_id: uuid.UUID | None = None
    review_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    subject_user_id: uuid.UUID | None = None
    claim: str = Field(min_length=20, max_length=4000)
    requested_outcome: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def _target(self) -> DisputeIn:
        if self.category in ("MILESTONE_QUALITY", "PAYMENT_SPLIT") and self.milestone_id is None:
            raise ValueError("Name the milestone.")
        if self.category == "UNFAIR_REVIEW":
            if self.review_id is None:
                raise ValueError("Name the review.")
            if len(self.claim) > REVIEW_CLAIM_MAX:  # D269: the claim is the contest's reason
                raise ValueError("A review dispute's claim is at most 2000 characters.")
        elif self.review_id is not None:
            raise ValueError("Only a review dispute names a review.")
        if self.category == "MEMBER_LEFT" and self.subject_user_id is None:
            raise ValueError("Name the member who left.")
        if self.category in ("MILESTONE_QUALITY", "PAYMENT_SPLIT", "UNFAIR_REVIEW") and (
            self.subject_user_id is not None
        ):
            raise ValueError("This kind of dispute isn't about a named member.")
        if self.milestone_id is None and self.review_id is None and self.project_id is None:
            raise ValueError("Name the project.")
        return self


async def _object(
    db: AsyncSession, ctx: Ctx, locked: Any, row: ContributionSplit, *, claim: str,
    requested_outcome: str,
) -> Dispute:  # fmt: skip
    row.status = SplitStatus.DISPUTED
    row.deadline_at = None
    row.version += 1
    await db.flush()
    dispute = await open_hold(
        db, project=locked.project, milestone=locked.milestones[row.milestone_id],
        escrow=locked.escrows[row.milestone_id], category=DisputeCategory.PAYMENT_SPLIT,
        claim=claim, requested_outcome=requested_outcome, opened_by=ctx.uid,
        actor_role="DEVELOPER", now=ctx.now,
    )  # fmt: skip
    told = await money_notify.split_objection(
        db, locked.project, locked.team, locked.milestones[row.milestone_id], objector=ctx.uid,
        now=ctx.now,
    )  # fmt: skip
    await tell_parties_opened(db, locked.project, dispute, now=ctx.now, already_told=told)
    return dispute


async def create_case(
    db: AsyncSession,
    *,
    project: Project,
    category: DisputeCategory,
    claim: str,
    requested_outcome: str,
    opened_by: uuid.UUID,
    respondent_id: uuid.UUID,
    actor_role: str,
    now: datetime,
    milestone_id: uuid.UUID | None = None,
    review_id: uuid.UUID | None = None,
    contest_id: uuid.UUID | None = None,
    contest_filed: bool = False,
    subject_user_id: uuid.UUID | None = None,
    origin: DisputeOrigin = DisputeOrigin.PARTY,
    audit_after: dict[str, Any] | None = None,
) -> Dispute:
    """Insert the case (OPEN), take the snapshot and open the evidence window in the caller's
    SYSTEM transaction (D266, D267)."""
    existing = await disputes.open_case_on(db, milestone_id=milestone_id, review_id=review_id)
    if existing is not None:
        raise disputes._already_open(existing)
    d = Dispute(
        project_id=project.id, milestone_id=milestone_id, review_id=review_id,
        contest_id=contest_id, contest_filed=contest_filed, opened_by=opened_by,
        respondent_id=respondent_id, subject_user_id=subject_user_id, category=category,
        origin=origin.value, claim=claim, requested_outcome=requested_outcome,
        process_version=1,
    )  # fmt: skip
    db.add(d)
    try:
        await db.flush()
    except IntegrityError as exc:  # two openings raced past the check (the unique index)
        raise DomainError("There is already an open dispute about this.",
                          code=ErrorCode.INVALID_STATE) from exc  # fmt: skip
    await write_audit(
        db, action="dispute.open", entity_type="dispute", entity_id=d.id, actor_id=opened_by,
        actor_role=actor_role,
        after={"category": category.value, "origin": origin.value, **(audit_after or {})},
    )  # fmt: skip
    await dispute_evidence.build(db, d, now)
    disputes.move(d, DisputeStatus.EVIDENCE)
    d.evidence_deadline = now + timedelta(hours=DISPUTE_EVIDENCE_HOURS)
    await db.flush()
    activity.record_system(
        db, project_id=project.id, type="dispute.opened", entity_type="DISPUTE", entity_id=d.id,
        actor_id=opened_by if origin is DisputeOrigin.PARTY else None, subject_id=None,
        data={"dispute_id": d.id, "category": category.value, "milestone_id": milestone_id},
        at=now,
    )  # fmt: skip
    return d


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
    respondent_id: uuid.UUID | None = None,
    subject_user_id: uuid.UUID | None = None,
    origin: DisputeOrigin = DisputeOrigin.PARTY,
) -> Dispute:
    """Freeze the money (and, for MILESTONE_QUALITY, MEMBER_LEFT and OTHER, the milestone and its
    pending submission), then open the case. Runs under the caller's locks (project → milestones
    → escrows → submission → split). The project must be IN_PROGRESS (a MEMBER_LEFT case pauses
    it only after this, D266)."""
    if project.status != ProjectStatus.IN_PROGRESS:
        raise InvalidStateTransition(project.status.value, [], "The project isn't in progress.")
    if escrow.status not in disputes.HOLDABLE:
        raise InvalidStateTransition(
            escrow.status.value, [], "There is no money held for this milestone to dispute."
        )
    existing = await disputes.open_case_on(db, milestone_id=milestone.id)
    if existing is not None:
        raise disputes._already_open(existing)
    if category in disputes.MILESTONE_HOLDS:
        if milestone.status not in disputes.HOLD_FROM[category]:
            raise InvalidStateTransition(
                milestone.status.value, [],
                "Open a dispute on a milestone that is in review."
                if category is DisputeCategory.MILESTONE_QUALITY
                else "Open a dispute on a milestone that is active or in review.",
            )  # fmt: skip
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
    escrow.frozen_reason = disputes.FROZEN_REASON.get(category, "Dispute")
    await db.flush()
    if respondent_id is None:
        respondent_id = await disputes._lead(db, project.id)
        if respondent_id is None or respondent_id == opened_by:
            respondent_id = project.client_id
    return await create_case(
        db, project=project, category=category, claim=claim,
        requested_outcome=requested_outcome, opened_by=opened_by, respondent_id=respondent_id,
        actor_role=actor_role, now=now, milestone_id=milestone.id,
        subject_user_id=subject_user_id, origin=origin,
        audit_after={"escrow": "FROZEN", "milestone_status": milestone.status.value},
    )  # fmt: skip


async def _member(db: AsyncSession, team: Team, uid: uuid.UUID) -> TeamMember | None:
    return await db.scalar(
        select(TeamMember).where(TeamMember.team_id == team.id, TeamMember.developer_id == uid)
        .order_by(TeamMember.created_at.desc()).limit(1)
    )  # fmt: skip


async def _project_of(body: DisputeIn) -> uuid.UUID:
    """The project the body names, from the milestone if one is named (checked against
    `project_id` when both are sent)."""
    async with _system() as db:
        if body.milestone_id is not None:
            pid = await db.scalar(
                select(Milestone.project_id).where(Milestone.id == body.milestone_id)
            )
            if pid is None or (body.project_id is not None and body.project_id != pid):
                raise NotFoundError
            return uuid.UUID(str(pid))
    if body.project_id is None:
        raise NotFoundError
    return body.project_id


async def open_dispute(ctx: Ctx, body: DisputeIn) -> DisputeOut:
    """`POST /disputes` (D266): every category. 5 a day per person (`ratelimit.dispute`)."""
    authorize(ctx.principal, "dispute.open")
    category = DisputeCategory(body.category)
    if category is DisputeCategory.PAYMENT_SPLIT:
        if body.milestone_id is None:  # the schema requires it; kept for the type checker
            raise NotFoundError
        return await object_by_milestone(
            ctx, body.milestone_id, claim=body.claim, requested_outcome=body.requested_outcome
        )
    if category is DisputeCategory.UNFAIR_REVIEW:
        return await _open_review_case(ctx, body)
    from app.services.submissions import lock_project_money  # noqa: PLC0415

    project_id = await _project_of(body)
    async with _system() as db:
        locked = await lock_project_money(db, project_id)
        project, team = locked.project, locked.team
        member = await _member(db, team, ctx.uid)
        is_client = project.client_id == ctx.uid
        is_active = member is not None and member.status == MemberStatus.ACTIVE
        if not is_client and not is_active:
            raise NotFoundError
        if project.status == ProjectStatus.ON_HOLD:  # D289
            raise InvalidStateTransition(
                project.status.value, [],
                "This project is paused for a dispute; open this once it is decided.",
            )  # fmt: skip
        if project.status != ProjectStatus.IN_PROGRESS:
            raise InvalidStateTransition(
                project.status.value, [], "Disputes about the work open while it is in progress."
            )
        milestone = None
        if body.milestone_id is not None:
            milestone = locked.milestones.get(body.milestone_id)
            if milestone is None:
                raise NotFoundError
        respondent, subject = await _sides(db, project, team, category, body, member=member,
                                           is_client=is_client)  # fmt: skip
        if milestone is not None:
            existing = await disputes.open_case_on(db, milestone_id=milestone.id)
            if existing is not None:
                raise disputes._already_open(existing)
        dispute = await _open_with_hold(
            db, locked, milestone, category=category, body=body, opened_by=ctx.uid,
            actor_role="CLIENT" if is_client else "DEVELOPER", respondent=respondent,
            subject=subject, now=ctx.now,
        )  # fmt: skip
        if category is DisputeCategory.MEMBER_LEFT:
            await disputes.pause(db, project, dispute, ctx.now)
        await tell_parties_opened(db, project, dispute, now=ctx.now)
        out = disputes._out(dispute, ctx.uid)
        await db.commit()
    money_notify.queue_admin_notice(out.id)
    await monitoring.mark_dirty(project_id, ctx.now)
    client_trust.touch(project_id)
    return out


async def _open_with_hold(
    db: AsyncSession,
    locked: Any,
    milestone: Milestone | None,
    *,
    category: DisputeCategory,
    body: DisputeIn,
    opened_by: uuid.UUID,
    actor_role: str,
    respondent: uuid.UUID,
    subject: uuid.UUID | None,
    now: datetime,
) -> Dispute:
    """D266's hold rule: a named milestone whose escrow is funded is frozen (MILESTONE_QUALITY
    always needs it); without one, or with an unfunded escrow, nothing is frozen."""
    esc = locked.escrows.get(milestone.id) if milestone is not None else None
    if (
        milestone is not None
        and esc is not None
        and (category is DisputeCategory.MILESTONE_QUALITY or esc.status in disputes.HOLDABLE)
    ):
        return await open_hold(
            db, project=locked.project, milestone=milestone, escrow=esc, category=category,
            claim=body.claim, requested_outcome=body.requested_outcome, opened_by=opened_by,
            actor_role=actor_role, now=now, respondent_id=respondent, subject_user_id=subject,
        )  # fmt: skip
    return await create_case(
        db, project=locked.project, category=category, claim=body.claim,
        requested_outcome=body.requested_outcome, opened_by=opened_by, respondent_id=respondent,
        actor_role=actor_role, now=now, milestone_id=milestone.id if milestone else None,
        subject_user_id=subject,
    )  # fmt: skip


async def _sides(
    db: AsyncSession,
    project: Project,
    team: Team,
    category: DisputeCategory,
    body: DisputeIn,
    *,
    member: TeamMember | None,
    is_client: bool,
) -> tuple[uuid.UUID, uuid.UUID | None]:
    """Who may open this category, and the respondent and subject (D266)."""
    lead = await disputes._lead(db, project.id)
    if category is DisputeCategory.MILESTONE_QUALITY:
        if not is_client:
            raise ForbiddenError("The client opens a dispute about the work; members object to "
                                 "the split.")  # fmt: skip
        return (lead or project.client_id), None
    subject: uuid.UUID | None = body.subject_user_id
    if category is DisputeCategory.MEMBER_LEFT:
        is_lead = member is not None and member.is_lead and member.status == MemberStatus.ACTIVE
        if not (is_client or is_lead):
            raise ForbiddenError("The client or the team lead opens a dispute about a member who "
                                 "left.")  # fmt: skip
        left = await db.scalar(
            select(TeamMember.id).where(
                TeamMember.team_id == team.id, TeamMember.developer_id == subject,
                TeamMember.status.in_([MemberStatus.LEFT, MemberStatus.REMOVED]),
            ).limit(1)
        )  # fmt: skip
        if left is None or subject is None:
            raise DomainError("Name a member who left this project.",
                              code=ErrorCode.VALIDATION_ERROR,
                              fields={"subject_user_id": "Not a member who left"})  # fmt: skip
        return subject, subject
    # OTHER: a member opener answers to the client; the client to the lead.
    if subject is not None:
        active = await db.scalar(
            select(TeamMember.id).where(
                TeamMember.team_id == team.id, TeamMember.developer_id == subject,
                TeamMember.status == MemberStatus.ACTIVE,
            ).limit(1)
        )  # fmt: skip
        if active is None or (member is not None and member.developer_id == subject):
            raise DomainError("Name another active member of this team.",
                              code=ErrorCode.VALIDATION_ERROR,
                              fields={"subject_user_id": "Not an active member"})  # fmt: skip
    if is_client:
        return (lead or project.client_id), subject
    return project.client_id, subject


async def _open_review_case(ctx: Ctx, body: DisputeIn) -> DisputeOut:
    """UNFAIR_REVIEW (D269): the reviewee escalates a revealed review; the case files its
    contest (weight 0 while open) or links the open one; a decided contest can't be argued
    again."""
    from app.services import contests, reviews  # noqa: PLC0415

    if body.review_id is None:
        raise NotFoundError
    async with _system() as db:
        pid = await db.scalar(select(Review.project_id).where(Review.id == body.review_id))
        if pid is None:
            raise NotFoundError
        project = await db.scalar(select(Project).where(Project.id == pid).with_for_update())
        if project is None:
            raise NotFoundError
        found = await disputes.contest_for_case(
            db, project, body.review_id, opener=ctx.uid, role=ctx.principal.role,
            reason=body.claim, now=ctx.now,
        )  # fmt: skip
        contest_id, filed = found.contest_id, found.filed
        dispute = await create_case(
            db, project=project, category=DisputeCategory.UNFAIR_REVIEW, claim=body.claim,
            requested_outcome=body.requested_outcome, opened_by=ctx.uid,
            respondent_id=found.reviewer_id, actor_role=ctx.principal.role, now=ctx.now,
            review_id=body.review_id, contest_id=contest_id, contest_filed=filed,
        )  # fmt: skip
        await tell_parties_opened(db, project, dispute, now=ctx.now)
        out_d = disputes._out(dispute, ctx.uid)
        await db.commit()
    if filed:
        contests.queue_admin_notice(contest_id)
        reviews.after_completion(pid)  # the contested review weighs 0 now (D226)
    money_notify.queue_admin_notice(out_d.id)
    return out_d


async def tell_parties_opened(
    db: AsyncSession,
    project: Project,
    d: Dispute,
    *,
    now: datetime,
    already_told: set[uuid.UUID] | None = None,
) -> None:
    """§12 "Dispute opened" (D214, D283, D299): the other parties, asked for their statement, and,
    when money is held, everyone whose money it is (the client and the active members), told it is
    on hold; in-app and by email, each once, all linking to the case. Never the opener. Admins:
    the job after the commit."""
    told = set(already_told or set())
    targets = [u for u in disputes.parties(d) if u != d.opened_by]
    if d.milestone_id is not None:
        team = await db.scalar(select(Team).where(Team.project_id == project.id))
        members = await money_notify.team_developers(db, team) if team is not None else []
        targets += [project.client_id, *members]
    what = "a review" if d.category is DisputeCategory.UNFAIR_REVIEW else (
        "a milestone" if d.milestone_id is not None else "the project"
    )  # fmt: skip
    for uid in dict.fromkeys(targets):
        party = disputes.side_of(d, uid) is not None
        if uid == d.opened_by or (uid in told and not party):  # parties still get the prompt
            continue
        await notify(
            db, uid, NotificationType.DISPUTE_OPENED, title=f"Dispute opened on “{project.title}”",
            body=f"A dispute about {what} names you. Add your statement within 72 hours."
            if party else "The money for this milestone is on hold until an admin decides.",
            link=disputes.dispute_link(d.id), at=now,
            email=EmailSpec("dispute_opened", {"project": project.title, "milestone": what}),
        )  # fmt: skip
        await db.flush()


async def object_by_milestone(
    ctx: Ctx, milestone_id: uuid.UUID, *, claim: str, requested_outcome: str
) -> DisputeOut:
    """`POST /disputes` with PAYMENT_SPLIT (D212): the same objection, found by milestone."""
    async with _system() as db:
        split_id = await db.scalar(
            select(ContributionSplit.id).where(ContributionSplit.milestone_id == milestone_id)
        )
        if split_id is None:
            raise InvalidStateTransition("NONE", [], "There is no proposed split to object to.")
        locked, row, me = await splits._load_member_split(db, ctx.uid, split_id)
        if me.is_lead:
            raise ForbiddenError("The lead proposes; propose again instead of objecting.")
        dispute = await _object(db, ctx, locked, row, claim=claim,
                                requested_outcome=requested_outcome)  # fmt: skip
        out = disputes._out(dispute, ctx.uid)
        project_id = row.project_id
        await db.commit()
    money_notify.queue_admin_notice(out.id)
    await monitoring.mark_dirty(project_id, ctx.now)
    return out
