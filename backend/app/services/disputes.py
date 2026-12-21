"""The dispute workflow (spec §7.8, §8 Dispute, §10.2 Disputes, §13.5 screens 27, 42; D189,
D266–D269, D289–D295).

- **Opening** (all five categories) writes the row as OPEN, freezes what is in dispute (the hold of
  D189, extended to MEMBER_LEFT and OTHER with a funded milestone), takes the evidence snapshot and
  moves to EVIDENCE in the same transaction, with `evidence_deadline = now + 72 h`. A MEMBER_LEFT
  dispute also pauses the project (IN_PROGRESS → ON_HOLD) until it ends. One open case per
  milestone and per review; nothing opens while the project is paused (D289).
- **The parties** come from the dispute row (opener, respondent, subject), never from current
  membership, so a member who left still reads and answers the case about them. Other
  participants of the project see an observer view; admins see everything (`/admin/disputes`).
- **Statements** by the parties while EVIDENCE (20 each, D290). When every party has posted, or
  the deadline passes (`lifecycle.expire`), the case moves to UNDER_REVIEW.
- **Withdraw**: the opener, OPEN or EVIDENCE, never a cancellation's case; it undoes the hold
  exactly (D266): the escrow unfreezes; a submission goes back to PENDING with its auto-approval
  clock resumed; a split returns to PROPOSED with a fresh window, or is WITHDRAWN when the team
  changed, or (the milestone was approved meanwhile) is released at once on the default split; a
  contest the dispute filed is rejected (D269).
- **The decision** is `dispute_outcomes` (admins).

Every transition is in `TRANSITIONS` (409 INVALID_STATE with the allowed actions otherwise), is
audited, and writes in a SYSTEM session after the caller's checks (D202).
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.authz import DisputeSide, allowed, authorize
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.money_types import (
    DISPUTE_EVIDENCE_HOURS,
    DISPUTE_STATEMENTS_PER_PARTY,
    OPEN_DISPUTES,
    DisputeCategory,
    DisputeOrigin,
    DisputeStatus,
    EscrowStatus,
    EvidenceKind,
    SplitStatus,
    SubmissionDecision,
)
from app.core.notification_types import NotificationType
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.money import (
    ContributionSplit,
    Dispute,
    DisputeEvidence,
    DisputeStatement,
    Escrow,
    MilestoneSubmission,
)
from app.models.profiles import FileKind, StoredFile
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.models.reviews import ContestStatus, Review, ReviewContest
from app.schemas.disputes import (
    DisputeEvidenceOut,
    DisputeList,
    DisputeListItem,
    DisputeView,
    EvidenceTab,
    OutcomeOut,
    StatementIn,
    StatementOut,
)
from app.schemas.money import DisputeIn, DisputeOut
from app.services import activity, client_trust, dispute_evidence, money_notify, monitoring
from app.services.context import Ctx
from app.services.notifications import EmailSpec, notify
from app.services.people import display_names

HOLDABLE = frozenset({EscrowStatus.FUNDED, EscrowStatus.FROZEN})
# Categories whose hold sets the milestone DISPUTED (§8 "any of ACTIVE/SUBMITTED → DISPUTED").
MILESTONE_HOLDS = frozenset(
    {DisputeCategory.MILESTONE_QUALITY, DisputeCategory.MEMBER_LEFT, DisputeCategory.OTHER}
)
HOLD_FROM = {
    DisputeCategory.MILESTONE_QUALITY: frozenset({MilestoneStatus.SUBMITTED}),
    DisputeCategory.MEMBER_LEFT: frozenset({MilestoneStatus.ACTIVE, MilestoneStatus.SUBMITTED}),
    DisputeCategory.OTHER: frozenset({MilestoneStatus.ACTIVE, MilestoneStatus.SUBMITTED}),
}
FROZEN_REASON = {
    DisputeCategory.MILESTONE_QUALITY: "Dispute about the work",
    DisputeCategory.PAYMENT_SPLIT: "Objection to the split",
    DisputeCategory.MEMBER_LEFT: "Dispute about a member who left",
    DisputeCategory.OTHER: "Dispute about the project",
}
# §8 Dispute (D266). The decision itself lives in `dispute_outcomes`.
TRANSITIONS: dict[tuple[DisputeStatus, DisputeStatus], str] = {
    (DisputeStatus.OPEN, DisputeStatus.EVIDENCE): "opening takes the snapshot",
    (DisputeStatus.OPEN, DisputeStatus.WITHDRAWN): "the opener withdraws",
    (DisputeStatus.EVIDENCE, DisputeStatus.WITHDRAWN): "the opener withdraws",
    (DisputeStatus.EVIDENCE, DisputeStatus.UNDER_REVIEW): "the window ended or every party spoke",
    (DisputeStatus.UNDER_REVIEW, DisputeStatus.RESOLVED): "an admin decides",
}
ACTIONS = {
    DisputeStatus.OPEN: ["withdraw"],
    DisputeStatus.EVIDENCE: ["add_statement", "withdraw"],
    DisputeStatus.UNDER_REVIEW: ["resolve"],
    DisputeStatus.RESOLVED: [],
    DisputeStatus.WITHDRAWN: [],
}
REOPENABLE_WORK = frozenset(
    {MilestoneStatus.APPROVED, MilestoneStatus.AUTO_APPROVED}
)  # a split dispute's milestone approved meanwhile (D187)
PAGE = 25


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def dispute_link(dispute_id: uuid.UUID) -> str:
    return f"/disputes/{dispute_id}"


def move(d: Dispute, to: DisputeStatus) -> None:
    """One §8 transition, or 409 INVALID_STATE with what is allowed now."""
    if (d.status, to) not in TRANSITIONS:
        raise InvalidStateTransition(
            d.status.value, ACTIONS[d.status], "This dispute can't do that in its current state."
        )
    d.status = to


def side_of(d: Dispute, uid: uuid.UUID) -> str | None:
    """The caller's side, from the dispute row (D266)."""
    if uid == d.opened_by:
        return "OPENER"
    if uid == d.respondent_id:
        return "RESPONDENT"
    if d.subject_user_id is not None and uid == d.subject_user_id:
        return "SUBJECT"
    return None


def parties(d: Dispute) -> list[uuid.UUID]:
    """Who must be heard before the window may close early: opener, respondent, subject."""
    out = [d.opened_by, d.respondent_id]
    if d.subject_user_id is not None:
        out.append(d.subject_user_id)
    return list(dict.fromkeys(out))


async def _lead(db: AsyncSession, project_id: uuid.UUID) -> uuid.UUID | None:
    return await db.scalar(
        select(TeamMember.developer_id)
        .join(Team, Team.id == TeamMember.team_id)
        .where(
            Team.project_id == project_id,
            TeamMember.is_lead,
            TeamMember.status == MemberStatus.ACTIVE,
        )
    )


async def open_case_on(
    db: AsyncSession, *, milestone_id: uuid.UUID | None = None, review_id: uuid.UUID | None = None
) -> uuid.UUID | None:
    """The open dispute on a milestone or review, if any (one at a time, D266)."""
    q = select(Dispute.id).where(Dispute.status.in_(list(OPEN_DISPUTES)))
    if milestone_id is not None:
        q = q.where(Dispute.milestone_id == milestone_id)
    elif review_id is not None:
        q = q.where(Dispute.review_id == review_id)
    else:
        return None
    return await db.scalar(q.limit(1))


def _already_open(existing: uuid.UUID) -> DomainError:
    return DomainError(
        "There is already an open dispute about this. Add to it instead.",
        code=ErrorCode.INVALID_STATE,
        fields={"dispute": dispute_link(existing)},
    )


# --------------------------------------------------------------------------- opening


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
    existing = await open_case_on(db, milestone_id=milestone_id, review_id=review_id)
    if existing is not None:
        raise _already_open(existing)
    d = Dispute(
        project_id=project.id, milestone_id=milestone_id, review_id=review_id,
        contest_id=contest_id, contest_filed=contest_filed, opened_by=opened_by,
        respondent_id=respondent_id, subject_user_id=subject_user_id, category=category,
        origin=origin.value, claim=claim, requested_outcome=requested_outcome,
        process_version=1,  # the old path until D395 item 5 builds the five stages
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
    move(d, DisputeStatus.EVIDENCE)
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
    if escrow.status not in HOLDABLE:
        raise InvalidStateTransition(
            escrow.status.value, [], "There is no money held for this milestone to dispute."
        )
    existing = await open_case_on(db, milestone_id=milestone.id)
    if existing is not None:
        raise _already_open(existing)
    if category in MILESTONE_HOLDS:
        if milestone.status not in HOLD_FROM[category]:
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
    escrow.frozen_reason = FROZEN_REASON.get(category, "Dispute")
    await db.flush()
    if respondent_id is None:
        respondent_id = await _lead(db, project.id)
        if respondent_id is None or respondent_id == opened_by:
            respondent_id = project.client_id
    return await create_case(
        db, project=project, category=category, claim=claim,
        requested_outcome=requested_outcome, opened_by=opened_by, respondent_id=respondent_id,
        actor_role=actor_role, now=now, milestone_id=milestone.id,
        subject_user_id=subject_user_id, origin=origin,
        audit_after={"escrow": "FROZEN", "milestone_status": milestone.status.value},
    )  # fmt: skip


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
        evidence_deadline=d.evidence_deadline,
        created_at=d.created_at,
    )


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
        from app.services import splits  # noqa: PLC0415 - splits imports this module

        if body.milestone_id is None:  # the schema requires it; kept for the type checker
            raise NotFoundError
        return await splits.object_by_milestone(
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
            existing = await open_case_on(db, milestone_id=milestone.id)
            if existing is not None:
                raise _already_open(existing)
        dispute = await _open_with_hold(
            db, locked, milestone, category=category, body=body, opened_by=ctx.uid,
            actor_role="CLIENT" if is_client else "DEVELOPER", respondent=respondent,
            subject=subject, now=ctx.now,
        )  # fmt: skip
        if category is DisputeCategory.MEMBER_LEFT:
            await pause(db, project, dispute, ctx.now)
        await tell_parties_opened(db, project, dispute, now=ctx.now)
        out = _out(dispute, ctx.uid)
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
        and (category is DisputeCategory.MILESTONE_QUALITY or esc.status in HOLDABLE)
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
    lead = await _lead(db, project.id)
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
    from app.services import contests, platform_settings, reviews  # noqa: PLC0415

    if body.review_id is None:
        raise NotFoundError
    filed = False
    async with _system() as db:
        pid = await db.scalar(select(Review.project_id).where(Review.id == body.review_id))
        if pid is None:
            raise NotFoundError
        project = await db.scalar(select(Project).where(Project.id == pid).with_for_update())
        review = await db.scalar(
            select(Review).where(Review.id == body.review_id).with_for_update()
        )
        if project is None or review is None or review.reviewee_id != ctx.uid:
            raise NotFoundError  # only the reviewee may know it exists (§14.5)
        existing = await open_case_on(db, review_id=review.id)
        if existing is not None:
            raise _already_open(existing)
        contest = await db.scalar(
            select(ReviewContest).where(ReviewContest.review_id == review.id).with_for_update()
        )
        if contest is not None and contest.status is not ContestStatus.OPEN:
            raise InvalidStateTransition(contest.status.value, [],
                                         "This review was already decided once.")  # fmt: skip
        if contest is None:
            out, _pid = await contests.file_contest(
                db, review.id, opener_id=ctx.uid, actor_role=ctx.principal.role,
                reason=body.claim, evidence_ids=[], now=ctx.now,
            )  # fmt: skip
            contest_id, filed = out.id, True
        else:
            _version, settings = await platform_settings.get_active(db)
            deadline = reviews.contest_deadline(project, settings.review.contest_days)
            if deadline is None or ctx.now >= deadline:
                raise InvalidStateTransition(
                    review.status.value, [],
                    f"Reviews can be disputed for {settings.review.contest_days} days after they "
                    "are revealed.",
                )  # fmt: skip
            contest_id = contest.id
        dispute = await create_case(
            db, project=project, category=DisputeCategory.UNFAIR_REVIEW, claim=body.claim,
            requested_outcome=body.requested_outcome, opened_by=ctx.uid,
            respondent_id=review.reviewer_id, actor_role=ctx.principal.role, now=ctx.now,
            review_id=review.id, contest_id=contest_id, contest_filed=filed,
        )  # fmt: skip
        await tell_parties_opened(db, project, dispute, now=ctx.now)
        out_d = _out(dispute, ctx.uid)
        await db.commit()
    if filed:
        contests.queue_admin_notice(contest_id)
        reviews.after_completion(pid)  # the contested review weighs 0 now (D226)
    money_notify.queue_admin_notice(out_d.id)
    return out_d


# --------------------------------------------------------------------------- ON_HOLD (D266)


async def pause(db: AsyncSession, project: Project, d: Dispute, now: datetime) -> None:
    """A MEMBER_LEFT dispute pauses the work: IN_PROGRESS → ON_HOLD (after its own hold)."""
    d.blocking = True
    if project.status != ProjectStatus.IN_PROGRESS:
        return
    project.status = ProjectStatus.ON_HOLD
    project.on_hold_since = now
    project.version += 1
    await db.flush()
    await write_audit(
        db, action="project.on_hold", entity_type="project", entity_id=project.id,
        actor_id=None, actor_role="SYSTEM", after={"status": "ON_HOLD", "cause": "MEMBER_LEFT"},
    )  # fmt: skip
    activity.record_system(
        db, project_id=project.id, type="project.on_hold", entity_type="PROJECT",
        entity_id=project.id, actor_id=None, subject_id=None, data={"dispute_id": d.id}, at=now,
    )  # fmt: skip
    lead = await _lead(db, project.id)
    for uid in dict.fromkeys([u for u in (project.client_id, lead) if u is not None]):
        await notify(
            db, uid, NotificationType.PROJECT_ON_HOLD, title=f"“{project.title}” is paused",
            body="A dispute about a member who left must be decided first. The workspace is "
                 "read-only until then; finding a replacement goes on.",
            link=dispute_link(d.id), at=now,
        )  # fmt: skip
        await db.flush()


async def resume_if_clear(db: AsyncSession, project: Project, now: datetime) -> bool:
    """The last blocking dispute ended: ON_HOLD → IN_PROGRESS, with every paused clock moved
    later by the time on hold (pending auto-approvals, proposed splits' windows)."""
    if project.status != ProjectStatus.ON_HOLD:
        return False
    blocking = await db.scalar(
        select(func.count()).select_from(Dispute).where(
            Dispute.project_id == project.id, Dispute.blocking,
            Dispute.status.in_(list(OPEN_DISPUTES)),
        )
    )  # fmt: skip
    if blocking:
        return False
    held = now - (project.on_hold_since or now)
    if held > timedelta(0):
        subs = await db.scalars(
            select(MilestoneSubmission).where(
                MilestoneSubmission.project_id == project.id,
                MilestoneSubmission.decision == SubmissionDecision.PENDING,
                MilestoneSubmission.auto_approve_at.is_not(None),
            ).with_for_update()
        )  # fmt: skip
        for sub in subs:
            if sub.auto_approve_at is not None:
                sub.auto_approve_at = sub.auto_approve_at + held
            milestone = await db.get(Milestone, sub.milestone_id)
            if milestone is not None and milestone.auto_approve_at is not None:
                milestone.auto_approve_at = milestone.auto_approve_at + held
        splits_ = await db.scalars(
            select(ContributionSplit).where(
                ContributionSplit.project_id == project.id,
                ContributionSplit.status == SplitStatus.PROPOSED,
                ContributionSplit.deadline_at.is_not(None),
            ).with_for_update()
        )  # fmt: skip
        for row in splits_:
            if row.deadline_at is not None:
                row.deadline_at = row.deadline_at + held
                row.version += 1
    project.status = ProjectStatus.IN_PROGRESS
    project.on_hold_since = None
    project.version += 1
    await db.flush()
    await write_audit(
        db, action="project.resume", entity_type="project", entity_id=project.id,
        actor_id=None, actor_role="SYSTEM",
        after={"status": "IN_PROGRESS", "held_seconds": int(held.total_seconds())},
    )  # fmt: skip
    activity.record_system(
        db, project_id=project.id, type="project.resumed", entity_type="PROJECT",
        entity_id=project.id, actor_id=None, subject_id=None,
        data={"dispute_id": await _last_blocking(db, project.id)}, at=now,
    )  # fmt: skip
    lead = await _lead(db, project.id)
    for uid in dict.fromkeys([u for u in (project.client_id, lead) if u is not None]):
        await notify(
            db, uid, NotificationType.PROJECT_RESUMED, title=f"“{project.title}” resumed",
            body="The dispute that paused the work has ended. The workspace is open again.",
            link=f"/w/{project.id}", at=now,
        )  # fmt: skip
        await db.flush()
    return True


async def _last_blocking(db: AsyncSession, project_id: uuid.UUID) -> uuid.UUID:
    found = await db.scalar(
        select(Dispute.id).where(Dispute.project_id == project_id, Dispute.blocking)
        .order_by(Dispute.updated_at.desc(), Dispute.id.desc()).limit(1)
    )  # fmt: skip
    return found or project_id


# --------------------------------------------------------------------------- restoring a hold


async def restore_milestone(
    db: AsyncSession, project: Project, milestone: Milestone, now: datetime
) -> MilestoneStatus:
    """Undo a milestone hold exactly (a withdrawal or a rejected claim, D266, D268): the disputed
    submission is PENDING again with both auto-approval clocks resumed from where they stopped
    (never restarted), and the milestone SUBMITTED; without a submission it is ACTIVE again.
    While the project is ON_HOLD the clock moves only by the time before the hold; leaving the
    hold then moves every pending clock by the whole hold."""
    sub = await db.scalar(
        select(MilestoneSubmission)
        .where(MilestoneSubmission.milestone_id == milestone.id,
               MilestoneSubmission.decision == SubmissionDecision.DISPUTED)
        .order_by(MilestoneSubmission.round.desc()).limit(1).with_for_update()
    )  # fmt: skip
    if sub is None or sub.decided_at is None:
        milestone.status = MilestoneStatus.ACTIVE
        await db.flush()
        return milestone.status
    if project.status == ProjectStatus.ON_HOLD and project.on_hold_since is not None:
        paused = max(timedelta(0), project.on_hold_since - sub.decided_at)
    else:
        paused = max(timedelta(0), now - sub.decided_at)
    resumed = sub.auto_approve_at + paused if sub.auto_approve_at is not None else None
    sub.decision = SubmissionDecision.PENDING
    sub.decided_at = None
    sub.decided_by = None
    sub.auto_approve_at = resumed
    milestone.status = MilestoneStatus.SUBMITTED
    milestone.auto_approve_at = resumed
    await db.flush()
    return milestone.status


# --------------------------------------------------------------------------- statements


async def _load(db: AsyncSession, dispute_id: uuid.UUID, *, lock: bool = False) -> Dispute:
    q = select(Dispute).where(Dispute.id == dispute_id)
    d = await db.scalar(q.with_for_update() if lock else q)
    if d is None:
        raise NotFoundError
    return d


async def _observer(db: AsyncSession, d: Dispute, uid: uuid.UUID) -> bool:
    """Another participant of the dispute's project."""
    return await participant(db, d.project_id, uid)


async def participant(db: AsyncSession, project_id: uuid.UUID, uid: uuid.UUID) -> bool:
    """The project's client, or an ACTIVE or COMPLETED member (who left: no, D266)."""
    project = await db.get(Project, project_id)
    if project is not None and project.client_id == uid:
        return True
    found = await db.scalar(
        select(TeamMember.id).join(Team, Team.id == TeamMember.team_id).where(
            Team.project_id == project_id, TeamMember.developer_id == uid,
            TeamMember.status.in_([MemberStatus.ACTIVE, MemberStatus.COMPLETED]),
        ).limit(1)
    )  # fmt: skip
    return found is not None


async def _check_files(db: AsyncSession, project_id: uuid.UUID, ids: list[uuid.UUID]) -> None:
    """A statement's files are live files of the dispute's project (D267): no task evidence,
    nobody else's private files."""
    if not ids:
        return
    found = set(
        await db.scalars(
            select(StoredFile.id).where(
                StoredFile.id.in_(ids), StoredFile.project_id == project_id,
                StoredFile.kind == FileKind.PROJECT_FILE, StoredFile.deleted_at.is_(None),
            )
        )
    )  # fmt: skip
    if len(set(ids)) != len(ids) or found != set(ids):
        raise DomainError("Attach files of this project only.", code=ErrorCode.VALIDATION_ERROR,
                          fields={"file_ids": "Unknown file"})  # fmt: skip


async def add_statement(ctx: Ctx, dispute_id: uuid.UUID, body: StatementIn) -> StatementOut:
    """`POST /disputes/{id}/statements`: a party, while EVIDENCE (D266, D290)."""
    authorize(ctx.principal, "dispute.statement")
    async with _system() as db:
        d = await _load(db, dispute_id, lock=True)
        side = side_of(d, ctx.uid)
        if side is None:
            if await _observer(db, d, ctx.uid):
                authorize(ctx.principal, "dispute.statement", DisputeSide(None))  # 403
            raise NotFoundError
        if d.status is not DisputeStatus.EVIDENCE:
            raise InvalidStateTransition(
                d.status.value, ACTIONS[d.status], "Statements are taken while evidence is open."
            )
        mine = await db.scalar(
            select(func.count()).select_from(DisputeStatement)
            .where(DisputeStatement.dispute_id == d.id, DisputeStatement.author_id == ctx.uid)
        )  # fmt: skip
        if (mine or 0) >= DISPUTE_STATEMENTS_PER_PARTY:
            raise DomainError(
                f"You have added {DISPUTE_STATEMENTS_PER_PARTY} statements, the most a party may.",
                code=ErrorCode.INVALID_STATE,
            )
        await _check_files(db, d.project_id, body.file_ids)
        row = DisputeStatement(dispute_id=d.id, author_id=ctx.uid, body=body.body.strip(),
                               file_ids=body.file_ids, created_at=ctx.now)  # fmt: skip
        db.add(row)
        await db.flush()
        await write_audit(
            db, action="dispute.statement", entity_type="dispute", entity_id=d.id,
            actor_id=ctx.uid, actor_role=ctx.principal.role,
            after={"side": side, "files": len(body.file_ids)},
        )  # fmt: skip
        activity.record_system(
            db, project_id=d.project_id, type="dispute.statement", entity_type="DISPUTE",
            entity_id=d.id, actor_id=ctx.uid, subject_id=None,
            data={"dispute_id": d.id, "category": d.category.value,
                  "milestone_id": d.milestone_id}, at=ctx.now,
        )  # fmt: skip
        project = await db.get(Project, d.project_id)
        title = project.title if project else "your project"
        others = [u for u in parties(d) if u != ctx.uid]
        for uid in others:
            await notify(
                db, uid, NotificationType.DISPUTE_STATEMENT,
                title="A new statement in your dispute",
                body=f"The other side added a statement on “{title}”.",
                link=dispute_link(d.id), at=ctx.now,
                email=EmailSpec("dispute_statement", {"project": title}),
            )  # fmt: skip
            await db.flush()
        if await _everyone_spoke(db, d):
            await to_under_review(db, d, ctx.now, cause="ALL_PARTIES")
        names = await display_names(db, [ctx.uid])
        out = StatementOut(id=row.id, author=names.get(ctx.uid, "You"), side=side,
                           mine=True, body=row.body, file_ids=list(row.file_ids),
                           created_at=row.created_at)  # fmt: skip
        await db.commit()
    money_notify.queue_admin_notice(dispute_id)
    return out


async def _everyone_spoke(db: AsyncSession, d: Dispute) -> bool:
    spoke = set(
        await db.scalars(
            select(DisputeStatement.author_id).where(DisputeStatement.dispute_id == d.id)
        )
    )
    return all(p in spoke for p in parties(d))


async def to_under_review(db: AsyncSession, d: Dispute, now: datetime, *, cause: str) -> None:
    """EVIDENCE → UNDER_REVIEW: the deadline passed or every party has spoken (D266)."""
    move(d, DisputeStatus.UNDER_REVIEW)
    await db.flush()
    await write_audit(
        db, action="dispute.under_review", entity_type="dispute", entity_id=d.id, actor_id=None,
        actor_role="SYSTEM", after={"cause": cause},
    )  # fmt: skip
    activity.record_system(
        db, project_id=d.project_id, type="dispute.under_review", entity_type="DISPUTE",
        entity_id=d.id, actor_id=None, subject_id=None,
        data={"dispute_id": d.id, "category": d.category.value, "milestone_id": d.milestone_id},
        at=now,
    )  # fmt: skip
    for uid in parties(d):
        await notify(
            db, uid, NotificationType.DISPUTE_UNDER_REVIEW, title="Your dispute is with an admin",
            body="The evidence window has closed. An admin will decide and give a reason.",
            link=dispute_link(d.id), at=now,
        )  # fmt: skip
        await db.flush()


async def expire_windows(now: datetime) -> int:
    """`lifecycle.expire`'s dispute part (§11): every case whose evidence deadline has passed
    moves to UNDER_REVIEW, each re-checked under its lock."""
    async with _system() as db:
        ids = list(
            await db.scalars(
                select(Dispute.id).where(
                    Dispute.status == DisputeStatus.EVIDENCE, Dispute.evidence_deadline <= now
                ).order_by(Dispute.evidence_deadline, Dispute.id).limit(500)
            )
        )  # fmt: skip
    moved = 0
    for dispute_id in ids:
        async with _system() as db:
            d = await _load(db, dispute_id, lock=True)
            if (
                d.status is not DisputeStatus.EVIDENCE
                or d.evidence_deadline is None
                or (d.evidence_deadline > now)
            ):
                continue
            await to_under_review(db, d, now, cause="DEADLINE")
            await db.commit()
            moved += 1
    return moved


# --------------------------------------------------------------------------- withdraw


async def withdraw(
    ctx: Ctx, dispute_id: uuid.UUID, idempotency_key: str | None = None
) -> DisputeOut:
    """`POST /disputes/{id}/withdraw` (D266, D269, D295): the opener undoes the hold exactly; a
    repeat with the same key returns the stored answer."""
    authorize(ctx.principal, "dispute.withdraw")
    from app.core import idempotency  # noqa: PLC0415
    from app.services.submissions import lock_project_money  # noqa: PLC0415

    key = idempotency.parse_key(idempotency_key)
    fingerprint = idempotency.request_fingerprint(
        "POST", f"/api/v1/disputes/{dispute_id}/withdraw", {}
    )
    async with _system() as db:
        stored = await idempotency.begin(
            db, user_id=ctx.uid, key=key, fingerprint=fingerprint, now=ctx.now
        )
        if stored is not None:
            await db.rollback()
            return DisputeOut.model_validate(stored.body)
        pid = await db.scalar(select(Dispute.project_id).where(Dispute.id == dispute_id))
        if pid is None:
            raise NotFoundError
        locked = await lock_project_money(db, pid)
        d = await _load(db, dispute_id)  # read first; locked last in withdraw_in (D268's order)
        side = side_of(d, ctx.uid)
        if side is None and not await _observer(db, d, ctx.uid):
            raise NotFoundError
        authorize(ctx.principal, "dispute.withdraw", DisputeSide(side))
        rerun = await withdraw_in(
            db, locked, d, actor_id=ctx.uid, actor_role=ctx.principal.role, now=ctx.now
        )
        d = await _load(db, dispute_id)
        out = _out(d, ctx.uid)
        await idempotency.complete(
            db, user_id=ctx.uid, key=key, status_code=200, body=out.model_dump(mode="json")
        )
        await db.commit()
    if rerun is not None:
        from app.services import reviews  # noqa: PLC0415

        reviews.after_completion(rerun)  # the review counts again (D269)
    await monitoring.mark_dirty(pid, ctx.now)
    client_trust.touch(pid)
    return out


async def withdraw_in(
    db: AsyncSession, locked: Any, d: Dispute, *, actor_id: uuid.UUID, actor_role: str,
    now: datetime,
) -> uuid.UUID | None:  # fmt: skip
    """The withdrawal under the caller's money locks (project → milestones → escrows), then the
    submission, split, review, contest and the dispute itself. Returns the project whose
    reputation update must re-run after the commit (a contest it filed was rejected), if any."""
    from app.services import contests, payouts, splits  # noqa: PLC0415
    from app.services import escrow as escrow_svc  # noqa: PLC0415

    project: Project = locked.project
    if d.origin == DisputeOrigin.CANCELLATION.value:
        raise InvalidStateTransition(
            d.status.value, [], "A dispute opened by a cancellation can't be withdrawn."
        )
    milestone = locked.milestones.get(d.milestone_id) if d.milestone_id else None
    esc = locked.escrows.get(d.milestone_id) if d.milestone_id else None
    contest_project: uuid.UUID | None = None
    # Lock the rest in order, then the dispute, and re-check its state.
    row = await splits.lock_split(db, milestone.id) if milestone is not None else None
    if d.review_id is not None:
        await db.scalar(select(Review).where(Review.id == d.review_id).with_for_update())
        await db.scalar(select(ReviewContest).where(ReviewContest.review_id == d.review_id)
                        .with_for_update())  # fmt: skip
    d = await _load(db, d.id, lock=True)
    move(d, DisputeStatus.WITHDRAWN)
    d.withdrawn_at = now
    changes: dict[str, Any] = {}
    if milestone is not None and esc is not None and esc.status is EscrowStatus.FROZEN:
        await payouts.unfreeze(db, esc)
        changes["escrow"] = "FUNDED"
        if d.category is DisputeCategory.PAYMENT_SPLIT and row is not None:
            changes["split"] = await _undo_split_hold(db, locked, milestone, esc, row, now=now,
                                                      actor_id=actor_id)  # fmt: skip
        elif milestone.status == MilestoneStatus.DISPUTED:
            changes["milestone"] = (await restore_milestone(db, project, milestone, now)).value
    if d.category is DisputeCategory.UNFAIR_REVIEW and d.contest_filed and d.review_id:
        contest = await db.scalar(select(ReviewContest).where(
            ReviewContest.review_id == d.review_id))  # fmt: skip
        if contest is not None and contest.status is ContestStatus.OPEN:
            _to, contest_project = await contests.decide_contest_in(
                db, d.review_id, ContestStatus.REJECTED,
                "Withdrawn by the reviewee with their dispute.", actor_id=actor_id,
                actor_role=actor_role, now=now,
            )  # fmt: skip
            changes["contest"] = "REJECTED"
    await db.flush()
    await write_audit(
        db, action="dispute.withdraw", entity_type="dispute", entity_id=d.id, actor_id=actor_id,
        actor_role=actor_role, after={"status": "WITHDRAWN", **changes},
    )  # fmt: skip
    activity.record_system(
        db, project_id=d.project_id, type="dispute.withdrawn", entity_type="DISPUTE",
        entity_id=d.id, actor_id=actor_id, subject_id=None,
        data={"dispute_id": d.id, "category": d.category.value, "milestone_id": d.milestone_id},
        at=now,
    )  # fmt: skip
    if d.blocking:
        await resume_if_clear(db, project, now)
    if project.status == ProjectStatus.IN_PROGRESS:
        from app.algorithms import weeks  # noqa: PLC0415

        await escrow_svc.activate_ready(db, project, weeks.dhaka_date(now), now)
    for uid in parties(d):
        if uid != actor_id:
            await notify(
                db, uid, NotificationType.DISPUTE_WITHDRAWN, title="A dispute was withdrawn",
                body=f"The dispute on “{project.title}” was withdrawn by the person who opened "
                     "it. Everything it held is back as it was.",
                link=dispute_link(d.id), at=now,
            )  # fmt: skip
            await db.flush()
    return contest_project


async def _undo_split_hold(
    db: AsyncSession, locked: Any, milestone: Milestone, esc: Escrow, row: ContributionSplit,
    *, now: datetime, actor_id: uuid.UUID,
) -> str:  # fmt: skip
    """A withdrawn split objection (D266): approved meanwhile → released now on the default split;
    the team changed → WITHDRAWN; otherwise PROPOSED with a fresh objection window."""
    from app.services import payouts, platform_settings, splits  # noqa: PLC0415

    if row.status is not SplitStatus.DISPUTED:
        return row.status.value
    if milestone.status in REOPENABLE_WORK:
        row.status = SplitStatus.WITHDRAWN
        row.deadline_at = None
        row.version += 1
        await db.flush()
        sub = await db.scalar(
            select(MilestoneSubmission).where(
                MilestoneSubmission.milestone_id == milestone.id,
                MilestoneSubmission.decision.in_(
                    [SubmissionDecision.APPROVED, SubmissionDecision.AUTO_APPROVED]),
            ).order_by(MilestoneSubmission.round.desc()).limit(1).with_for_update()
        )  # fmt: skip
        if sub is None or sub.rating is None:
            raise InvalidStateTransition(milestone.status.value, [], "The approval is missing.")
        result = await payouts.release(
            db, project=locked.project, team=locked.team, milestone=milestone, escrow=esc,
            submission=sub, rating=sub.rating, now=now, actor=actor_id,
        )  # fmt: skip
        if not result.released:
            raise InvalidStateTransition(esc.status.value, [], "The payment couldn't be released.")
        return "DEFAULT_APPLIED"
    current = await splits.split_members(db, locked.team, milestone)
    if {m.id for m in current} != set(row.members):
        row.status = SplitStatus.WITHDRAWN
        row.deadline_at = None
    else:
        _version, values = await platform_settings.get_active(db)
        row.status = SplitStatus.PROPOSED
        row.deadline_at = now + timedelta(hours=values.split.objection_hours)
    row.version += 1
    await db.flush()
    return row.status.value


# --------------------------------------------------------------------------- notices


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
    targets = [u for u in parties(d) if u != d.opened_by]
    if d.milestone_id is not None:
        team = await db.scalar(select(Team).where(Team.project_id == project.id))
        members = await money_notify.team_developers(db, team) if team is not None else []
        targets += [project.client_id, *members]
    what = "a review" if d.category is DisputeCategory.UNFAIR_REVIEW else (
        "a milestone" if d.milestone_id is not None else "the project"
    )  # fmt: skip
    for uid in dict.fromkeys(targets):
        party = side_of(d, uid) is not None
        if uid == d.opened_by or (uid in told and not party):  # parties still get the prompt
            continue
        await notify(
            db, uid, NotificationType.DISPUTE_OPENED, title=f"Dispute opened on “{project.title}”",
            body=f"A dispute about {what} names you. Add your statement within 72 hours."
            if party else "The money for this milestone is on hold until an admin decides.",
            link=dispute_link(d.id), at=now,
            email=EmailSpec("dispute_opened", {"project": project.title, "milestone": what}),
        )  # fmt: skip
        await db.flush()


# --------------------------------------------------------------------------- reads


def cursor_for(at: datetime, did: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(json.dumps([at.isoformat(), str(did)]).encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        at, did = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(at), uuid.UUID(str(did))
    except (ValueError, TypeError, binascii.Error) as exc:
        raise DomainError("That page link is invalid.", code=ErrorCode.BAD_REQUEST,
                          fields={"cursor": "Invalid"}) from exc  # fmt: skip


async def evidence_tabs(db: AsyncSession, d: Dispute) -> list[EvidenceTab]:
    """The tabs of a case: the kinds captured at opening, in the screen's order; GITHUB always
    (D267). A case backfilled by the migration has fewer (D296)."""
    rows = {
        r.kind: r
        for r in await db.scalars(select(DisputeEvidence).where(DisputeEvidence.dispute_id == d.id))
    }
    kinds = [k.value for k in EvidenceKind if k.value in rows or k is EvidenceKind.GITHUB]
    out = []
    for k in kinds:
        r = rows.get(k)
        out.append(EvidenceTab(
            kind=k,
            captured=r is not None, total=int((r.snapshot if r else {}).get("total", 0)),
            truncated=bool(r.truncated) if r is not None else False,
        ))  # fmt: skip
    return out


def evidence_out(
    kind: str, row: DisputeEvidence | None, snapshot: dict[str, Any]
) -> DisputeEvidenceOut:
    return DisputeEvidenceOut(
        kind=kind,
        as_of=snapshot.get("as_of"), source=snapshot.get("source"),
        total=int(snapshot.get("total", 0)), truncated=bool(row.truncated) if row else False,
        note=snapshot.get("note") if row is not None else dispute_evidence.NOT_CAPTURED,
        items=list(snapshot.get("items", [])),
    )  # fmt: skip


def outcome_out(d: Dispute) -> OutcomeOut | None:
    if d.status is not DisputeStatus.RESOLVED or not d.outcome or d.resolved_at is None:
        return None
    return OutcomeOut(kind=d.outcome.get("kind", "NO_ACTION"), release_bp=d.outcome.get(
        "release_bp"), reason=d.decision_reason or "", decided_at=d.resolved_at)  # fmt: skip


async def _view(db: AsyncSession, ctx: Ctx, d: Dispute) -> DisputeView:
    side = side_of(d, ctx.uid)
    if side is None and not await _observer(db, d, ctx.uid):
        raise NotFoundError
    project = await db.get(Project, d.project_id)
    milestone = await db.get(Milestone, d.milestone_id) if d.milestone_id else None
    names = await display_names(db, parties(d))
    party = side is not None
    statements: list[StatementOut] = []
    if party:
        # The reviewer of an UNFAIR_REVIEW case never sees which files the reviewee chose (D226).
        hide_other_files = d.category is DisputeCategory.UNFAIR_REVIEW and side == "RESPONDENT"
        rows = list(await db.scalars(
            select(DisputeStatement).where(DisputeStatement.dispute_id == d.id)
            .order_by(DisputeStatement.created_at, DisputeStatement.id)))  # fmt: skip
        for s in rows:
            mine = s.author_id == ctx.uid
            statements.append(StatementOut(
                id=s.id, author=names.get(s.author_id, "Deleted user"),
                side=side_of(d, s.author_id),
                mine=mine, body=s.body,
                file_ids=None if (hide_other_files and not mine) else list(s.file_ids),
                created_at=s.created_at,
            ))  # fmt: skip
    mine_count = sum(1 for s in statements if s.mine)
    your_amount = None
    if party and d.outcome and d.status is DisputeStatus.RESOLVED:
        your_amount = int((d.outcome.get("paid_by_user") or {}).get(str(ctx.uid), 0)) or None
        if ctx.uid == (project.client_id if project else None):
            your_amount = int(d.outcome.get("refund_paisa") or 0) or None
    access = DisputeSide(side)
    return DisputeView(
        view="PARTY" if party else "OBSERVER", id=d.id, project_id=d.project_id,
        project_title=project.title if project else "", milestone_id=d.milestone_id,
        milestone_name=milestone.name if milestone else None, review_id=d.review_id,
        category=d.category.value, status=d.status.value,
        origin=d.origin,
        side=side,
        opener=names.get(d.opened_by, "Deleted user"),
        respondent=names.get(d.respondent_id, "Deleted user"),
        subject=names.get(d.subject_user_id, "Deleted user") if d.subject_user_id else None,
        claim=d.claim if party else None,
        requested_outcome=d.requested_outcome if party else None,
        evidence_deadline=d.evidence_deadline, statements=statements,
        statements_left=max(0, DISPUTE_STATEMENTS_PER_PARTY - mine_count) if party else 0,
        evidence=await evidence_tabs(db, d) if party else [],
        outcome=outcome_out(d), your_amount_paisa=your_amount,
        blocks_project=d.blocking and d.status in OPEN_DISPUTES,
        can_post_statement=party and d.status is DisputeStatus.EVIDENCE
        and mine_count < DISPUTE_STATEMENTS_PER_PARTY
        and allowed(ctx.principal, "dispute.statement", access),
        can_withdraw=d.status in (DisputeStatus.OPEN, DisputeStatus.EVIDENCE)
        and d.origin == DisputeOrigin.PARTY.value
        and allowed(ctx.principal, "dispute.withdraw", access),
        created_at=d.created_at, server_time=ctx.now,
    )  # fmt: skip


async def get_dispute(ctx: Ctx, dispute_id: uuid.UUID) -> DisputeView:
    """`GET /disputes/{id}`: the party view or the observer view; 404 for anyone else."""
    authorize(ctx.principal, "dispute.read")
    if ctx.principal.is_admin:
        raise NotFoundError  # admins read cases through /admin/disputes (§14.17)
    async with _system() as db:
        d = await _load(db, dispute_id)
        return await _view(db, ctx, d)


async def get_evidence(ctx: Ctx, dispute_id: uuid.UUID, kind: str) -> DisputeEvidenceOut:
    """`GET /disputes/{id}/evidence/{kind}` (D293): the party's reduced view."""
    authorize(ctx.principal, "dispute.read")
    async with _system() as db:
        d = await _load(db, dispute_id)
        side = side_of(d, ctx.uid)
        if side is None:
            raise NotFoundError
        row = await db.scalar(select(DisputeEvidence).where(
            DisputeEvidence.dispute_id == d.id, DisputeEvidence.kind == kind))  # fmt: skip
        snap = row.snapshot if row is not None else {"items": [], "total": 0}
        hide = d.category is DisputeCategory.UNFAIR_REVIEW and side == "RESPONDENT"
        return evidence_out(kind, row, dispute_evidence.for_party(kind, snap, hide_files=hide))


def _list_item(d: Dispute, uid: uuid.UUID, title: str, milestone: str | None) -> DisputeListItem:
    return DisputeListItem(
        id=d.id, project_id=d.project_id, project_title=title, milestone_name=milestone,
        category=d.category.value, status=d.status.value,
        side=side_of(d, uid),
        evidence_deadline=d.evidence_deadline, created_at=d.created_at, resolved_at=d.resolved_at,
    )  # fmt: skip


async def _page(db: AsyncSession, q: Any, uid: uuid.UUID, cursor: str | None) -> DisputeList:
    if cursor is not None:
        at, did = decode_cursor(cursor)
        q = q.where((Dispute.created_at < at) | ((Dispute.created_at == at) & (Dispute.id < did)))
    rows = (await db.execute(
        q.add_columns(Project.title, Milestone.name)
        .join(Project, Project.id == Dispute.project_id)
        .outerjoin(Milestone, Milestone.id == Dispute.milestone_id)
        .order_by(Dispute.created_at.desc(), Dispute.id.desc()).limit(PAGE + 1)
    )).all()  # fmt: skip
    more = len(rows) > PAGE
    rows = rows[:PAGE]
    items = [_list_item(d, uid, title, name) for d, title, name in rows]
    return DisputeList(
        items=items, open_count=sum(1 for i in items if i.status in ("EVIDENCE", "UNDER_REVIEW")),
        next_cursor=cursor_for(rows[-1][0].created_at, rows[-1][0].id) if more and rows else None,
    )  # fmt: skip


async def my_disputes(ctx: Ctx, cursor: str | None = None) -> DisputeList:
    """`GET /me/disputes` (D292): the cases you are a party to, and a client's projects' cases."""
    authorize(ctx.principal, "dispute.mine")
    async with _system() as db:
        mine = or_(
            Dispute.opened_by == ctx.uid, Dispute.respondent_id == ctx.uid,
            Dispute.subject_user_id == ctx.uid,
            Dispute.project_id.in_(select(Project.id).where(Project.client_id == ctx.uid)),
        )  # fmt: skip
        return await _page(db, select(Dispute).where(mine), ctx.uid, cursor)


async def project_disputes(
    ctx: Ctx, project_id: uuid.UUID, cursor: str | None = None
) -> DisputeList:
    """`GET /projects/{id}/disputes` (D292): the workspace tab, for the project's participants."""
    authorize(ctx.principal, "dispute.read")
    async with _system() as db:
        project = await db.get(Project, project_id)
        if project is None:
            raise NotFoundError
        if not ctx.principal.is_admin and not await participant(db, project_id, ctx.uid):
            raise NotFoundError
        return await _page(db, select(Dispute).where(Dispute.project_id == project_id), ctx.uid,
                           cursor)  # fmt: skip


async def has_disputes(db: AsyncSession, project_id: uuid.UUID) -> tuple[int, int]:
    """(all, open) disputes of a project, for the workspace tab bar (§13.4 "+ Disputes when
    any")."""
    total = await db.scalar(
        select(func.count()).select_from(Dispute).where(Dispute.project_id == project_id)
    )
    open_ = await db.scalar(
        select(func.count()).select_from(Dispute).where(
            Dispute.project_id == project_id, Dispute.status.in_(list(OPEN_DISPUTES)))
    )  # fmt: skip
    return int(total or 0), int(open_ or 0)
