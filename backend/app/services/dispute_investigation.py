"""Investigating a dispute (spec §25.6.3 stage 3, §25.6.4, §25.6.6; D382, D414).

An admin claims the case and declares no conflict of interest, or a senior admin assigns it. The
rules of `algorithms/case_eligibility` keep anyone with a stake in the case away from it, whatever
they declare. The investigator asks the parties questions, keeps private notes, can refer the case
to a senior admin, and opens a separate case about an item that isn't genuine. Every action is
recorded; assignments are append-only. Being complained about says nothing about a person."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, NoReturn

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.case_eligibility import AdminFacts, CaseFacts, CaseRole, Conflict, refusal
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.clock import display_time, to_display
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.fair_work_types import (
    AppealResult,
    AppealStatus,
    AssignmentAction,
    DecisionKind,
    InfoRequestStatus,
    OfferStatus,
    ReportAction,
)
from app.core.money_types import (
    AlertSeverity,
    DisputeOrigin,
)
from app.core.money_types import DisputeCategory as C
from app.core.money_types import DisputeStatus as S
from app.core.notification_types import NotificationType as N
from app.core.workdays import add_working_days
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import (
    Appeal,
    DisputeAssignment,
    DisputeDecision,
    DisputeInfoRequest,
    DisputeNote,
    Report,
    SettlementOffer,
)
from app.models.formation import Team, TeamMember
from app.models.identity import User, UserRole, UserStatus
from app.models.money import Dispute, DisputeEvidence, DisputeStatement
from app.models.projects import Project
from app.schemas.dispute_process import EvidenceRef, InfoRequestIn, MisconductIn
from app.services import case_records, money_notify
from app.services import dispute_stages as stages
from app.services.context import Ctx

CONFLICT_TEXT = {
    Conflict.PARTY: "You are part of this dispute, so another admin handles it.",
    Conflict.PARTICIPANT: "You took part in this project, so another admin handles the case.",
    Conflict.OPENED_IT: "You opened this case, so another admin handles it.",
    Conflict.REPORTED_IT: "You reported this, so another admin handles it.",
    Conflict.DECIDED_IT: "You decided this case, so another admin reviews it.",
    Conflict.INVESTIGATED_IT: "You worked on this case before, so another admin handles it now.",
    Conflict.NOT_SENIOR: "This needs a senior admin.",
}
CLOSABLE = (S.SETTLED, S.RESOLVED, S.WITHDRAWN)
WORKED = (AssignmentAction.CLAIMED.value, AssignmentAction.ASSIGNED.value)


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


async def _settings(db: AsyncSession) -> Any:
    from app.services import platform_settings  # noqa: PLC0415

    _version, values = await platform_settings.get_active(db)
    return values


# --------------------------------------------------------------------------- who may


async def was_returned(db: AsyncSession, dispute_id: uuid.UUID) -> bool:
    """An appeal already sent the case back: the next decision is final."""
    return bool(
        await db.scalar(
            select(func.count()).select_from(DisputeDecision).where(
                DisputeDecision.dispute_id == dispute_id,
                DisputeDecision.appeal_result == AppealResult.RETURNED.value)
        )
    )  # fmt: skip


async def facts(db: AsyncSession, d: Dispute, role: CaseRole) -> CaseFacts:
    """Everyone with a stake in the case. For an appeal, or after one sent the case back, that
    includes who investigated and decided it; the senior who sent it back may take it (D414)."""
    people = set(
        await db.scalars(
            select(TeamMember.developer_id)
            .join(Team, Team.id == TeamMember.team_id)
            .where(Team.project_id == d.project_id)
        )
    )
    client = await db.scalar(select(Project.client_id).where(Project.id == d.project_id))
    rows = (
        await db.execute(
            select(DisputeAssignment.admin_id, DisputeAssignment.action).where(
                DisputeAssignment.dispute_id == d.id
            )
        )
    ).all()
    stepped_back = {a for a, action in rows if action == AssignmentAction.RECUSED.value}
    deciders: set[uuid.UUID] = set()
    investigators = stepped_back
    if role is CaseRole.APPEAL or await was_returned(db, d.id):
        deciders = set(
            await db.scalars(
                select(DisputeDecision.decided_by).where(
                    DisputeDecision.dispute_id == d.id,
                    DisputeDecision.kind == DecisionKind.DECISION.value,
                )
            )
        )
        since = await _returned_at(db, d.id) if role is not CaseRole.APPEAL else None
        q = select(DisputeAssignment.admin_id).where(
            DisputeAssignment.dispute_id == d.id, DisputeAssignment.action.in_(WORKED)
        )
        if since is not None:
            q = q.where(DisputeAssignment.at <= since)
        investigators = stepped_back | set(await db.scalars(q))
    # Whoever reported what became this case (§25.8): never its investigator, decider or senior.
    made_from = select(Report.reporter_id).where(
        Report.action == ReportAction.MISCONDUCT_CASE.value, Report.action_ref == d.id
    )
    reporters = set(await db.scalars(made_from))
    return CaseFacts(
        parties=frozenset(stages.parties(d)),
        participants=frozenset(people | ({client} if client is not None else set())),
        openers=frozenset({d.opened_by}),
        deciders=frozenset(deciders), investigators=frozenset(investigators),
        reporters=frozenset(reporters),
        senior_only=d.senior_review,
    )  # fmt: skip


async def _returned_at(db: AsyncSession, dispute_id: uuid.UUID) -> Any:
    return await db.scalar(
        select(func.max(DisputeDecision.created_at)).where(
            DisputeDecision.dispute_id == dispute_id,
            DisputeDecision.appeal_result == AppealResult.RETURNED.value,
        )
    )


async def why_not(
    db: AsyncSession, d: Dispute, admin_id: uuid.UUID, role: CaseRole
) -> Conflict | None:
    senior = bool(await db.scalar(select(User.admin_senior).where(User.id == admin_id)))
    return refusal(AdminFacts(admin_id, senior), await facts(db, d, role), role)


async def require(db: AsyncSession, d: Dispute, admin_id: uuid.UUID, role: CaseRole) -> None:
    conflict = await why_not(db, d, admin_id, role)
    if conflict is not None:
        raise DomainError(CONFLICT_TEXT[conflict], code=ErrorCode.CONFLICT_OF_INTEREST,
                          fields={"conflict": conflict.value})  # fmt: skip


async def eligible(db: AsyncSession, d: Dispute, role: CaseRole) -> list[uuid.UUID]:
    """The active admins without a stake in the case."""
    case = await facts(db, d, role)
    admins = await db.execute(
        select(User.id, User.admin_senior)
        .where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
        .order_by(User.id)
    )
    return [a for a, senior in admins if refusal(AdminFacts(a, senior), case, role) is None]


def require_assigned(d: Dispute, admin_id: uuid.UUID) -> None:
    if d.assigned_to != admin_id:
        raise InvalidStateTransition(d.status.value, ["claim"], "Claim this case first.")


def _version_2(d: Dispute) -> None:
    if d.process_version == 1:
        raise InvalidStateTransition(d.status.value, [], "This case uses the earlier process.")


async def _is_senior(db: AsyncSession, admin_id: uuid.UUID) -> bool:
    return bool(await db.scalar(select(User.admin_senior).where(User.id == admin_id)))


# --------------------------------------------------------------------------- taking the case


async def _assignment(
    db: AsyncSession, d: Dispute, admin_id: uuid.UUID, action: AssignmentAction, ctx: Ctx, *,
    reason: str | None = None, declared: bool = False,
) -> None:  # fmt: skip
    db.add(DisputeAssignment(dispute_id=d.id, admin_id=admin_id, action=action.value,
                             reason=reason, no_conflict_declared=declared, at=ctx.now))  # fmt: skip
    await db.flush()
    await write_audit(
        db, action=f"dispute.{action.value.lower()}", entity_type="dispute", entity_id=d.id,
        actor_id=ctx.uid, actor_role="ADMIN",
        after={"admin_id": str(admin_id), "reason": reason, "no_conflict": declared},
    )  # fmt: skip


async def claim(ctx: Ctx, dispute_id: uuid.UUID) -> None:
    """`POST /admin/disputes/{id}/claim`. Investigators may take a case from the formal stage on, so
    someone is ready when the evidence is in."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        d = await stages.load(db, dispute_id, lock=True)
        _version_2(d)
        if d.status not in (S.EVIDENCE, S.UNDER_REVIEW):
            raise stages.refuse(d, "A case is claimed from its formal stage until it is decided.")
        if d.assigned_to is not None:
            raise InvalidStateTransition(d.status.value, [], "An admin already has this case.")
        await require(db, d, ctx.uid, CaseRole.INVESTIGATE)
        d.assigned_to, d.assigned_at = ctx.uid, ctx.now
        await _assignment(db, d, ctx.uid, AssignmentAction.CLAIMED, ctx, declared=True)
        await db.commit()


async def assign(ctx: Ctx, dispute_id: uuid.UUID, admin_id: uuid.UUID) -> None:
    """A senior admin gives the case to an eligible admin."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        d = await stages.load(db, dispute_id, lock=True)
        _version_2(d)
        if not await _is_senior(db, ctx.uid):
            raise ForbiddenError(CONFLICT_TEXT[Conflict.NOT_SENIOR])
        if ctx.uid in stages.parties(d):
            raise DomainError(CONFLICT_TEXT[Conflict.PARTY], code=ErrorCode.CONFLICT_OF_INTEREST)
        if d.status not in (S.EVIDENCE, S.UNDER_REVIEW):
            raise stages.refuse(d, "A case is assigned from its formal stage until it is decided.")
        able = await eligible(db, d, CaseRole.INVESTIGATE)
        if not able:
            await _nobody(db, d.id, ctx.now)
        known = await db.scalar(
            select(User.id).where(User.id == admin_id, User.role == UserRole.ADMIN)
        )
        if known is None:
            raise NotFoundError
        if admin_id not in able:
            await require(db, d, admin_id, CaseRole.INVESTIGATE)
            raise DomainError("Choose an active admin.", code=ErrorCode.VALIDATION_ERROR,
                              fields={"admin_id": "Not an active admin"})  # fmt: skip
        if d.assigned_to is not None and d.assigned_to != admin_id:
            await _assignment(db, d, d.assigned_to, AssignmentAction.RELEASED, ctx)
        d.assigned_to, d.assigned_at = admin_id, ctx.now
        await _assignment(db, d, admin_id, AssignmentAction.ASSIGNED, ctx)
        await db.commit()


async def recuse(ctx: Ctx, dispute_id: uuid.UUID, reason: str) -> None:
    """The investigator steps back; they can't take this case again."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        d = await stages.load(db, dispute_id, lock=True)
        _version_2(d)
        require_assigned(d, ctx.uid)
        if d.status not in (S.EVIDENCE, S.UNDER_REVIEW):
            raise stages.refuse(d, "The case is already decided.")
        d.assigned_to = d.assigned_at = None
        await _assignment(db, d, ctx.uid, AssignmentAction.RECUSED, ctx, reason=reason)
        await db.commit()


async def senior_review(ctx: Ctx, dispute_id: uuid.UUID, reason: str) -> None:
    """The investigator asks that only a senior admin decides."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        d = await stages.load(db, dispute_id, lock=True)
        _version_2(d)
        require_assigned(d, ctx.uid)
        if d.status not in (S.EVIDENCE, S.UNDER_REVIEW) or d.senior_review:
            raise stages.refuse(d, "This case can't be referred now.")
        d.senior_review = True
        if not await eligible(db, d, CaseRole.DECIDE):
            await _nobody(db, d.id, ctx.now)
        await write_audit(
            db, action="dispute.senior_review", entity_type="dispute", entity_id=d.id,
            actor_id=ctx.uid, actor_role="ADMIN", after={"reason": reason},
        )  # fmt: skip
        if not await _is_senior(db, ctx.uid):
            d.assigned_to = d.assigned_at = None
            await _assignment(db, d, ctx.uid, AssignmentAction.RELEASED, ctx, reason=reason)
        await db.commit()


# --------------------------------------------------------------------------- the work


async def ask(ctx: Ctx, dispute_id: uuid.UUID, body: InfoRequestIn) -> uuid.UUID:
    """A question to one party. The case goes on if it isn't answered."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        d = await stages.load(db, dispute_id, lock=True)
        _version_2(d)
        require_assigned(d, ctx.uid)
        if d.status is not S.UNDER_REVIEW:
            raise stages.refuse(d, "Questions are asked during the investigation.")
        if body.addressed_to not in stages.parties(d):
            message = "Ask one of the parties."
            raise DomainError(message, code=ErrorCode.VALIDATION_ERROR,
                              fields={"addressed_to": message})  # fmt: skip
        settings = await _settings(db)
        due = add_working_days(ctx.now, settings.dispute.info_request_working_days,
                               frozenset(settings.calendar.holidays))  # fmt: skip
        row = DisputeInfoRequest(
            dispute_id=d.id, asked_by=ctx.uid, addressed_to=body.addressed_to,
            question=body.question.strip(), due_at=due, created_at=ctx.now,
        )  # fmt: skip
        db.add(row)
        await db.flush()
        await write_audit(
            db, action="dispute.info_requested", entity_type="dispute", entity_id=d.id,
            actor_id=ctx.uid, actor_role="ADMIN",
            after={"request_id": str(row.id), "addressed_to": str(body.addressed_to)},
        )  # fmt: skip
        await stages.tell(
            db, d, N.INFO_REQUESTED, title="A question about your dispute",
            body=f"The admin who looks into the case asked you something. Please answer by "
                 f"{display_time(due)}.", now=ctx.now, to=[body.addressed_to],
        )  # fmt: skip
        await db.commit()
        return row.id


async def note(ctx: Ctx, dispute_id: uuid.UUID, body: str) -> uuid.UUID:
    """A private note; admins only. It is never evidence and never shown to a party."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        d = await stages.load(db, dispute_id, lock=True)
        _version_2(d)
        require_assigned(d, ctx.uid)
        if d.status is S.CLOSED:
            raise stages.refuse(d, "This case is closed.")
        text = body.strip()
        row = DisputeNote(dispute_id=d.id, author_id=ctx.uid, body=text, created_at=ctx.now)
        row.sha256 = case_records.seal(row)
        db.add(row)
        await db.flush()
        await write_audit(
            db, action="dispute.note", entity_type="dispute", entity_id=d.id, actor_id=ctx.uid,
            actor_role="ADMIN", after={"note_id": str(row.id), "sha256": row.sha256},
        )  # fmt: skip
        await db.commit()
        return row.id


async def check_item(db: AsyncSession, d: Dispute, item: EvidenceRef) -> uuid.UUID | None:
    """An item of this case, or 422; returns who submitted it, if a person did."""
    author: uuid.UUID | None = None
    found = False
    if item.kind == "SNAPSHOT":
        found = await db.scalar(
            select(DisputeEvidence.id).where(DisputeEvidence.dispute_id == d.id,
                                             DisputeEvidence.kind == item.ref)
        ) is not None  # fmt: skip
    else:
        try:
            ref = uuid.UUID(item.ref)
        except ValueError:
            ref = uuid.UUID(int=0)
        statements = list(
            await db.scalars(select(DisputeStatement).where(DisputeStatement.dispute_id == d.id))
        )
        for s in statements:
            if s.id == ref if item.kind == "STATEMENT" else ref in s.file_ids:
                found, author = True, s.author_id
        if item.kind == "FILE" and ref in d.file_ids:
            found, author = True, d.opened_by
    if not found:
        message = "Choose items of this case."
        raise DomainError(message, code=ErrorCode.VALIDATION_ERROR,
                          fields={"evidence_considered": message})  # fmt: skip
    return author


async def escalate_misconduct(ctx: Ctx, dispute_id: uuid.UUID, body: MisconductIn) -> uuid.UUID:
    """An item that appears not to be genuine: a linked case against the person who submitted it,
    who is heard like anyone else. This case doesn't wait for it, and this admin doesn't judge
    it (§25.6.6)."""
    authorize(ctx.principal, "admin.dispute.resolve")
    from app.services import dispute_opening  # noqa: PLC0415 - opening imports the stages

    async with _system() as db:
        d = await stages.load(db, dispute_id, lock=True)
        _version_2(d)
        require_assigned(d, ctx.uid)
        if d.status is not S.UNDER_REVIEW:
            raise stages.refuse(d, "Open this during the investigation.")
        author = await check_item(db, d, body.item)
        if author is None or author != body.respondent_id:
            message = "Name the person who submitted this item."
            raise DomainError(message, code=ErrorCode.VALIDATION_ERROR,
                              fields={"respondent_id": message})  # fmt: skip
        project = await db.get(Project, d.project_id)
        if project is None:
            raise NotFoundError
        case = dispute_opening.NewCase(
            category=C.MISCONDUCT, claim=body.description.strip(), wish="MEASURE",
            opened_by=ctx.uid, respondent_id=author, actor_role="ADMIN",
            events=[{"date": to_display(ctx.now).date().isoformat(),
                     "text": "An admin found that an item of another case may not be genuine."}],
            linked_dispute_id=d.id, origin=DisputeOrigin.ADMIN,
        )  # fmt: skip
        new = await dispute_opening.start(
            db, project, case, now=ctx.now, settings=await _settings(db)
        )
        await dispute_opening.tell_opened(db, project, new, now=ctx.now)
        await write_audit(
            db, action="dispute.misconduct_escalated", entity_type="dispute", entity_id=d.id,
            actor_id=ctx.uid, actor_role="ADMIN",
            after={"new_dispute_id": str(new.id), "item": body.item.model_dump()},
        )  # fmt: skip
        new_id = new.id
        await db.commit()
    money_notify.queue_admin_notice(new_id)
    return new_id


# --------------------------------------------------------------------------- closing


async def pending(db: AsyncSession, d: Dispute) -> list[str]:
    """What still has to end before the case can be closed (§25.6.4)."""
    waiting = []
    for label, model, status in (
        ("a question", DisputeInfoRequest, [InfoRequestStatus.OPEN.value]),
        ("an offer", SettlementOffer, [OfferStatus.OPEN.value]),
        ("an appeal", Appeal, [AppealStatus.FILED.value, AppealStatus.UNDER_REVIEW.value]),
    ):
        if await db.scalar(
            select(func.count()).select_from(model).where(
                model.dispute_id == d.id, model.status.in_(status))
        ):  # fmt: skip
            waiting.append(label)
    if d.held_outcome is not None:
        waiting.append("a decision that hasn't been carried out")
    return waiting


async def close(ctx: Ctx, dispute_id: uuid.UUID, text: str) -> None:
    """The investigator, or any senior admin, closes an ended case; it is read-only from then."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        d = await stages.load(db, dispute_id, lock=True)
        _version_2(d)
        if ctx.uid in stages.parties(d):
            raise DomainError(CONFLICT_TEXT[Conflict.PARTY], code=ErrorCode.CONFLICT_OF_INTEREST)
        if d.assigned_to != ctx.uid and not await _is_senior(db, ctx.uid):
            raise ForbiddenError("The investigator or a senior admin closes a case.")
        if d.status not in CLOSABLE:
            raise stages.refuse(d, "Only a case that has ended can be closed.")
        waiting = await pending(db, d)
        if waiting:
            raise stages.refuse(d, "Still waiting for " + ", ".join(waiting) + ".")
        settings = await _settings(db)  # first: the closing and the state are one write
        d.closed_at, d.closed_by, d.closing_note = ctx.now, ctx.uid, text.strip()
        await stages.enter(db, d, S.CLOSED, now=ctx.now, settings=settings,
                           cause="CLOSED", actor=(ctx.uid, "ADMIN"))  # fmt: skip
        title = await stages.project_title(db, d)
        await stages.tell(
            db, d, N.DISPUTE_CLOSED, title=f"The dispute on “{title}” is closed",
            body="Nothing is left to do. You can still read the case.", now=ctx.now, email=False,
        )  # fmt: skip
        await db.commit()


async def _nobody(db: AsyncSession, dispute_id: uuid.UUID, now: datetime) -> NoReturn:
    """No admin can take it: nothing changes, and admins are alerted (§25.10)."""
    await db.rollback()
    d = await stages.load(db, dispute_id)
    await alert_no_reviewer(db, d, now)
    await db.commit()
    raise DomainError(code=ErrorCode.NO_ELIGIBLE_REVIEWER)


async def alert_no_reviewer(db: AsyncSession, d: Dispute, now: datetime) -> None:
    """A case or an appeal nobody can review waits, and admins hear about it once (D385)."""
    from app.services import admin_alerts  # noqa: PLC0415

    await admin_alerts.raise_alert(
        db, type_="dispute.no_reviewer", severity=AlertSeverity.CRITICAL, entity_type="dispute",
        entity_id=d.id, message="No admin without a link to this case can take its next step. "
        "Add an admin, or make another admin senior.", details={}, now=now,
    )  # fmt: skip
