"""Opening a dispute with the five stages (spec §25.6.1–25.6.3; policy 9.1–9.3; D379, D380, D417,
D419, D426).

`open_case` checks who may open the category against whom, the project's and the milestone's
state and, for abandonment, the inactivity; `start` then writes the case with its evidence snapshot
and enters its first stage. Only a category that can hold money freezes anything, and only the
disputed milestone's escrow (policy 6.4). Everything is one SYSTEM transaction under the money
locks, in the order every money write uses: project, milestones, escrows, submission, split.

Opening says nothing about who is right: nobody's reputation, score or trust changes."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dispute_cases as rules
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.canonical import sha256_hex
from app.core.clock import display_time, to_display
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.fair_work_types import ThreadKind
from app.core.money_types import (
    AlertSeverity,
    DisputeOrigin,
    EscrowStatus,
    SplitStatus,
    SubmissionDecision,
)
from app.core.money_types import DisputeCategory as C
from app.core.money_types import DisputeStatus as S
from app.core.notification_types import NotificationType
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.money import ContributionSplit, Dispute, Escrow, MilestoneSubmission
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.models.workspace import ActivityEvent, DiscussionThread, Task
from app.schemas.dispute_opening import CaseIn
from app.schemas.money import DisputeOut
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import (
    activity,
    client_trust,
    dispute_evidence,
    disputes,
    money_notify,
    monitoring,
)
from app.services import dispute_stages as stages
from app.services.context import Ctx
from app.services.team import ACTIVITY_SIGNALS

R = rules.Role
# From which milestone states a category's hold starts; the others need the escrow only.
HOLD_FROM: dict[C, frozenset[MilestoneStatus]] = {
    C.MILESTONE_QUALITY: frozenset({MilestoneStatus.SUBMITTED}),
    C.PAYMENT: frozenset({MilestoneStatus.CHANGES_REQUESTED, MilestoneStatus.SUBMITTED}),
    C.MEMBER_LEFT: frozenset({MilestoneStatus.ACTIVE, MilestoneStatus.SUBMITTED}),
    C.OTHER: frozenset({MilestoneStatus.ACTIVE, MilestoneStatus.SUBMITTED}),
}
MEMBER_SIGNALS = (*ACTIVITY_SIGNALS, "milestone.submitted")


@dataclass(frozen=True)
class NewCase:
    """What opens, after the checks. `events` are `{"date", "text"}`."""

    category: C
    claim: str
    wish: str
    opened_by: uuid.UUID
    respondent_id: uuid.UUID
    actor_role: str
    events: list[dict[str, str]]
    wish_text: str | None = None
    milestone_id: uuid.UUID | None = None
    review_id: uuid.UUID | None = None
    contest_id: uuid.UUID | None = None
    contest_filed: bool = False
    task_id: uuid.UUID | None = None
    subject_user_id: uuid.UUID | None = None
    linked_dispute_id: uuid.UUID | None = None
    origin: DisputeOrigin = DisputeOrigin.PARTY
    file_ids: list[uuid.UUID] = field(default_factory=list)
    serious: bool = False


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _bad(name: str, message: str) -> DomainError:
    return DomainError(message, code=ErrorCode.VALIDATION_ERROR, fields={name: message})


# --------------------------------------------------------------------------- who may open it


async def roles(db: AsyncSession, project: Project, team: Team) -> dict[uuid.UUID, rules.Role]:
    """Everyone with a place in the project. Someone who left and came back has the later one."""
    out: dict[uuid.UUID, rules.Role] = {}
    members = await db.scalars(
        select(TeamMember)
        .where(TeamMember.team_id == team.id)
        .order_by(TeamMember.created_at, TeamMember.id)
    )
    for m in members:
        if m.status in (MemberStatus.ACTIVE, MemberStatus.COMPLETED):
            out[m.developer_id] = R.LEAD if m.is_lead else R.MEMBER
        elif m.status in (MemberStatus.LEFT, MemberStatus.REMOVED):
            out[m.developer_id] = R.PAST_MEMBER
    out[project.client_id] = R.CLIENT
    return out


def _respondent(
    category: C, people: dict[uuid.UUID, rules.Role], opener: uuid.UUID, named: uuid.UUID | None
) -> uuid.UUID:
    """The other side: the person named, or the only one the category allows."""
    mine = people.get(opener)
    if mine is None or mine is R.PAST_MEMBER:
        raise NotFoundError
    if mine not in rules.RULES[category].respondents:
        raise ForbiddenError("Your role in this project can't open this kind of dispute.")
    possible = [u for u, r in people.items() if u != opener and rules.may_open(category, mine, r)]
    if named is not None:
        if named not in possible:
            raise _bad("respondent_id", "Choose a person this kind of dispute can be about.")
        return named
    if not possible:
        raise _bad("respondent_id", "Nobody in this project can answer this kind of dispute.")
    if len(possible) > 1:
        raise _bad("respondent_id", "Choose who the dispute is about.")
    return possible[0]


def _check_project(
    category: C, project: Project, now: datetime, settings: PlatformSettingsValues
) -> None:
    ended = project.review_window_opens_at or project.completed_at or project.cancelled_at
    if rules.project_allows(
        category, project.status.value, ended, now, settings.dispute.ip_window_days
    ):
        return
    message = "This kind of dispute can't be opened in the project's current state."
    if project.status is ProjectStatus.ON_HOLD:
        message = "This project is paused for a dispute; open this once it is decided."
    raise InvalidStateTransition(project.status.value, [], message)


# --------------------------------------------------------------------------- the milestone


async def _check_payment(
    db: AsyncSession, project: Project, milestone: Milestone, now: datetime
) -> None:
    """The lead's payment case: an unfair change request, a review past its period, or a ready
    milestone the client didn't fund in time (§25.6.1)."""
    if milestone.status is MilestoneStatus.CHANGES_REQUESTED:
        return
    if milestone.status is MilestoneStatus.SUBMITTED:
        sent = await db.scalar(
            select(func.max(MilestoneSubmission.submitted_at)).where(
                MilestoneSubmission.milestone_id == milestone.id
            )
        )
        due = sent + timedelta(days=project.review_days) if sent is not None else now
        if now > due:
            return
        raise InvalidStateTransition(
            milestone.status.value, [], f"The client has until {display_time(due)} to review it."
        )
    if milestone.status is MilestoneStatus.PLANNED and milestone.ready_at is not None:
        due = milestone.ready_at + timedelta(days=project.funding_days)
        if now > due:
            return
        raise InvalidStateTransition(
            milestone.status.value, [], f"The client has until {display_time(due)} to fund it."
        )
    raise InvalidStateTransition(
        milestone.status.value, [],
        "Open a payment dispute about a change request, a review that is late or a milestone "
        "that waits for its funding.",
    )  # fmt: skip


async def hold(
    db: AsyncSession, milestone: Milestone, escrow: Escrow, category: C, *,
    actor: uuid.UUID, now: datetime,
) -> None:  # fmt: skip
    """Freeze the milestone's escrow and, unless the case is about its split, the milestone and a
    round that waits for the client. A round the client already answered stays as it was: that
    answer is final, and the case is about it (D419)."""
    if escrow.status not in disputes.HOLDABLE:
        raise InvalidStateTransition(
            escrow.status.value, [], "There is no money held for this milestone to dispute."
        )
    if category in HOLD_FROM:
        if milestone.status not in HOLD_FROM[category]:
            raise InvalidStateTransition(
                milestone.status.value, [], "This milestone can't be disputed in its current state."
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
            pending.decided_by = actor
        milestone.status = MilestoneStatus.DISPUTED
        milestone.auto_approve_at = None
    escrow.status = EscrowStatus.FROZEN
    escrow.frozen_reason = disputes.FROZEN_REASON.get(category, "Dispute about the payment")
    await db.flush()


async def _split_in_dispute(
    db: AsyncSession, ctx: Ctx, locked: Any, milestone: Milestone
) -> ContributionSplit:
    """A member's objection: only one of the split's members, only while it is proposed (D187)."""
    row = await db.scalar(
        select(ContributionSplit)
        .where(ContributionSplit.milestone_id == milestone.id)
        .with_for_update()
    )
    if row is None or row.status is not SplitStatus.PROPOSED:
        raise InvalidStateTransition(
            row.status.value if row else "NONE", [], "There is no proposed split to object to."
        )
    mine = await db.scalar(
        select(TeamMember.id).where(
            TeamMember.team_id == locked.team.id, TeamMember.developer_id == ctx.uid,
            TeamMember.id.in_(row.members),
        ).limit(1)
    )  # fmt: skip
    if mine is None:
        raise ForbiddenError("Only the members of this split agree or object to it.")
    row.status = SplitStatus.DISPUTED
    row.deadline_at = None
    row.version += 1
    await db.flush()
    return row


# --------------------------------------------------------------------------- abandonment


async def _last_event(
    db: AsyncSession, project_id: uuid.UUID, uid: uuid.UUID, types: tuple[str, ...] | None = None
) -> datetime | None:
    q = select(func.max(ActivityEvent.at)).where(
        ActivityEvent.project_id == project_id, ActivityEvent.actor_id == uid
    )
    q = q.where(ActivityEvent.type.in_(types)) if types is not None else q.where(
        ActivityEvent.type.not_like("dispute.%")
    )  # fmt: skip
    return await db.scalar(q)


async def _waiting_on_client(db: AsyncSession, project: Project) -> datetime | None:
    """Since when something has waited for the client: a round to review, a ready milestone to
    fund, a question to answer."""
    since = [
        await db.scalar(
            select(func.min(MilestoneSubmission.submitted_at)).where(
                MilestoneSubmission.project_id == project.id,
                MilestoneSubmission.decision == SubmissionDecision.PENDING,
            )
        ),
        await db.scalar(
            select(func.min(Milestone.ready_at)).where(
                Milestone.project_id == project.id, Milestone.status == MilestoneStatus.PLANNED
            )
        ),
        await db.scalar(
            select(func.min(DiscussionThread.created_at)).where(
                DiscussionThread.project_id == project.id,
                DiscussionThread.kind == ThreadKind.QUESTION.value,
                DiscussionThread.answered_at.is_(None),
                DiscussionThread.created_by != project.client_id,
            )
        ),
    ]
    return min((s for s in since if s is not None), default=None)


async def check_abandoned(
    db: AsyncSession,
    project: Project,
    team: Team,
    respondent: uuid.UUID,
    *,
    now: datetime,
    days: int,
) -> None:
    """§25.6.2: nothing from this person for `days` days. The time a project was paused doesn't
    count: nobody can work in a workspace that is read-only."""
    until = project.on_hold_since if project.status is ProjectStatus.ON_HOLD else None
    resumed = await db.scalar(
        select(func.max(ActivityEvent.at)).where(
            ActivityEvent.project_id == project.id, ActivityEvent.type == "project.resumed"
        )
    )
    if respondent == project.client_id:
        waiting = await _waiting_on_client(db, project)
        if waiting is None:
            raise DomainError("Nothing in this project is waiting for the client.",
                              code=ErrorCode.NOT_INACTIVE)  # fmt: skip
        last = await _last_event(db, project.id, respondent)
        start = waiting
    else:
        last = await _last_event(db, project.id, respondent, MEMBER_SIGNALS)
        start = await db.scalar(
            select(func.max(TeamMember.joined_at)).where(
                TeamMember.team_id == team.id, TeamMember.developer_id == respondent
            )
        )
    since = max((t for t in (last, start, resumed) if t is not None), default=now)
    if min(now, until or now) - since >= timedelta(days=days):
        return
    raise DomainError(
        f"This person was active, or could last act, on {display_time(since)}. An abandonment "
        f"case opens after {days} days.",
        code=ErrorCode.NOT_INACTIVE, fields={"last_active_at": since.isoformat()},
    )  # fmt: skip


# --------------------------------------------------------------------------- writing the case


def content(case: NewCase, project_id: uuid.UUID) -> dict[str, Any]:
    """What the opening says, as hashed (§25.9): the same words give the same hash."""
    return {
        "project_id": str(project_id), "category": case.category.value,
        "milestone_id": str(case.milestone_id) if case.milestone_id else None,
        "review_id": str(case.review_id) if case.review_id else None,
        "task_id": str(case.task_id) if case.task_id else None,
        "opened_by": str(case.opened_by), "respondent_id": str(case.respondent_id),
        "claim": case.claim, "events": case.events, "requested_outcome": case.wish,
        "requested_text": case.wish_text, "file_ids": [str(f) for f in case.file_ids],
    }  # fmt: skip


async def start(
    db: AsyncSession, project: Project, case: NewCase, *, now: datetime,
    settings: PlatformSettingsValues,
) -> Dispute:  # fmt: skip
    """Write the case, take the snapshot and enter the first stage, in the caller's transaction and
    under its locks."""
    d = Dispute(
        project_id=project.id, milestone_id=case.milestone_id, review_id=case.review_id,
        contest_id=case.contest_id, contest_filed=case.contest_filed, opened_by=case.opened_by,
        respondent_id=case.respondent_id, subject_user_id=case.subject_user_id,
        category=case.category, origin=case.origin.value, claim=case.claim,
        requested_outcome=case.wish, requested_text=case.wish_text, events=case.events,
        file_ids=case.file_ids, task_id=case.task_id, linked_dispute_id=case.linked_dispute_id,
        sha256=sha256_hex(content(case, project.id)), process_version=2, created_at=now,
    )  # fmt: skip
    db.add(d)
    try:
        await db.flush()
    except IntegrityError as exc:  # two openings raced past the check (the unique index)
        raise DomainError("There is already an open dispute about this.",
                          code=ErrorCode.INVALID_STATE) from exc  # fmt: skip
    await write_audit(
        db, action="dispute.open", entity_type="dispute", entity_id=d.id,
        actor_id=case.opened_by, actor_role=case.actor_role,
        after={"category": case.category.value, "origin": case.origin.value,
               "serious": case.serious, "sha256": d.sha256},
    )  # fmt: skip
    await dispute_evidence.build(db, d, now)
    activity.record_system(
        db, project_id=project.id, type="dispute.opened", entity_type="DISPUTE", entity_id=d.id,
        actor_id=case.opened_by if case.origin is DisputeOrigin.PARTY else None, subject_id=None,
        data={"dispute_id": d.id, "category": case.category.value,
              "milestone_id": case.milestone_id}, at=now,
    )  # fmt: skip
    first = rules.first_stage(case.category, serious=case.serious)
    if case.origin is DisputeOrigin.ADMIN:
        first = S.EVIDENCE  # nobody to negotiate with (§25.6.6)
    await stages.enter(db, d, first, now=now, settings=settings, cause="OPENED")
    if case.serious:
        from app.services import admin_alerts  # noqa: PLC0415 - imports the dispute services

        await admin_alerts.raise_alert(
            db, type_="dispute.serious", severity=AlertSeverity.HIGH, entity_type="dispute",
            entity_id=d.id, message="A dispute reports threats, harassment, fraud or a security "
            "risk. Look at it first.", details={"category": case.category.value}, now=now,
        )  # fmt: skip
    return d


async def tell_opened(
    db: AsyncSession, project: Project, d: Dispute, *, now: datetime,
    already_told: Collection[uuid.UUID] = (),
) -> None:  # fmt: skip
    """The other side learns what stage the case is in and when it ends; when money is held,
    everyone it belongs to learns that it waits. Nobody else is told."""
    until = display_time(d.stage_deadline) if d.stage_deadline else ""
    step = (
        f"Try to settle it directly until {until}: answer, or make an offer."
        if d.status is S.NEGOTIATION
        else f"Add your statement and files. We aim to finish this stage by {until}."
    )
    asked = [u for u in stages.parties(d) if u != d.opened_by]
    await stages.tell(
        db, d, NotificationType.DISPUTE_OPENED, title=f"A dispute was opened on “{project.title}”",
        body=f"It names you. {step} Opening a case decides nothing about who is right.",
        now=now, to=asked,
    )  # fmt: skip
    frozen = d.milestone_id is not None and await db.scalar(
        select(Escrow.id).where(
            Escrow.milestone_id == d.milestone_id, Escrow.status == EscrowStatus.FROZEN
        )
    )
    if not frozen or d.category not in rules.CAN_HOLD:
        return
    team = await db.scalar(select(Team).where(Team.project_id == project.id))
    members = await money_notify.team_developers(db, team) if team is not None else []
    told = {d.opened_by, *asked, *already_told}
    others = [u for u in (project.client_id, *members) if u not in told]
    await stages.tell(
        db, d, NotificationType.DISPUTE_OPENED, title=f"A dispute was opened on “{project.title}”",
        body="The money for the milestone it is about waits until the dispute ends. All other "
             "work and payments go on.", now=now, to=others,
    )  # fmt: skip


# --------------------------------------------------------------------------- the request


async def _check_task(db: AsyncSession, project_id: uuid.UUID, task_id: uuid.UUID | None) -> None:
    if task_id is None:
        return
    found = await db.scalar(
        select(Task.id).where(Task.id == task_id, Task.project_id == project_id)
    )
    if found is None:
        raise NotFoundError


def _events(body: CaseIn, now: datetime) -> list[dict[str, str]]:
    today = to_display(now).date()
    if any(e.date > today for e in body.events):
        raise _bad("events", "An event can't be in the future.")
    ordered = sorted(body.events, key=lambda e: e.date)
    return [{"date": e.date.isoformat(), "text": e.text} for e in ordered]


async def open_case(ctx: Ctx, body: CaseIn) -> uuid.UUID:
    """`POST /disputes`: the case's id. 5 a day per person (`ratelimit.dispute`)."""
    authorize(ctx.principal, "dispute.open")
    if body.category is C.UNFAIR_REVIEW:
        return await _open_review_case(ctx, body)
    from app.services import platform_settings  # noqa: PLC0415
    from app.services.submissions import lock_project_money  # noqa: PLC0415

    async with _system() as db:
        locked = await lock_project_money(db, body.project_id)
        project = locked.project
        people = await roles(db, project, locked.team)
        if people.get(ctx.uid, R.PAST_MEMBER) is R.PAST_MEMBER:
            raise NotFoundError
        _version, settings = await platform_settings.get_active(db)
        _check_project(body.category, project, ctx.now, settings)
        respondent = _respondent(body.category, people, ctx.uid, body.respondent_id)
        milestone = None
        if body.milestone_id is not None:
            milestone = locked.milestones.get(body.milestone_id)
            if milestone is None:
                raise NotFoundError
        if body.category is C.ABANDONMENT:
            await check_abandoned(db, project, locked.team, respondent, now=ctx.now,
                                  days=settings.dispute.abandonment_days)  # fmt: skip
        await _check_task(db, project.id, body.task_id)
        await disputes._check_files(db, project.id, body.file_ids)
        case = NewCase(
            category=body.category, claim=body.description, wish=body.requested_outcome,
            wish_text=body.requested_text, opened_by=ctx.uid, respondent_id=respondent,
            actor_role=ctx.principal.role, events=_events(body, ctx.now),
            milestone_id=body.milestone_id, task_id=body.task_id, file_ids=body.file_ids,
            serious=body.serious,
            subject_user_id=respondent if body.category is C.MEMBER_LEFT else None,
        )  # fmt: skip
        d = await _open_locked(db, ctx, locked, milestone, case, settings=settings)
        await tell_opened(db, project, d, now=ctx.now)
        await db.commit()
    after_opening(d.id, project.id)
    await monitoring.mark_dirty(project.id, ctx.now)
    return d.id


async def _open_locked(
    db: AsyncSession, ctx: Ctx, locked: Any, milestone: Milestone | None, case: NewCase,
    *, settings: PlatformSettingsValues,
) -> Dispute:  # fmt: skip
    """The category's own checks and its hold, then the case."""
    category = case.category
    if milestone is not None and category in rules.CAN_HOLD:
        existing = await disputes.open_case_on(db, milestone_id=milestone.id)
        if existing is not None:
            raise disputes._already_open(existing)
        escrow = locked.escrows.get(milestone.id)
        if category is C.PAYMENT:
            await _check_payment(db, locked.project, milestone, ctx.now)
        elif category is C.PAYMENT_SPLIT:
            await _split_in_dispute(db, ctx, locked, milestone)
        funded = escrow is not None and escrow.status in disputes.HOLDABLE
        must_hold = category in (C.MILESTONE_QUALITY, C.PAYMENT_SPLIT)
        if escrow is not None and (funded or must_hold):
            await hold(db, milestone, escrow, category, actor=ctx.uid, now=ctx.now)
    d = await start(db, locked.project, case, now=ctx.now, settings=settings)
    if category is C.MEMBER_LEFT:
        await disputes.pause(db, locked.project, d, ctx.now)
    return d


async def opened(ctx: Ctx, dispute_id: uuid.UUID) -> DisputeOut:
    async with _system() as db:
        return disputes._out(await stages.load(db, dispute_id), ctx.uid)


def after_opening(dispute_id: uuid.UUID, project_id: uuid.UUID) -> None:
    """After the commit: the admins' notice and the client's payment records."""
    money_notify.queue_admin_notice(dispute_id)
    client_trust.touch(project_id)


async def _open_review_case(ctx: Ctx, body: CaseIn) -> uuid.UUID:
    """The reviewee against the reviewer, once the reviews appear: the case files the review's
    contest or takes over the open one (D269)."""
    from app.services import platform_settings, reviews  # noqa: PLC0415

    if body.review_id is None:  # the schema requires it; kept for the type checker
        raise NotFoundError
    async with _system() as db:
        project = await db.scalar(
            select(Project).where(Project.id == body.project_id).with_for_update()
        )
        if project is None:
            raise NotFoundError
        await _check_task(db, project.id, body.task_id)
        await disputes._check_files(db, project.id, body.file_ids)
        found = await disputes.contest_for_case(
            db, project, body.review_id, opener=ctx.uid, role=ctx.principal.role,
            reason=body.description, now=ctx.now,
        )  # fmt: skip
        _version, settings = await platform_settings.get_active(db)
        case = NewCase(
            category=C.UNFAIR_REVIEW, claim=body.description, wish=body.requested_outcome,
            wish_text=body.requested_text, opened_by=ctx.uid, respondent_id=found.reviewer_id,
            actor_role=ctx.principal.role, events=_events(body, ctx.now),
            review_id=body.review_id, contest_id=found.contest_id, contest_filed=found.filed,
            task_id=body.task_id, file_ids=body.file_ids, serious=body.serious,
        )  # fmt: skip
        d = await start(db, project, case, now=ctx.now, settings=settings)
        await tell_opened(db, project, d, now=ctx.now)
        await db.commit()
    if found.filed:
        from app.services import contests  # noqa: PLC0415

        contests.queue_admin_notice(found.contest_id)
        reviews.after_completion(project.id)  # the contested review weighs 0 now (D226)
    money_notify.queue_admin_notice(d.id)
    return d.id
