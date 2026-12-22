"""What an outcome does (spec §25.6.3 stage 4; D381, D383, D384, D406, D407, D425).

One function, `run`, carries out every outcome of a case opened from Phase 14, whoever ordered it:
an accepted settlement, a direction that applies at once, or a decision whose appeal period has
ended. `preview` runs the same code and takes everything back, so what people confirm is what
happens. The money, the split and the review parts are `dispute_outcomes`' own: there is one way to
move money in a dispute.

`run` never changes the case's stage or writes its record; the caller does, under the same locks."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import to_display
from app.core.dispute_cases import CaseState, outcomes
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.money_types import DisputeCategory as C
from app.core.money_types import DisputeOrigin, SubmissionDecision
from app.core.money_types import DisputeOutcome as O
from app.models.formation import MemberStatus, TeamMember
from app.models.money import Dispute, MilestoneSubmission
from app.models.projects import Milestone, MilestoneStatus, ProjectStatus
from app.schemas.disputes import OutcomeIn, Posting, PreviewOut, ResolveIn
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import dispute_outcomes as old
from app.services.dispute_outcomes import Case, Plan

M = MilestoneStatus
# A milestone whose dates can still move.
MOVABLE = frozenset({M.PLANNED, M.FUNDED, M.ACTIVE, M.CHANGES_REQUESTED})
FUND_BY_MAX_DAYS = 30
BP = 10_000


# The reason a preview carries. A review's removal or kept contest checks its reason's length
# (20 characters) even in a preview, which is rolled back; the hash never includes the reason.
PREVIEW_REASON = "A preview of this decision; it changes nothing."


@dataclass(frozen=True)
class Act:
    """Who carries it out, when, and why, in words people read. `settled`: both sides agreed."""

    uid: uuid.UUID
    now: datetime
    reason: str
    settings: PlatformSettingsValues
    settled: bool = False


async def load(db: AsyncSession, dispute_id: uuid.UUID, *, lock: bool) -> Case:
    """The case and all an outcome touches. With `lock`, the project's money is locked first
    whatever the category: an ended project or a longer plan reaches every milestone."""
    if not lock:
        return await old.load_case(db, dispute_id, lock=False)
    from app.services.submissions import lock_project_money  # noqa: PLC0415 - import cycle

    project_id = await db.scalar(select(Dispute.project_id).where(Dispute.id == dispute_id))
    if project_id is None:
        raise NotFoundError
    locked = await lock_project_money(db, project_id)
    case = await old.load_case(db, dispute_id, lock=True)
    case.locked = locked
    return case


async def _last_round(db: AsyncSession, milestone_id: uuid.UUID) -> MilestoneSubmission | None:
    return await db.scalar(
        select(MilestoneSubmission)
        .where(MilestoneSubmission.milestone_id == milestone_id)
        .order_by(MilestoneSubmission.round.desc())
        .limit(1)
    )


async def state_of(db: AsyncSession, case: Case) -> CaseState:
    """The case as the rules read it."""
    d, m = case.d, case.milestone
    disputed = m is not None and m.status is M.DISPUTED
    last = await _last_round(db, m.id) if m is not None and disputed else None
    movable = await db.scalar(
        select(func.count()).select_from(Milestone).where(
            Milestone.project_id == d.project_id, Milestone.status.in_(MOVABLE),
            *([Milestone.id == m.id] if m is not None else []),
        )
    )  # fmt: skip
    member = await _active_member(db, case, d.respondent_id)
    return CaseState(
        category=d.category,
        cancellation=d.origin == DisputeOrigin.CANCELLATION.value,
        frozen=case.frozen,
        milestone_disputed=disputed,
        submission_disputed=case.submission is not None,
        changes_requested=d.category is C.PAYMENT and disputed and case.submission is None
        and last is not None and last.decision is SubmissionDecision.CHANGES,
        milestone_open=bool(movable),
        awaiting_funding=d.category is C.PAYMENT and m is not None and m.status is M.PLANNED,
        split_open=m is not None
        and (case.split is None or case.split.status not in old.SETTLED_SPLITS),
        project_running=case.project.status in (ProjectStatus.IN_PROGRESS, ProjectStatus.ON_HOLD),
        against_member=member is not None,
    )  # fmt: skip


async def _active_member(db: AsyncSession, case: Case, uid: uuid.UUID) -> TeamMember | None:
    from app.models.formation import Team  # noqa: PLC0415

    return await db.scalar(
        select(TeamMember)
        .join(Team, Team.id == TeamMember.team_id)
        .where(
            Team.project_id == case.project.id, TeamMember.developer_id == uid,
            TeamMember.status == MemberStatus.ACTIVE,
        )
        .limit(1)
    )  # fmt: skip


def _bad(name: str, message: str) -> DomainError:
    return DomainError(message, code=ErrorCode.VALIDATION_ERROR, fields={name: message})


async def check(db: AsyncSession, case: Case, order: OutcomeIn, *, now: datetime) -> None:
    """Refuse an outcome that doesn't fit the case as it stands."""
    state = await state_of(db, case)
    allowed = outcomes(state)
    kind = O(order.kind)
    if kind not in allowed:
        raise _bad("kind", "This result doesn't fit the case now. It can be: "
                   + ", ".join(o.value for o in allowed))  # fmt: skip
    if order.shares and not old.new_split_offered(case.d.category, kind, case.frozen):
        raise _bad("shares", "A new split doesn't go with this result.")
    if kind is O.TERMINATION:
        needs = state.frozen and state.milestone_disputed
        if needs != (order.release_bp is not None):
            raise _bad("release_bp", "Say which part of the disputed milestone is paid." if needs
                       else "No disputed milestone holds money here.")  # fmt: skip
    if order.due_date is not None:
        days = (order.due_date - to_display(now).date()).days
        if not 1 <= days <= FUND_BY_MAX_DAYS:
            raise _bad("due_date", f"Choose a day in the next {FUND_BY_MAX_DAYS} days.")
    if order.unmet_criteria and case.milestone is not None:
        from app.services.submissions import check_unmet  # noqa: PLC0415

        check_unmet(case.milestone, order.unmet_criteria)


def _terms(order: OutcomeIn, kind: O, act: Act) -> ResolveIn:
    """The same order in the words of the shared money, split and review parts."""
    return ResolveIn.model_construct(
        outcome=kind.value, release_bp=order.release_bp, shares=order.shares, reason=act.reason,
        preview_hash=None,
    )  # fmt: skip


async def run(db: AsyncSession, case: Case, order: OutcomeIn, act: Act) -> Plan:
    """Carry the outcome out, in the caller's SYSTEM transaction, after `load(lock=True)`."""
    await check(db, case, order, now=act.now)
    kind, plan = O(order.kind), Plan()
    if kind in old.MONEY:
        await old._money(db, case, _terms(order, kind, act), kind, plan, now=act.now,
                         admin_id=act.uid)  # fmt: skip
    elif kind is O.TERMINATION:
        await _terminate(db, case, order, plan, act)
        return plan  # the project is over: nothing else follows
    elif kind is O.NEW_SPLIT:
        await old._new_split(db, case, _terms(order, kind, act), plan, now=act.now,
                             admin_id=act.uid)  # fmt: skip
    elif kind in (O.REMOVE_REVIEW, O.KEEP_REVIEW):
        await old._review(db, case, kind, _terms(order, kind, act), plan, now=act.now,
                          admin_id=act.uid)  # fmt: skip
    elif kind is O.CLAIM_REJECTED:
        await old._claim_rejected(db, case, plan, now=act.now)
    elif kind in (O.REQUEST_REVISION, O.UPHOLD_CHANGES):
        await _back_to_work(db, case, order, plan, act)
    elif kind is O.EXTENSION:
        await _more_time(db, case, order, plan, act)
    elif kind is O.HANDOVER:
        await _handover(db, case, plan, act)
    # NO_ACTION, REVISED_SCOPE and FUND_BY are directions: the record is what they do.
    await old._after(db, case, kind, plan, admin_id=act.uid, now=act.now)
    return plan


async def _back_to_work(
    db: AsyncSession, case: Case, order: OutcomeIn, plan: Plan, act: Act
) -> None:
    """The work is redone: a new revision an admin asks for, or the client's own request upheld,
    whose round and count stay as they were (D419)."""
    m = case.milestone
    if m is None or case.escrow is None:
        raise InvalidStateTransition("NONE", [], "This case names no milestone.")
    if order.kind == "REQUEST_REVISION":
        await old._request_revision(
            db, case, _terms(order, O.REQUEST_REVISION, act), plan, now=act.now,
            admin_id=act.uid, unmet=[u.model_dump() for u in order.unmet_criteria],
        )  # fmt: skip
    else:
        from app.services import payouts  # noqa: PLC0415

        await payouts.unfreeze(db, case.escrow)
        plan.change("ESCROW", "FROZEN", "FUNDED")
        plan.change("MILESTONE", m.status.value, "ACTIVE")
        m.status = M.ACTIVE
    await db.flush()
    if order.extra_days:
        await _lengthen(db, case, m, order.extra_days, plan=plan, act=act)


async def _lengthen(
    db: AsyncSession, case: Case, m: Milestone, days: int, *, plan: Plan, act: Act
) -> None:
    from app.services import plan_changes  # noqa: PLC0415

    before = m.duration_days
    await plan_changes.extend_by_dispute(
        db, case.project, m, days, actor=act.uid, now=act.now, settled=act.settled
    )
    plan.change("PLAN", f"{before} days", f"{m.duration_days} days")


async def _more_time(db: AsyncSession, case: Case, order: OutcomeIn, plan: Plan, act: Act) -> None:
    target = case.milestone
    if target is None and case.locked is not None and order.milestone_id is not None:
        target = case.locked.milestones.get(order.milestone_id)
    if target is None or (order.milestone_id not in (None, target.id)):
        raise _bad("milestone_id", "Choose one of this project's milestones.")
    if target.status not in MOVABLE:
        raise InvalidStateTransition(target.status.value, [], "This milestone's dates are settled.")
    if order.extra_days is None:  # the schema requires it; kept for the type checker
        raise _bad("extra_days", "Say how many days are added.")
    await _lengthen(db, case, target, order.extra_days, plan=plan, act=act)


async def _handover(db: AsyncSession, case: Case, plan: Plan, act: Act) -> None:
    """The member leaves the team as in an approved removal, and a replacement is looked for."""
    from app.services import team  # noqa: PLC0415

    member = await _active_member(db, case, case.d.respondent_id)
    if member is None or case.locked is None:
        raise InvalidStateTransition("NONE", [], "This person isn't in the team any more.")
    plan.repair = await team.depart(
        db, case.project, case.locked.team, member, status=MemberStatus.REMOVED,
        reason=act.reason[:500], now=act.now, settings=act.settings,
    )  # fmt: skip
    plan.change("MEMBER", "ACTIVE", "REMOVED")


async def _terminate(db: AsyncSession, case: Case, order: OutcomeIn, plan: Plan, act: Act) -> None:
    """The project ends: the disputed milestone by its part, then as cancelling does. Approved work
    stays paid, work not started is refunded, work in progress gets its own case."""
    from app.services import project_cancel  # noqa: PLC0415

    if order.release_bp is not None:
        kind = {BP: O.RELEASE_FULL, 0: O.REFUND}.get(order.release_bp, O.PARTIAL)
        await old._money(db, case, _terms(order, kind, act), kind, plan, now=act.now,
                         admin_id=act.uid)  # fmt: skip
    before = case.project.status.value
    done = await project_cancel.terminate(
        db, case.locked, act, reason=act.reason[:500], own_case=case.d.id
    )
    client = case.project.client_id
    back = (("ESCROW", "Not started", done.refunded_paisa),
            ("BONUS_POOL", "Bonus pool", done.bonus_returned_paisa))  # fmt: skip
    for account, name, amount in back:
        if amount:
            plan.postings += [
                Posting.model_validate(
                    {"account": account, "user_id": None, "name": name, "amount_paisa": -amount}
                ),
                Posting(
                    account="CLIENT", user_id=client, name=case.names.get(client, "Client"),
                    amount_paisa=amount,
                ),
            ]  # fmt: skip
    plan.refund += done.refunded_paisa + done.bonus_returned_paisa
    plan.new_cases = list(done.cases)
    plan.change("PROJECT", before, "CANCELLED")


def record_of(order: OutcomeIn, plan: Plan) -> dict[str, Any]:
    """The outcome as the case, its decision and the client's payment records read it."""
    bp = {"RELEASE_FULL": BP, "REFUND": 0}.get(order.kind, order.release_bp)
    return {
        "kind": order.kind, "release_bp": bp,
        "shares": {str(s.member_id): s.share_bp for s in order.shares or []},
        "milestone_id": str(order.milestone_id) if order.milestone_id else None,
        "extra_days": order.extra_days,
        "due_date": order.due_date.isoformat() if order.due_date else None,
        "unmet_criteria": [u.model_dump() for u in order.unmet_criteria],
        "released_paisa": plan.released, "refund_paisa": plan.refund,
        "paid_by_user": plan.paid_by_user,
    }  # fmt: skip


def order_of(record: dict[str, Any]) -> OutcomeIn:
    """The order inside a stored record, to carry out later."""
    keys = ("kind", "milestone_id", "extra_days", "due_date", "unmet_criteria")
    doc = {k: record[k] for k in keys if record.get(k) is not None}
    if record["kind"] in ("PARTIAL", "TERMINATION") and record.get("release_bp") is not None:
        doc["release_bp"] = record["release_bp"]
    if record.get("shares"):
        doc["shares"] = [{"member_id": k, "share_bp": v} for k, v in record["shares"].items()]
    return OutcomeIn.model_validate(doc)


def preview_out(order: OutcomeIn, plan: Plan) -> PreviewOut:
    doc = {
        "order": order.model_dump(mode="json"),
        "postings": [p.model_dump(mode="json") for p in plan.postings],
        "changes": [c.model_dump(mode="json") for c in plan.changes],
    }
    return PreviewOut(outcome=order.kind, postings=plan.postings, changes=plan.changes,
                      released_paisa=plan.released, refund_paisa=plan.refund,
                      preview_hash=old.preview_hash(doc))  # fmt: skip


async def preview(
    db: AsyncSession, dispute_id: uuid.UUID, order: OutcomeIn, act: Act
) -> tuple[PreviewOut, dict[str, Any]]:
    """What the order would do now, taken back before this returns; and its record. The rows keep
    their locks, so what is confirmed right after is the same."""
    case = await load(db, dispute_id, lock=True)
    point = await db.begin_nested()
    try:
        plan = await run(db, case, order, act)
        return preview_out(order, plan), record_of(order, plan)
    finally:
        await point.rollback()
        db.expire_all()
