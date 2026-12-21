"""Payouts: the release of an approved milestone through the [PCS] payment policy, and the
money functions later phases call (spec §9.12, §9.12.1; D185, D187, D188, D189, D205, D209–D211).

`release` (called inside the approval's SYSTEM transaction, after its locks):
1. the split's shares (agreed, or the suggestion applied; a disputed split releases nothing and
   the frozen escrow waits for Phase 12);
2. the policy's inputs: the escrowed A, the milestone's share, the rating (auto-approval: 4),
   the revision count, on time by the forecast's day convention (D209), each member's accepted
   price and their slot's median eligible bid at formation (D210, D211), the bonus pool left;
3. one RELEASE (escrow −A, members +payment, client +the rest after a penalty), then one REWARD
   per rewarded member from the bonus pool (scaled if the pool is short);
4. append-only payout rows with the policy record and the settings version; the escrow RELEASED
   or PARTIALLY_RELEASED; the milestone PAID;
5. when every milestone is PAID: the project moves to REVIEW_WINDOW and the bonus pool left is
   returned (D185).

Phase 12 calls `dispute_partial` (§9.12.1 row 5), `refund_unstarted` (cancellation) and
`unfreeze`; `bonus_return` is used here at the end of a project.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms import payment_policy as policy
from app.algorithms.cpm import MilestoneInput, compute_cpm
from app.algorithms.decimal_money import BASIS_POINTS
from app.core.audit import write_audit
from app.core.errors import InvalidStateTransition
from app.core.money_types import EscrowStatus, LedgerKind, PayoutCase
from app.models.formation import FormationRun, Team, TeamMember, TeamStatus
from app.models.money import Account, Escrow, MilestoneSubmission, Payout
from app.models.projects import (
    Milestone,
    MilestoneDependency,
    MilestoneStatus,
    Project,
    ProjectStatus,
)
from app.services import ledger, platform_settings, reviews, splits


@dataclass(frozen=True)
class ReleaseResult:
    released: bool  # False: held (the split is disputed or the escrow is frozen)
    payouts: list[Payout]
    refund_paisa: int
    rewards_paisa: int
    scaled: bool
    review_window: bool  # the project moved to REVIEW_WINDOW


# D268: a refunded milestone is a finished one (§8 DISPUTED → REFUNDED).
FINISHED_MILESTONES = frozenset({MilestoneStatus.PAID, MilestoneStatus.REFUNDED})
ALL_REFUNDED_REASON = "Every milestone was refunded, so nothing was delivered."


def median_paisa(prices: list[int]) -> int | Decimal | None:
    """The median eligible bid, exact (D211): the mean of the middle two may be half a paisa."""
    if not prices:
        return None
    s = sorted(prices)
    n = len(s)
    if n % 2:
        return s[n // 2]
    total = s[n // 2 - 1] + s[n // 2]
    return total // 2 if total % 2 == 0 else Decimal(total) / 2


async def slot_medians(db: AsyncSession, team: Team) -> dict[str, int | Decimal | None]:
    """Median eligible bid price per slot from the confirmed run's candidate snapshot (D210)."""
    run = await db.get(FormationRun, team.run_id) if team.run_id else None
    candidates = (run.candidate_snapshot or {}).get("candidates", []) if run else []
    by_slot: dict[str, list[int]] = {}
    for c in candidates:
        by_slot.setdefault(str(c.get("slot_id")), []).append(int(c["price_paisa"]))
    return {slot: median_paisa(prices) for slot, prices in by_slot.items()}


async def planned_ef(db: AsyncSession, project_id: uuid.UUID) -> dict[uuid.UUID, int]:
    """Each milestone's planned EF day, by the same CPM the forecast uses (D209)."""
    milestones = list(await db.scalars(select(Milestone).where(Milestone.project_id == project_id)))
    deps = list(
        await db.scalars(
            select(MilestoneDependency).where(MilestoneDependency.project_id == project_id)
        )
    )
    preds: dict[uuid.UUID, list[str]] = {m.id: [] for m in milestones}
    for d in deps:
        preds.setdefault(d.successor_id, []).append(str(d.predecessor_id))
    cpm = compute_cpm(
        [
            MilestoneInput(
                id=str(m.id),
                duration_days=m.duration_days,
                predecessors=tuple(sorted(preds.get(m.id, ()))),
                name=m.name,
            )
            for m in milestones
        ]
    )
    return {m.id: cpm.nodes[str(m.id)].ef for m in milestones}


async def _bonus_available(db: AsyncSession, project_id: uuid.UUID) -> int | None:
    """The pool left, or None when the client never funded one (no rewards, D188): the bonus
    account exists only once a BONUS_FUND posted to it."""
    exists = await db.scalar(
        select(Account.id).where(Account.owner_type == "BONUS", Account.project_id == project_id)
    )
    if exists is None:
        return None
    return await ledger.balance(db, ledger.bonus(project_id))


async def release(
    db: AsyncSession,
    *,
    project: Project,
    team: Team,
    milestone: Milestone,
    escrow: Escrow,
    submission: MilestoneSubmission,
    rating: int,
    now: datetime,
    actor: uuid.UUID | None,
) -> ReleaseResult:
    """Pay out an approved milestone (D188). Must run after the caller's locks on the project,
    the milestones, the escrow and the submission. Nothing ever releases from a FROZEN escrow."""
    if escrow.status is EscrowStatus.FROZEN:
        return ReleaseResult(False, [], 0, 0, False, False)
    if escrow.status is not EscrowStatus.FUNDED:
        raise InvalidStateTransition(escrow.status.value, [], "This escrow can't be paid out.")
    shares, split_row = await splits.shares_for_release(db, team, milestone, proposed_by=actor)
    if shares is None:
        return ReleaseResult(False, [], 0, 0, False, False)
    version, values = await platform_settings.get_active(db)
    members = {
        str(m.id): m
        for m in await db.scalars(
            select(TeamMember).where(TeamMember.id.in_([uuid.UUID(k) for k in shares]))
        )
    }
    medians = await slot_medians(db, team)
    efs = await planned_ef(db, project.id)
    start = project.start_date
    finish_day = (
        (milestone.actual_finish - start).days if (milestone.actual_finish and start) else 0
    )
    on_time = policy.is_on_time(finish_day, efs.get(milestone.id, finish_day))
    lead = next((k for k, m in members.items() if m.is_lead), None)
    inputs = policy.MilestoneIn(
        amount_paisa=escrow.amount_paisa,
        milestone_share_bp=milestone.share_bp,
        rating=rating,
        revisions=milestone.revision_count,
        on_time=on_time,
        lead_id=lead,
        members=tuple(
            policy.MemberIn(
                member_id=k,
                share_bp=bp,
                price_paisa=members[k].price_paisa,
                slot_median_paisa=medians.get(str(members[k].slot_id)),
            )
            for k, bp in sorted(shares.items())
        ),
        bonus_available_paisa=await _bonus_available(db, project.id),
    )
    params = policy.PolicyParams(
        q_max=Decimal(str(values.pay.q_max)),
        theta1=Decimal(str(values.pay.theta1)),
        theta2=Decimal(str(values.pay.theta2)),
    )
    result = policy.evaluate(inputs, params)
    if milestone.fixed_gross_paisa is not None:
        result = policy.fixed_price(result)
    entries = [ledger.Entry(ledger.escrow(milestone.id), -escrow.amount_paisa)]
    entries += [
        ledger.Entry(ledger.user(members[o.member_id].developer_id), o.paid_paisa)
        for o in result.members
    ]
    entries.append(ledger.Entry(ledger.user(project.client_id), result.refund_paisa))
    release_txn = await ledger.post(
        db,
        LedgerKind.RELEASE,
        reference_type="milestone",
        reference_id=milestone.id,
        key=ledger.release_key(milestone.id, submission.round),
        entries=entries,
        at=now,
        note="Milestone payment" if actor else "Milestone payment (automatic approval)",
        acting_for=actor,
    )
    payouts: list[Payout] = []
    for o in result.members:
        member = members[o.member_id]
        reward_txn = None
        if o.reward_paisa > 0:
            reward_txn = await ledger.post(
                db,
                LedgerKind.REWARD,
                reference_type="milestone",
                reference_id=milestone.id,
                key=ledger.reward_key(milestone.id, member.id),
                entries=[
                    ledger.Entry(ledger.bonus(project.id), -o.reward_paisa),
                    ledger.Entry(ledger.user(member.developer_id), o.reward_paisa),
                ],
                at=now,
                note="Reward from the bonus pool",
                acting_for=actor,
            )
        payout = Payout(
            project_id=project.id,
            milestone_id=milestone.id,
            member_id=member.id,
            developer_id=member.developer_id,
            share_bp=o.share_bp,
            base_paisa=o.base_paisa,
            paid_paisa=o.paid_paisa,
            adjustment_paisa=o.adjustment_paisa,
            payout_case=PayoutCase(o.case),
            policy=policy.policy_record(
                o, result, rating=rating, revisions=milestone.revision_count, on_time=on_time
            ),
            settings_version=version,
            transaction_id=release_txn,
            reward_transaction_id=reward_txn,
        )
        db.add(payout)
        payouts.append(payout)
    escrow.status = (
        EscrowStatus.PARTIALLY_RELEASED if result.refund_paisa > 0 else EscrowStatus.RELEASED
    )
    escrow.released_at = now
    milestone.status = MilestoneStatus.PAID
    del split_row  # marked used by shares_for_release
    await db.flush()
    await write_audit(
        db,
        action="payout.release",
        entity_type="milestone",
        entity_id=milestone.id,
        actor_id=actor,
        actor_role="CLIENT" if actor else "SYSTEM",
        after={
            "amount_paisa": escrow.amount_paisa,
            "paid_paisa": sum(o.paid_paisa for o in result.members),
            "refund_paisa": result.refund_paisa,
            "rewards_paisa": result.rewards_paisa,
            "scaled": result.scaled,
            "settings_version": version,
        },
    )
    moved = (
        await finish_if_all_paid(db, project, now=now, actor=actor) == ProjectStatus.REVIEW_WINDOW
    )
    return ReleaseResult(
        True, payouts, result.refund_paisa, result.rewards_paisa, result.scaled, moved
    )


async def finish_if_all_paid(
    db: AsyncSession, project: Project, *, now: datetime, actor: uuid.UUID | None
) -> ProjectStatus | None:
    """§8 and D268: once every milestone is finished, the project moves on. Every milestone PAID
    or REFUNDED with at least one PAID → REVIEW_WINDOW (its review window opens, D224); every
    milestone REFUNDED → nothing was delivered, so CANCELLED with no review window, no reputation
    record and the team released (D276). The bonus pool left goes back either way (D185).
    Returns the new status, or None when the project stays as it is."""
    statuses = set(
        await db.scalars(select(Milestone.status).where(Milestone.project_id == project.id))
    )
    if (
        project.status != ProjectStatus.IN_PROGRESS
        or not statuses
        or not statuses <= FINISHED_MILESTONES
    ):
        return None
    await bonus_return(db, project, now=now, actor=actor)
    project.version += 1
    if MilestoneStatus.PAID not in statuses:
        project.status = ProjectStatus.CANCELLED
        project.cancelled_at = now
        project.cancel_reason = ALL_REFUNDED_REASON
        members, released = await reviews.release_team(db, project, TeamStatus.CANCELLED)
        await write_audit(
            db,
            action="project.cancel",
            entity_type="project",
            entity_id=project.id,
            actor_id=actor,
            actor_role="ADMIN" if actor else "SYSTEM",
            after={
                "status": "CANCELLED",
                "cause": "ALL_REFUNDED",
                "members_completed": len(members),
                "reservations_released": released,
            },
        )
        return ProjectStatus.CANCELLED
    project.status = ProjectStatus.REVIEW_WINDOW
    await write_audit(
        db,
        action="project.review_window",
        entity_type="project",
        entity_id=project.id,
        actor_id=actor,
        actor_role="CLIENT" if actor else "SYSTEM",
        after={"status": "REVIEW_WINDOW"},
    )
    # Phase 11 (D224): the review window opens in the same transaction.
    await reviews.open_window(db, project, now=now, actor=actor)
    return ProjectStatus.REVIEW_WINDOW


async def bonus_return(
    db: AsyncSession, project: Project, *, now: datetime, actor: uuid.UUID | None
) -> int:
    """§9.12.1 row 7: the pool left goes back to the client (`bonus-return:{project}`)."""
    left = await ledger.balance(db, ledger.bonus(project.id))
    if left <= 0:
        return 0
    await ledger.post(
        db,
        LedgerKind.BONUS_RETURN,
        reference_type="project",
        reference_id=project.id,
        key=ledger.bonus_return_key(project.id),
        entries=[
            ledger.Entry(ledger.bonus(project.id), -left),
            ledger.Entry(ledger.user(project.client_id), left),
        ],
        at=now,
        note="Bonus pool returned",
        acting_for=actor,
    )
    await write_audit(
        db,
        action="bonus_pool.return",
        entity_type="project",
        entity_id=project.id,
        actor_id=actor,
        actor_role="CLIENT" if actor else "SYSTEM",
        after={"amount_paisa": left},
    )
    return left


# --------------------------------------------------------------------------- for Phase 12


async def unfreeze(db: AsyncSession, escrow: Escrow) -> None:
    """FROZEN → FUNDED, before Phase 12's decision releases or refunds it."""
    if escrow.status is not EscrowStatus.FROZEN:
        raise InvalidStateTransition(escrow.status.value, [], "Only a frozen escrow unfreezes.")
    escrow.status = EscrowStatus.FUNDED
    escrow.frozen_reason = None
    await db.flush()


async def dispute_partial(
    db: AsyncSession,
    *,
    project: Project,
    milestone: Milestone,
    escrow: Escrow,
    dispute_id: uuid.UUID,
    release_bp: int,
    shares: dict[str, int],
    lead_member_id: str | None,
    now: datetime,
    actor: uuid.UUID,
) -> tuple[dict[str, int], int]:
    """§9.12.1 row 5: an admin's partial decision (the payment policy doesn't apply). Releases
    floor(A × release_bp / 10000) split by `shares` (member id → bp), refunds the rest. The escrow
    must be FUNDED (Phase 12 unfreezes it first)."""
    if escrow.status is not EscrowStatus.FUNDED:
        raise InvalidStateTransition(escrow.status.value, [], "Unfreeze the escrow first.")
    paid, refund = policy.partial_release(escrow.amount_paisa, release_bp, shares, lead_member_id)
    members = {
        str(m.id): m
        for m in await db.scalars(
            select(TeamMember).where(TeamMember.id.in_([uuid.UUID(k) for k in paid]))
        )
    }
    entries = [ledger.Entry(ledger.escrow(milestone.id), -escrow.amount_paisa)]
    entries += [
        ledger.Entry(ledger.user(members[k].developer_id), amount) for k, amount in paid.items()
    ]
    entries.append(ledger.Entry(ledger.user(project.client_id), refund))
    await ledger.post(
        db,
        LedgerKind.DISPUTE_PARTIAL,
        reference_type="dispute",
        reference_id=dispute_id,
        key=ledger.dispute_key(dispute_id),
        entries=entries,
        at=now,
        note="Dispute decision",
        acting_for=actor,
    )
    # D268: 100 % releases the escrow, 0 % refunds it; anything between is a partial release.
    if release_bp >= BASIS_POINTS:
        escrow.status = EscrowStatus.RELEASED
    elif release_bp <= 0:
        escrow.status = EscrowStatus.REFUNDED
    else:
        escrow.status = EscrowStatus.PARTIALLY_RELEASED
    escrow.released_at = now
    await db.flush()
    return paid, refund


async def refund_unstarted(
    db: AsyncSession, *, project: Project, milestone: Milestone, escrow: Escrow, now: datetime,
    actor: uuid.UUID | None,
) -> int:  # fmt: skip
    """§8 cancellation during IN_PROGRESS (Phase 12): a funded, un-started milestone's escrow goes
    back to the client (`refund:{milestone}`); the fee is not refunded."""
    if escrow.status is not EscrowStatus.FUNDED:
        raise InvalidStateTransition(escrow.status.value, [], "Only a funded escrow is refunded.")
    if milestone.status not in (MilestoneStatus.FUNDED, MilestoneStatus.PLANNED):
        raise InvalidStateTransition(milestone.status.value, [], "The milestone has started.")
    await ledger.post(
        db,
        LedgerKind.REFUND,
        reference_type="milestone",
        reference_id=milestone.id,
        key=ledger.refund_key(milestone.id),
        entries=[
            ledger.Entry(ledger.escrow(milestone.id), -escrow.amount_paisa),
            ledger.Entry(ledger.user(project.client_id), escrow.amount_paisa),
        ],
        at=now,
        note="Refund of an un-started milestone",
        acting_for=actor,
    )
    escrow.status = EscrowStatus.REFUNDED
    escrow.released_at = now
    milestone.status = MilestoneStatus.REFUNDED
    await db.flush()
    return escrow.amount_paisa


def payout_view(p: Payout) -> dict[str, Any]:
    """A payout's numbers (helper for responses and notifications)."""
    return {
        "base_paisa": p.base_paisa,
        "paid_paisa": p.paid_paisa,
        "adjustment_paisa": p.adjustment_paisa,
        "case": p.payout_case.value,
    }
