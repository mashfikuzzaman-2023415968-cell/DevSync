"""Cancelling a project while the work is on (spec §8 Project "cancellation", §9.12.1; D135,
D182, D266, D276).

Refused while anything is waiting on someone: a milestone in review (SUBMITTED), sent back
(CHANGES_REQUESTED) or in dispute (DISPUTED), or any open dispute on the project; the 409 says
what to finish first. Otherwise, in one SYSTEM transaction under `lock_project_money`'s order:

- each funded milestone that hasn't started (FUNDED, PLANNED with a funded escrow) is refunded
  to the client (`refund:{milestone}`, fee kept, §9.12.1);
- each ACTIVE milestone with a funded escrow is frozen and an `OTHER` dispute opened with
  `origin = CANCELLATION`, opened by the client (whoever cancelled), so an admin decides what the
  work so far is worth; the cancelling admin is never a party;
- the project is CANCELLED at once, the bonus pool goes back (`bonus-return:{project}`), team
  repair proposals still open are cancelled;
- the team is released (members COMPLETED, reservations freed) now if no case was opened, or
  when the last cancellation case is decided (`dispute_outcomes`);
- the client and the team are told; admins get the cases through the usual notice job.

An admin needs a step-up and an `Idempotency-Key` (a repeat returns the first answer); the
client's own cancel uses the same function without a step-up (`projects.cancel`), where a
repeat is refused by the state (the project is no longer in progress) and every posting has its
own unique key (D303).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import func, select, update

from app.core import idempotency
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.clock import to_display
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.money_types import OPEN_DISPUTES, EscrowStatus
from app.core.notification_types import NotificationType
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import RepairProposal, RepairStatus, TeamStatus
from app.models.money import Dispute, DisputeCategory, DisputeOrigin
from app.models.projects import MilestoneStatus, Project, ProjectStatus
from app.schemas.admin_projects import CancelOut
from app.services import client_trust, disputes, money_notify, monitoring, payouts, reviews
from app.services.context import Ctx, require_step_up
from app.services.notifications import notify

MIN_REASON = 20
MAX_REASON = 500
WAITING = {
    MilestoneStatus.SUBMITTED: "in review",
    MilestoneStatus.CHANGES_REQUESTED: "sent back for changes",
    MilestoneStatus.DISPUTED: "in dispute",
}
UNSTARTED = (MilestoneStatus.FUNDED, MilestoneStatus.PLANNED)
CLAIM = "The project was cancelled while this milestone was being worked on. Reason: {reason}"
ASKED = "Decide what the work done so far is worth"


class Acting(Protocol):
    """Who cancels, and when: a request's context, or a dispute decision being carried out."""

    @property
    def uid(self) -> uuid.UUID: ...
    @property
    def now(self) -> datetime: ...


@dataclass
class _Done:
    refunded: list[uuid.UUID] = field(default_factory=list)
    refunded_paisa: int = 0
    cases: list[uuid.UUID] = field(default_factory=list)
    released_team: bool = False
    bonus_returned_paisa: int = 0


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _check_reason(reason: str) -> str:
    text = reason.strip()
    if not MIN_REASON <= len(text) <= MAX_REASON:
        raise DomainError(
            f"Give a reason of {MIN_REASON} to {MAX_REASON} characters: everyone on the "
            "project reads it.",
            code=ErrorCode.VALIDATION_ERROR,
            fields={"reason": "Length"},
        )
    return text


async def _refuse_if_waiting(
    db: Any, project: Project, milestones: list[Any], *, own_case: uuid.UUID | None = None
) -> None:
    waiting = [f"“{m.name}” is {WAITING[m.status]}" for m in milestones if m.status in WAITING]
    open_cases = int(
        await db.scalar(
            select(func.count())
            .select_from(Dispute)
            .where(
                Dispute.project_id == project.id,
                Dispute.status.in_(list(OPEN_DISPUTES)),
                *([Dispute.id != own_case] if own_case is not None else []),
            )
        )
        or 0
    )
    if open_cases:
        waiting.append(f"{open_cases} dispute{'s are' if open_cases > 1 else ' is'} open")
    if waiting:
        raise InvalidStateTransition(
            project.status.value, [],
            "Finish these first: " + "; ".join(waiting) + ". Then cancel.",
        )  # fmt: skip


async def cancel_in_progress(
    ctx: Ctx, project_id: uuid.UUID, reason: str, *, by_admin: bool,
    idempotency_key: str | None = None,
) -> CancelOut:  # fmt: skip
    """Cancel an IN_PROGRESS project (D276). Admins: step-up and a key; the client: their own
    project only (others get 404)."""
    if by_admin:
        authorize(ctx.principal, "admin.project.cancel")
        require_step_up(ctx)
    text = _check_reason(reason)
    key = idempotency.parse_key(idempotency_key) if by_admin else None
    from app.services.submissions import lock_project_money  # noqa: PLC0415 - imports disputes

    async with _system() as db:
        if key is not None:
            fingerprint = idempotency.request_fingerprint(
                "POST", f"/api/v1/admin/projects/{project_id}/cancel", {"reason": text}
            )
            stored = await idempotency.begin(db, user_id=ctx.uid, key=key,
                                             fingerprint=fingerprint, now=ctx.now)  # fmt: skip
            if stored is not None:
                await db.rollback()
                return CancelOut.model_validate(stored.body)
        locked = await lock_project_money(db, project_id)
        project = locked.project
        if not by_admin and project.client_id != ctx.uid:
            raise NotFoundError
        if project.status != ProjectStatus.IN_PROGRESS:
            raise InvalidStateTransition(
                project.status.value, [],
                "Only a project whose work is in progress is cancelled this way."
                if project.status != ProjectStatus.ON_HOLD
                else "This project is paused for a dispute; decide it first, then cancel.",
            )  # fmt: skip
        milestones = sorted(locked.milestones.values(), key=lambda m: (m.position, str(m.id)))
        await _refuse_if_waiting(db, project, milestones)

        done = await _settle(db, locked, milestones, text, ctx, by_admin=by_admin)
        await _close(db, locked, done, text, ctx, by_admin=by_admin)
        out = CancelOut(
            project_id=project.id, status="CANCELLED", refunded_milestones=len(done.refunded),
            refunded_paisa=done.refunded_paisa, disputes=done.cases,
            bonus_returned_paisa=done.bonus_returned_paisa, team_released=done.released_team,
        )  # fmt: skip
        if key is not None:
            await idempotency.complete(db, user_id=ctx.uid, key=key, status_code=200,
                                       body=out.model_dump(mode="json"))  # fmt: skip
        await db.commit()
    for case_id in done.cases:
        money_notify.queue_admin_notice(case_id)
    await monitoring.mark_dirty(project_id, ctx.now)
    client_trust.touch(project_id)
    return out


async def terminate(
    db: Any, locked: Any, act: Acting, *, reason: str, own_case: uuid.UUID
) -> _Done:
    """A dispute decision, or a settlement, ends the project (D406): the same steps as cancelling
    it, in the caller's transaction, leaving out the case that decides it. That case's own
    milestone is settled before this runs."""
    project = locked.project
    if project.status not in (ProjectStatus.IN_PROGRESS, ProjectStatus.ON_HOLD):
        raise InvalidStateTransition(project.status.value, [], "This project isn't running.")
    milestones = sorted(locked.milestones.values(), key=lambda m: (m.position, str(m.id)))
    await _refuse_if_waiting(db, project, milestones, own_case=own_case)
    project.status = ProjectStatus.IN_PROGRESS  # paused since the decision; it ends here
    project.on_hold_since = None
    await db.flush()
    done = await _settle(db, locked, milestones, reason, act, by_admin=True)
    await _close(db, locked, done, reason, act, by_admin=True)
    return done


async def _settle(
    db: Any, locked: Any, milestones: list[Any], text: str, act: Acting, *, by_admin: bool
) -> _Done:
    """Refund each un-started funded milestone; freeze each active one and open its case."""
    project = locked.project
    done = _Done()
    for m in milestones:
        esc = locked.escrows.get(m.id)
        if esc is None or esc.status is not EscrowStatus.FUNDED:
            continue
        if m.status in UNSTARTED:
            done.refunded_paisa += await payouts.refund_unstarted(
                db, project=project, milestone=m, escrow=esc, now=act.now, actor=act.uid
            )
            done.refunded.append(m.id)
        elif m.status is MilestoneStatus.ACTIVE:
            done.cases.append(
                await _open_case(
                    db, project, (m, esc), CLAIM.format(reason=text), act, by_admin=by_admin
                )
            )
    return done


async def _open_case(
    db: Any, project: Any, held: tuple[Any, Any], claim: str, act: Acting, *, by_admin: bool
) -> uuid.UUID:
    """What the started work is worth: the client and the lead may settle it, else an admin
    decides (§25.6.1, the "Something else" row)."""
    from app.services import dispute_opening, platform_settings  # noqa: PLC0415

    m, esc = held
    existing = await disputes.open_case_on(db, milestone_id=m.id)
    if existing is not None:
        raise disputes._already_open(existing)
    _version, settings = await platform_settings.get_active(db)
    await dispute_opening.hold(db, m, esc, DisputeCategory.OTHER, actor=act.uid, now=act.now)
    case = await dispute_opening.start(
        db, project,
        dispute_opening.NewCase(
            category=DisputeCategory.OTHER, claim=claim, wish="OTHER",
            wish_text=ASKED, opened_by=project.client_id,
            respondent_id=await disputes._lead(db, project.id) or project.client_id,
            actor_role="ADMIN" if by_admin else "CLIENT", milestone_id=m.id,
            origin=DisputeOrigin.CANCELLATION,
            events=[{"date": to_display(act.now).date().isoformat(),
                     "text": "The project was cancelled while this milestone was in work."}],
        ),
        now=act.now, settings=settings,
    )  # fmt: skip
    return case.id


async def _close(
    db: Any, locked: Any, done: _Done, text: str, act: Acting, *, by_admin: bool
) -> None:
    """The project CANCELLED, the bonus pool back, repair closed, the team released when no case
    was opened, the audit row and the notices."""
    from app.services import dispute_opening  # noqa: PLC0415 - it imports this module's callers

    project = locked.project
    before = project.status.value
    project.status = ProjectStatus.CANCELLED
    project.cancel_reason = text
    project.cancelled_at = act.now
    project.version += 1
    done.bonus_returned_paisa = await payouts.bonus_return(db, project, now=act.now, actor=act.uid)
    await db.execute(
        update(RepairProposal)
        .where(RepairProposal.team_id == locked.team.id,
               RepairProposal.status.in_([RepairStatus.COMPUTING, RepairStatus.READY,
                                          RepairStatus.NO_CANDIDATES]))
        .values(status=RepairStatus.CANCELLED)
    )  # fmt: skip
    members: list[Any]
    if not done.cases:
        members, _released = await reviews.release_team(db, project, TeamStatus.CANCELLED)
        done.released_team = True
    else:
        members = await money_notify.team_developers(db, locked.team)
    await write_audit(
        db, action="project.cancel", entity_type="project", entity_id=project.id,
        actor_id=act.uid, actor_role="ADMIN" if by_admin else "CLIENT",
        before={"status": before},
        after={"status": "CANCELLED", "cause": "CANCELLED_IN_PROGRESS",
               "refunded": [str(i) for i in done.refunded], "refunded_paisa": done.refunded_paisa,
               "cases": [str(i) for i in done.cases],
               "bonus_returned_paisa": done.bonus_returned_paisa,
               "team_released": done.released_team},
    )  # fmt: skip
    await _tell(db, project, members, done, by_admin=by_admin, act=act)
    for case_id in done.cases:
        d = await db.get(Dispute, case_id)
        if d is not None:
            await dispute_opening.tell_opened(db, project, d, now=act.now)


async def cancel(
    ctx: Ctx, project_id: uuid.UUID, reason: str, idempotency_key: str | None
) -> CancelOut:
    """`POST /admin/projects/{id}/cancel` (step-up): while the work is on, `cancel_in_progress`;
    before it starts, the free cancellation (§8, D135) everyone else uses. A repeat with the same
    key returns the first answer whichever path it took."""
    authorize(ctx.principal, "admin.project.cancel")
    require_step_up(ctx)
    text = _check_reason(reason)
    key = idempotency.parse_key(idempotency_key)
    fingerprint = idempotency.request_fingerprint(
        "POST", f"/api/v1/admin/projects/{project_id}/cancel", {"reason": text}
    )
    async with _system() as db:
        stored = await idempotency.begin(db, user_id=ctx.uid, key=key, fingerprint=fingerprint,
                                         now=ctx.now)  # fmt: skip
        await db.rollback()  # only a look: the work below reserves the key in its transaction
        if stored is not None:
            return CancelOut.model_validate(stored.body)
        status = await db.scalar(select(Project.status).where(Project.id == project_id))
    if status is None:
        raise NotFoundError
    if status in (ProjectStatus.IN_PROGRESS, ProjectStatus.ON_HOLD):
        return await cancel_in_progress(ctx, project_id, text, by_admin=True,
                                        idempotency_key=idempotency_key)  # fmt: skip
    from app.services import projects  # noqa: PLC0415 - projects imports this module

    project = await projects.cancel(ctx, project_id, text)
    out = CancelOut(project_id=project.id, status="CANCELLED", refunded_milestones=0,
                    refunded_paisa=0, disputes=[], bonus_returned_paisa=0,
                    team_released=False)  # fmt: skip
    async with _system() as db:
        await idempotency.begin(db, user_id=ctx.uid, key=key, fingerprint=fingerprint,
                                now=ctx.now)  # fmt: skip
        await idempotency.complete(db, user_id=ctx.uid, key=key, status_code=200,
                                   body=out.model_dump(mode="json"))  # fmt: skip
        await db.commit()
    return out


async def _tell(
    db: Any, project: Project, members: list[Any], done: _Done, *, by_admin: bool, act: Acting
) -> None:
    """§12 "Project cancelled": the team, and the client when an admin cancelled it."""
    held = (
        " An admin decides what the work in progress is worth; the money for it is on hold."
        if done.cases else ""
    )  # fmt: skip
    who = "An admin" if by_admin else "The client"
    targets: list[uuid.UUID] = [getattr(m, "developer_id", m) for m in members]
    if by_admin:
        targets.append(project.client_id)
    for uid in dict.fromkeys(targets):
        await notify(
            db, uid, NotificationType.PROJECT_CANCELLED,
            title=f"“{project.title}” was cancelled",
            body=f"{who} cancelled the project while the work was on.{held}",
            link=f"/w/{project.id}",
            at=act.now,
        )  # fmt: skip
        await db.flush()
