"""Plan changes (§25.5.4, D372, D396): proposed by the client or the lead while the project runs,
answered by the other side within three working days.

Approval is one transaction: the milestone (or the new change-order milestone, its dependency and
its escrow), the project's deadline and budget, a new plan baseline and a new agreement version
that both sides accepted. A milestone that is submitted, finished or held by a dispute can't be
extended; nothing about its money or its review changes while someone is deciding it.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms import weeks
from app.core import idempotency
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.clock import display_time
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.fair_work_types import AgreementRole, PlanChangeKind
from app.core.money_types import HOLDING_DISPUTES, OPEN_DISPUTES
from app.core.settings_cache import active_settings
from app.core.workdays import add_working_days
from app.db.context import DbContext
from app.db.session import open_session
from app.models.bidding import AvailabilityReservation, ReservationStatus
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.identity import User
from app.models.money import Dispute
from app.models.projects import (
    Milestone,
    MilestoneDependency,
    MilestoneStatus,
    PlanBaseline,
    PlanChangeRequest,
    PlanChangeStatus,
    Project,
    ProjectStatus,
)
from app.schemas.agreements import MAX_ITEMS, AgreementItem
from app.schemas.plan_changes import PlanChangeAnswerIn, PlanChangeIn, PlanChangeOut, PlanChanges
from app.services import (
    activity,
    agreements,
    client_trust,
    escrow,
    money_notify,
    monitoring,
    submissions,
)
from app.services import workspace as wsp
from app.services.context import Ctx
from app.services.notifications import EmailSpec, notify
from app.services.projects import cpm_to_json

RESPONSE_WORKING_DAYS = 3
_DAY = timedelta(days=1)
MAX_PER_DAY = 5
MAX_DEADLINE = 365  # projects.deadline_days
EXTENDABLE = frozenset(
    {
        MilestoneStatus.PLANNED,
        MilestoneStatus.FUNDED,
        MilestoneStatus.ACTIVE,
        MilestoneStatus.CHANGES_REQUESTED,
    }
)
PENDING = PlanChangeRequest.status == PlanChangeStatus.PENDING


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def link(project_id: uuid.UUID) -> str:
    return f"/w/{project_id}/plan-changes"


def _bad(field: str, message: str) -> DomainError:
    return DomainError(message, code=ErrorCode.VALIDATION_ERROR, fields={field: message})


# --------------------------------------------------------------------------- who is who


async def _lead(db: AsyncSession, team: Team) -> uuid.UUID | None:
    return await db.scalar(
        select(TeamMember.developer_id).where(
            TeamMember.team_id == team.id,
            TeamMember.is_lead.is_(True),
            TeamMember.status == MemberStatus.ACTIVE,
        )
    )


async def _side(db: AsyncSession, project: Project, team: Team, uid: uuid.UUID) -> bool:
    """True for the client, False for the lead; another member may read but not propose or
    answer (403), and anyone else isn't told that the project exists (404)."""
    if project.client_id == uid:
        return True
    if await _lead(db, team) == uid:
        return False
    member = await db.scalar(
        select(TeamMember.id).where(
            TeamMember.team_id == team.id,
            TeamMember.developer_id == uid,
            TeamMember.status == MemberStatus.ACTIVE,
        )
    )
    if member is None:
        raise NotFoundError
    raise ForbiddenError("Only the client and the team lead change the plan.")


async def _held(db: AsyncSession, milestone_id: uuid.UUID) -> bool:
    return bool(
        await db.scalar(
            select(func.count())
            .select_from(Dispute)
            .where(
                Dispute.milestone_id == milestone_id,
                Dispute.category.in_(HOLDING_DISPUTES),
                Dispute.status.in_(OPEN_DISPUTES),
            )
        )
    )


async def _check_target(
    db: AsyncSession, kind: PlanChangeKind, milestone: Milestone | None
) -> Milestone:
    if milestone is None:
        raise _bad("milestone_id", "Choose one of this project's milestones.")
    if kind is PlanChangeKind.EXTEND_MILESTONE and milestone.status not in EXTENDABLE:
        raise InvalidStateTransition(
            milestone.status.value,
            [],
            "This milestone is in review or finished; propose a change order instead.",
        )
    if await _held(db, milestone.id):
        raise InvalidStateTransition(
            "DISPUTED", [], "A dispute about this milestone is open. Settle it first."
        )
    return milestone


# --------------------------------------------------------------------------- reading


async def _names(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
    return dict(rows.tuples().all())


async def _out(
    db: AsyncSession,
    ctx: Ctx,
    project: Project,
    lead: uuid.UUID | None,
    r: PlanChangeRequest,
    *,
    names: dict[uuid.UUID, str] | None = None,
    milestones: dict[uuid.UUID, Milestone] | None = None,
) -> PlanChangeOut:
    if names is None:
        names = await _names(db, {u for u in (r.proposed_by, r.responded_by) if u is not None})
    if milestones is not None:
        milestone = milestones.get(r.milestone_id) if r.milestone_id else None
    else:
        milestone = await db.get(Milestone, r.milestone_id)
    if r.kind is None or r.milestone_id is None or r.respond_by is None:
        raise RuntimeError("an unfinished plan change")  # a CHECK keeps this from existing
    by_client = r.proposed_by == project.client_id
    mine = ctx.uid in (project.client_id, lead)
    live = (
        r.status == PlanChangeStatus.PENDING
        and r.respond_by > ctx.now
        and project.status == ProjectStatus.IN_PROGRESS
    )
    # A new lead stands in for the one who proposed or has to answer.
    client = ctx.uid == project.client_id
    return PlanChangeOut(
        id=r.id,
        kind=PlanChangeKind(r.kind),
        status=r.status.value,
        milestone_id=r.milestone_id,
        milestone_name=milestone.name if milestone else "Milestone",
        description=r.description or "",
        added_deliverables=[AgreementItem(**i) for i in r.added_deliverables],
        added_criteria=[AgreementItem(**i) for i in r.added_criteria],
        extra_days=r.extra_days,
        extra_paisa=r.extra_paisa,
        name=r.changes.get("name"),
        duration_days=r.changes.get("duration_days"),
        revisions_included=r.changes.get("revisions_included"),
        proposed_by=names.get(r.proposed_by, "Former member") if r.proposed_by else "Former member",
        by_client=by_client,
        created_at=r.created_at,
        respond_by=r.respond_by,
        responded_by=names.get(r.responded_by) if r.responded_by else None,
        responded_at=r.responded_at,
        response_note=r.response_note,
        agreement_version=r.agreement_version,
        can_answer=live and mine and client != by_client,
        can_withdraw=live and mine and client == by_client,
    )


async def _why_not(db: AsyncSession, project: Project) -> str | None:
    if project.status != ProjectStatus.IN_PROGRESS:
        return "The plan changes only while the project is in progress."
    pending = await db.scalar(
        select(func.count())
        .select_from(PlanChangeRequest)
        .where(PlanChangeRequest.project_id == project.id, PENDING)
    )
    return "Answer or withdraw the pending request first." if pending else None


async def listing(ctx: Ctx, project_id: uuid.UUID) -> PlanChanges:
    """Every request, newest first (participants and admins)."""
    ws = await wsp.load(ctx, project_id, admin_read=True)
    async with _system() as db:
        rows = list(
            await db.scalars(
                select(PlanChangeRequest)
                .where(
                    PlanChangeRequest.project_id == ws.project.id,
                    PlanChangeRequest.kind.is_not(None),
                )
                .order_by(PlanChangeRequest.created_at.desc(), PlanChangeRequest.id)
                .limit(200)
            )
        )
        lead = await _lead(db, ws.team)
        why_not = await _why_not(db, ws.project)
        allowed = ctx.uid in (ws.project.client_id, lead)
        # Everyone's names and every milestone once for the list (two statements per request
        # was an N+1, D492). Passed in, not left to `get`: the session forgets unreferenced rows.
        names = await _names(db, {u for r in rows for u in (r.proposed_by, r.responded_by)
                                  if u is not None})  # fmt: skip
        ids = {r.milestone_id for r in rows if r.milestone_id is not None}
        milestones = (
            {m.id: m for m in await db.scalars(select(Milestone).where(Milestone.id.in_(ids)))}
            if ids else {}
        )  # fmt: skip
        return PlanChanges(
            items=[
                await _out(db, ctx, ws.project, lead, r, names=names, milestones=milestones)
                for r in rows
            ],
            can_propose=allowed and why_not is None,
            why_not=why_not if allowed else None,
        )


# --------------------------------------------------------------------------- proposing


def _items(kind: str, old: list[dict[str, str]], texts: list[str], used: set[str]) -> list[Any]:
    """The added items with the ids they'll have; refused when the milestone would have too many
    or the same one twice."""
    keep: list[tuple[str | None, str]] = [(i["id"], i["text"]) for i in old]
    if len(old) + len(texts) > MAX_ITEMS:
        raise ValueError(f"A milestone has at most {MAX_ITEMS} of these.")
    every = agreements.next_items(kind, old, [*keep, *((None, t) for t in texts)], used)
    return every[len(old) :]


async def propose(ctx: Ctx, project_id: uuid.UUID, body: PlanChangeIn) -> PlanChangeOut:
    authorize(ctx.principal, "plan_change.propose")
    async with _system() as db:
        locked = await submissions.lock_project_money(db, project_id)
        project, team = locked.project, locked.team
        by_client = await _side(db, project, team, ctx.uid)
        why_not = await _why_not(db, project)
        if why_not is not None:
            raise DomainError(why_not, code=ErrorCode.INVALID_STATE)
        since = await db.scalar(
            select(func.count())
            .select_from(PlanChangeRequest)
            .where(
                PlanChangeRequest.project_id == project.id,
                PlanChangeRequest.created_at > ctx.now - _DAY,
            )
        )
        if int(since or 0) >= MAX_PER_DAY:
            raise DomainError(
                f"This project had {MAX_PER_DAY} plan changes in the last 24 hours, the most "
                "allowed. Try again tomorrow.",
                code=ErrorCode.LIMIT_REACHED,
                extra={"limit": MAX_PER_DAY},
            )
        milestone = await _check_target(db, body.kind, locked.milestones.get(body.milestone_id))
        order = body.kind is PlanChangeKind.CHANGE_ORDER
        used = set() if order else (await agreements.used_ids(db, project.id)).get(
            str(milestone.id), set()
        )  # fmt: skip
        added: dict[str, list[Any]] = {}
        for field, kind, old, texts in (
            ("added_deliverables", "d", milestone.deliverables, body.added_deliverables),
            ("added_criteria", "c", milestone.acceptance_criteria, body.added_criteria),
        ):
            try:
                added[field] = _items(
                    kind, [] if order else old, list(texts), {i for i in used if i[0] == kind}
                )
            except ValueError as exc:
                raise _bad(field, str(exc)) from exc
        _check_size(project, body)
        settings = await active_settings(db)
        request = PlanChangeRequest(
            project_id=project.id,
            proposed_by=ctx.uid,
            changes={
                "name": body.name,
                "duration_days": body.duration_days,
                "revisions_included": settings.agreement.revisions_default
                if order and body.revisions_included is None
                else body.revisions_included,
            }
            if order
            else {},
            kind=body.kind.value,
            milestone_id=milestone.id,
            description=body.description,
            added_deliverables=added["added_deliverables"],
            added_criteria=added["added_criteria"],
            extra_days=body.extra_days,
            extra_paisa=body.extra_paisa,
            respond_by=add_working_days(
                ctx.now, RESPONSE_WORKING_DAYS, frozenset(settings.calendar.holidays)
            ),
            created_at=ctx.now,
            updated_at=ctx.now,
        )
        db.add(request)
        await db.flush()
        await _record(db, project, request, "plan_change.proposed", ctx, by_client=by_client)
        lead = await _lead(db, team)
        other = lead if by_client else project.client_id
        if other is not None:
            await _tell(db, [other], project, "PLAN_CHANGE_PROPOSED", request)
        out = await _out(db, ctx, project, lead, request)
        await db.commit()
    return out


def _check_size(project: Project, body: PlanChangeIn) -> None:
    days = body.extra_days or body.duration_days or 0
    if project.deadline_days + days > MAX_DEADLINE:
        raise _bad("extra_days", f"A project can't be longer than {MAX_DEADLINE} days.")


async def _record(
    db: AsyncSession, project: Project, r: PlanChangeRequest, event: str, ctx: Ctx | None,
    *, by_client: bool,
) -> None:  # fmt: skip
    data: dict[str, Any] = {
        "plan_change_id": r.id, "kind": r.kind, "milestone_id": r.milestone_id,
    }  # fmt: skip
    if event == "plan_change.decided":
        data["result"] = r.status.value
    at = ctx.now if ctx is not None else r.updated_at
    activity.record_system(
        db, project_id=project.id, type=event, entity_type="PLAN_CHANGE", entity_id=r.id,
        actor_id=ctx.uid if ctx else None, subject_id=None, data=data, at=at,
    )  # fmt: skip
    await write_audit(
        db,
        action="plan_change.proposed"
        if event == "plan_change.proposed"
        else f"plan_change.{r.status.value.lower()}",
        entity_type="plan_change",
        entity_id=r.id,
        actor_id=ctx.uid if ctx else None,
        actor_role="SYSTEM" if ctx is None else ("CLIENT" if by_client else "DEVELOPER"),
        after={"kind": r.kind, "extra_days": r.extra_days, "extra_paisa": r.extra_paisa,
               "agreement_version": r.agreement_version},
    )  # fmt: skip


_TEXT = {
    "PLAN_CHANGE_PROPOSED": ("A plan change was proposed", "was proposed"),
    "PLAN_CHANGE_APPROVED": ("A plan change was approved", "was approved"),
    "PLAN_CHANGE_REJECTED": ("A plan change was rejected", "was rejected"),
    "PLAN_CHANGE_EXPIRED": ("A plan change expired", "expired without an answer"),
}


async def _tell(
    db: AsyncSession, people: list[uuid.UUID], project: Project, kind: str, r: PlanChangeRequest
) -> None:
    title, what = _TEXT[kind]
    body = f"A plan change for “{project.title}” {what}."
    if kind == "PLAN_CHANGE_PROPOSED" and r.respond_by is not None:
        body += f" Please answer by {display_time(r.respond_by)}."
    for uid in dict.fromkeys(people):
        await notify(
            db, uid, kind, title=title, body=body, link=link(project.id),
            email=EmailSpec("plan_change", {"project": project.title, "detail": body}),
        )  # fmt: skip


# --------------------------------------------------------------------------- answering


async def _load(
    db: AsyncSession, ctx: Ctx, change_id: uuid.UUID
) -> tuple[submissions.Locked, PlanChangeRequest, bool]:
    """The request under the project's locks and the caller's side; 404 for outsiders."""
    project_id = await db.scalar(
        select(PlanChangeRequest.project_id).where(
            PlanChangeRequest.id == change_id, PlanChangeRequest.kind.is_not(None)
        )
    )
    if project_id is None:
        raise NotFoundError
    locked = await submissions.lock_project_money(db, project_id)
    request = await db.scalar(
        select(PlanChangeRequest).where(PlanChangeRequest.id == change_id).with_for_update()
    )
    if request is None:  # pragma: no cover - read just above
        raise NotFoundError
    is_client = await _side(db, locked.project, locked.team, ctx.uid)
    return locked, request, is_client


def _check_open(project: Project, r: PlanChangeRequest, now: datetime) -> None:
    if r.status != PlanChangeStatus.PENDING:
        raise InvalidStateTransition(r.status.value, [], "This plan change was already answered.")
    if r.respond_by is None or r.respond_by <= now:
        raise InvalidStateTransition("EXPIRED", [], "The time to answer this plan change passed.")
    if project.status != ProjectStatus.IN_PROGRESS:
        raise InvalidStateTransition(
            project.status.value, [], "The plan changes only while the project is in progress."
        )


async def _answer(
    ctx: Ctx, change_id: uuid.UUID, note: str | None, key_header: str | None, verb: str
) -> PlanChangeOut:
    authorize(ctx.principal, "plan_change.answer")
    key = idempotency.parse_key(key_header)
    fingerprint = idempotency.request_fingerprint(
        "POST", f"/api/v1/plan-changes/{change_id}/{verb}", {"note": note}
    )
    async with _system() as db:
        stored = await idempotency.begin(
            db, user_id=ctx.uid, key=key, fingerprint=fingerprint, now=ctx.now
        )
        if stored is not None:
            await db.rollback()
            return PlanChangeOut.model_validate(stored.body)
        locked, request, is_client = await _load(db, ctx, change_id)
        project = locked.project
        _check_open(project, request, ctx.now)
        proposed_by_client = request.proposed_by == project.client_id
        if verb == "withdraw":
            if is_client != proposed_by_client:
                raise ForbiddenError("Only the side that proposed it can withdraw it.")
            request.status = PlanChangeStatus.WITHDRAWN
        elif is_client == proposed_by_client:
            raise ForbiddenError("The other side answers a plan change.")
        elif verb == "reject":
            request.status = PlanChangeStatus.REJECTED
        else:
            await _apply(db, ctx, locked, request)
            request.status = PlanChangeStatus.APPROVED
        request.responded_by = ctx.uid
        request.responded_at = ctx.now
        request.response_note = note
        request.updated_at = ctx.now
        await db.flush()
        await _record(db, project, request, "plan_change.decided", ctx, by_client=is_client)
        lead = await _lead(db, locked.team)
        if verb != "withdraw":
            other = project.client_id if proposed_by_client else lead
            people = [other] if other is not None else []
            kind = "PLAN_CHANGE_REJECTED"
            if verb == "approve":
                kind = "PLAN_CHANGE_APPROVED"
                people += await _developers(db, locked.team)
            await _tell(db, [p for p in people if p != ctx.uid], project, kind, request)
        out = await _out(db, ctx, project, lead, request)
        await idempotency.complete(
            db, user_id=ctx.uid, key=key, status_code=200, body=out.model_dump(mode="json")
        )
        project_id = project.id
        await db.commit()
    if verb == "approve":
        await monitoring.mark_dirty(project_id, ctx.now)
        client_trust.touch(project_id)
    return out


async def approve(
    ctx: Ctx, change_id: uuid.UUID, body: PlanChangeAnswerIn, key: str | None
) -> PlanChangeOut:
    return await _answer(ctx, change_id, body.note, key, "approve")


async def reject(
    ctx: Ctx, change_id: uuid.UUID, body: PlanChangeAnswerIn, key: str | None
) -> PlanChangeOut:
    return await _answer(ctx, change_id, body.note, key, "reject")


async def withdraw(ctx: Ctx, change_id: uuid.UUID, key: str | None) -> PlanChangeOut:
    return await _answer(ctx, change_id, None, key, "withdraw")


async def _developers(db: AsyncSession, team: Team) -> list[uuid.UUID]:
    return list(
        await db.scalars(
            select(TeamMember.developer_id).where(
                TeamMember.team_id == team.id, TeamMember.status == MemberStatus.ACTIVE
            )
        )
    )


async def _apply(
    db: AsyncSession, ctx: Ctx, locked: submissions.Locked, r: PlanChangeRequest
) -> None:
    """The change itself, under the project's locks: the milestone or the change order, the
    deadline, the budget, the plan baseline and the agreement (both acceptances)."""
    project = locked.project
    if r.kind is None or r.milestone_id is None:
        raise RuntimeError("an unfinished plan change")
    kind = PlanChangeKind(r.kind)
    milestone = await _check_target(db, kind, locked.milestones.get(r.milestone_id))
    if kind is PlanChangeKind.EXTEND_MILESTONE:
        milestone.duration_days += r.extra_days
        milestone.deliverables = [*milestone.deliverables, *r.added_deliverables]
        milestone.acceptance_criteria = [*milestone.acceptance_criteria, *r.added_criteria]
        extra = r.extra_days
    else:
        extra = int(r.changes["duration_days"])
        await _add_order(db, ctx, locked, milestone, r)
        project.budget_paisa += r.extra_paisa
    await _lengthen(db, project, extra)
    await _baseline(db, project, created_by=r.proposed_by, agreed=True, reason="Plan change")
    agreement = await agreements.write_version(
        db, project, actor=r.proposed_by, now=ctx.now, accepted=True,
        reason="A plan change both sides approved.",
    )  # fmt: skip
    if agreement is None or r.proposed_by is None:  # an approved change always changes a term
        raise RuntimeError("a plan change left the agreement as it was")
    lead = await _lead(db, locked.team)
    for uid, role in ((project.client_id, AgreementRole.CLIENT), (lead, AgreementRole.MEMBER)):
        if uid is not None:
            await agreements.record_acceptance(db, agreement, uid, role, ctx.now)
    r.agreement_version = agreement.version


async def _lengthen(db: AsyncSession, project: Project, extra: int) -> None:
    """The project's deadline, `extra` days later, and the hours kept for its members."""
    if project.deadline_days + extra > MAX_DEADLINE:
        raise _bad("extra_days", f"A project can't be longer than {MAX_DEADLINE} days.")
    project.deadline_days += extra
    project.version += 1
    if project.start_date is not None:  # the members' hours are kept until the new deadline
        await db.execute(
            update(AvailabilityReservation)
            .where(
                AvailabilityReservation.project_id == project.id,
                AvailabilityReservation.status == ReservationStatus.CONFIRMED,
            )
            .values(to_date=project.start_date + timedelta(days=project.deadline_days))
        )
    await db.flush()


async def extend_by_dispute(
    db: AsyncSession, project: Project, milestone: Milestone, days: int, *,
    actor: uuid.UUID, now: datetime, settled: bool,
) -> int:  # fmt: skip
    """More time for a milestone, by an admin's decision or a settlement (§25.6.3): the plan, its
    baseline and a new agreement version. Returns that version. The caller holds the locks."""
    milestone.duration_days += days
    await _lengthen(db, project, days)
    reason = "A settlement both sides accepted." if settled else "A dispute decision."
    await _baseline(db, project, created_by=actor, agreed=settled, reason=reason)
    agreement = await agreements.write_version(
        db, project, actor=actor, now=now, accepted=True, reason=reason
    )
    if agreement is None:
        raise RuntimeError("more time left the agreement as it was")
    return agreement.version


async def _add_order(
    db: AsyncSession, ctx: Ctx, locked: submissions.Locked, after: Milestone,
    r: PlanChangeRequest,
) -> None:  # fmt: skip
    """A milestone with its own price and share 0 (D396), after the one it follows. The client
    funds it through the normal route."""
    project = locked.project
    order = Milestone(
        project_id=project.id,
        name=r.changes["name"],
        description=r.description or "",
        duration_days=int(r.changes["duration_days"]),
        share_bp=0,
        position=max(m.position for m in locked.milestones.values()) + 1,
        status=MilestoneStatus.PLANNED,
        deliverables=r.added_deliverables,
        acceptance_criteria=r.added_criteria,
        revisions_included=int(r.changes["revisions_included"]),
        change_order=True,
        fixed_gross_paisa=r.extra_paisa,
    )
    db.add(order)
    await db.flush()
    db.add(
        MilestoneDependency(project_id=project.id, predecessor_id=after.id, successor_id=order.id)
    )
    await db.flush()
    await escrow.ensure_escrows(db, project.id, [*locked.milestones.values(), order])
    # Ready at once when the milestone it follows is already done: the client's funding time runs.
    _active, waiting = await escrow.activate_ready(db, project, weeks.dhaka_date(ctx.now), ctx.now)
    await money_notify.waiting_for_funding(db, project, waiting)


async def _baseline(
    db: AsyncSession, project: Project, *, created_by: uuid.UUID | None, agreed: bool, reason: str
) -> None:
    """The plan both sides now work to (§7.3), next to the earlier ones."""
    milestones, result = await agreements.plan(db, project.id)
    last = await db.scalar(
        select(func.max(PlanBaseline.version)).where(PlanBaseline.project_id == project.id)
    )
    baseline = PlanBaseline(
        project_id=project.id,
        version=int(last or 0) + 1,
        cpm=cpm_to_json(result, {str(m.id): m.name for m in milestones}),
        reason=reason,
        created_by=created_by,
        approved_by_client=agreed,
        approved_by_lead=agreed,
    )
    db.add(baseline)
    await db.flush()
    project.current_baseline_id = baseline.id


# --------------------------------------------------------------------------- expiry


async def expire_due(now: datetime) -> int:
    """`disputes.advance` (every 15 minutes): a request nobody answered in time is EXPIRED and its
    proposer is told. One transaction each; a second run finds nothing."""
    async with _system() as db:
        due = list(
            (
                await db.execute(
                    select(PlanChangeRequest.id, PlanChangeRequest.project_id)
                    .where(PENDING, PlanChangeRequest.respond_by <= now)
                    .order_by(PlanChangeRequest.respond_by, PlanChangeRequest.id)
                )
            ).tuples()
        )
    done = 0
    for change_id, project_id in due:
        async with _system() as db:
            project = await db.scalar(
                select(Project).where(Project.id == project_id).with_for_update()
            )
            r = await db.scalar(
                select(PlanChangeRequest)
                .where(PlanChangeRequest.id == change_id, PENDING)
                .with_for_update()
            )
            if project is None or r is None or r.respond_by is None or r.respond_by > now:
                continue
            r.status = PlanChangeStatus.EXPIRED
            r.updated_at = now
            await db.flush()
            await _record(db, project, r, "plan_change.decided", None, by_client=False)
            if r.proposed_by is not None:
                await _tell(db, [r.proposed_by], project, "PLAN_CHANGE_EXPIRED", r)
            await db.commit()
            done += 1
    return done
