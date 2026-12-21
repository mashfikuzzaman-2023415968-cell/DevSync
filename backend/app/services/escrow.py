"""Escrow funding, activation and the money facts of a project (spec §8 Milestone and Escrow,
§9.12.1 "Funding rule"; D184, D199, D205, D206).

- Amounts: G = floor(budget × share / 10000) from the current budget, F = floor(G × fee / 10000),
  A = G − F (D184). A funded escrow keeps the G, F and A it was funded with (D206).
- "Start project" funds every milestone without predecessors, and optionally the bonus pool
  (once, D184), in the start's own transaction (`fund_for_start`). Later milestones are funded by
  the client (`fund_milestone`), with the amount the dialog showed and an Idempotency-Key.
- Activation (§8): a milestone becomes ACTIVE when it is FUNDED and every predecessor is PAID or
  APPROVED, whichever comes last; a ready but unfunded milestone waits ("Waiting for funding").
- `project_money`: one function per fact (D199). The payment stage, the escrow amounts, released /
  committed / remaining and the bonus pool come from here for every response that shows them.

Every write runs in one SYSTEM transaction (D202) with locks in one order: project → milestones
(by id) → escrows (by milestone id) → balances (by account id, inside `post_transaction()`).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms import weeks
from app.core import idempotency
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.money import apply_basis_points, milestone_gross
from app.core.money_types import EscrowStatus, LedgerKind, PaymentStage
from app.db.context import DbContext
from app.db.session import open_session
from app.models.money import (
    Account,
    Dispute,
    Escrow,
    LedgerEntry,
    LedgerTransaction,
    MilestoneSubmission,
)
from app.models.projects import (
    Milestone,
    MilestoneDependency,
    MilestoneStatus,
    Project,
    ProjectStatus,
)
from app.schemas.money import EscrowOut
from app.services import client_trust, ledger, monitoring, platform_settings
from app.services.context import Ctx

# §8 "FUNDED → ACTIVE when all predecessors are PAID (or APPROVED)"; a milestone REFUNDED by a
# dispute decision is finished too, or its successors would wait forever (D268).
PREDECESSOR_DONE = frozenset(
    {
        MilestoneStatus.APPROVED,
        MilestoneStatus.AUTO_APPROVED,
        MilestoneStatus.PAID,
        MilestoneStatus.REFUNDED,
    }
)
FUNDABLE = frozenset({MilestoneStatus.PLANNED, MilestoneStatus.ACTIVE})  # ACTIVE: legacy (D184)
SETTLED = frozenset({EscrowStatus.RELEASED, EscrowStatus.PARTIALLY_RELEASED})


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


@dataclass(frozen=True)
class Amounts:
    gross: int  # G, what the client pays
    fee: int  # F, the platform's
    amount: int  # A, held in escrow for the team


def amounts(gross: int, fee_bp: int) -> Amounts:
    """§9.12.1's funding rule: the fee comes out of what the client pays (D184)."""
    fee = apply_basis_points(gross, fee_bp)
    return Amounts(gross, fee, gross - fee)


def gross_of(project: Project, milestones: Iterable[Milestone]) -> dict[uuid.UUID, int]:
    """What the client pays for each of the project's milestones. Every money path reads it here
    (D372, D396): all of the milestones are needed, because a change order's price is not part
    of the budget the shares were agreed on."""
    rows = list(milestones)
    extra = change_orders(rows)
    return {
        m.id: milestone_gross(project.budget_paisa, extra, m.share_bp, m.fixed_gross_paisa)
        for m in rows
    }


def change_orders(milestones: Iterable[Milestone]) -> int:
    return sum(m.fixed_gross_paisa or 0 for m in milestones)


async def base_budget(db: AsyncSession, project: Project) -> int:
    """The budget the team was formed on, without the change orders added since (D396)."""
    return project.budget_paisa - change_orders(await _milestones(db, project.id, lock=False))


def fee_of(project: Project, current_fee_bp: int) -> int:
    """The fee frozen in the project's agreement (§25.5.1); the setting before it was published
    and for projects older than agreements."""
    return current_fee_bp if project.platform_fee_bp is None else project.platform_fee_bp


def bonus_pool_amount(budget_paisa: int, pool_bp: int) -> int:
    return apply_basis_points(budget_paisa, pool_bp)


def payment_stage(escrow: Escrow | None, milestone: Milestone) -> PaymentStage:
    """The one derived stage the server sends (D199): Frozen > Refunded > Paid > In review >
    Funded > Not funded."""
    status = escrow.status if escrow is not None else EscrowStatus.UNFUNDED
    if status is EscrowStatus.FROZEN:
        return PaymentStage.FROZEN
    if status is EscrowStatus.REFUNDED or milestone.status == MilestoneStatus.REFUNDED:
        return PaymentStage.REFUNDED
    if status in SETTLED or milestone.status == MilestoneStatus.PAID:
        return PaymentStage.PAID
    if milestone.status == MilestoneStatus.SUBMITTED:
        return PaymentStage.IN_REVIEW
    if status is EscrowStatus.FUNDED:
        return PaymentStage.FUNDED
    return PaymentStage.NOT_FUNDED


def may_activate(milestone: Milestone, predecessor_statuses: Iterable[MilestoneStatus]) -> bool:
    """§8: FUNDED, and every predecessor PAID or APPROVED (D184; D118's promised tightening)."""
    return milestone.status == MilestoneStatus.FUNDED and all(
        s in PREDECESSOR_DONE for s in predecessor_statuses
    )


def is_ready(milestone: Milestone, predecessor_statuses: Iterable[MilestoneStatus]) -> bool:
    """Every predecessor done: the milestone could start now if it were funded."""
    return all(s in PREDECESSOR_DONE for s in predecessor_statuses)


# --------------------------------------------------------------------------- loading and locks


async def _milestones(db: AsyncSession, project_id: uuid.UUID, *, lock: bool) -> list[Milestone]:
    stmt = select(Milestone).where(Milestone.project_id == project_id).order_by(Milestone.id)
    return list((await db.scalars(stmt.with_for_update() if lock else stmt)).all())


async def _predecessors(db: AsyncSession, project_id: uuid.UUID) -> dict[uuid.UUID, set[uuid.UUID]]:
    rows = await db.execute(
        select(MilestoneDependency.predecessor_id, MilestoneDependency.successor_id)
        .join(Milestone, Milestone.id == MilestoneDependency.successor_id)
        .where(Milestone.project_id == project_id)
    )
    preds: dict[uuid.UUID, set[uuid.UUID]] = {}
    for pred, succ in rows:
        preds.setdefault(succ, set()).add(pred)
    return preds


async def ensure_escrows(
    db: AsyncSession, project_id: uuid.UUID, milestones: list[Milestone], *, lock: bool = True
) -> dict[uuid.UUID, Escrow]:
    """Every milestone's escrow row, created UNFUNDED where missing (D184), locked in milestone-id
    order."""
    stmt = select(Escrow).where(Escrow.project_id == project_id).order_by(Escrow.milestone_id)
    rows = {e.milestone_id: e for e in (await db.scalars(stmt.with_for_update() if lock else stmt))}
    for m in milestones:
        if m.id not in rows:
            esc = Escrow(project_id=project_id, milestone_id=m.id)
            db.add(esc)
            rows[m.id] = esc
    await db.flush()
    return rows


def _dhaka_today(now: datetime) -> date:
    return weeks.dhaka_date(now)


# --------------------------------------------------------------------------- funding


async def _fund_one(
    db: AsyncSession,
    project: Project,
    milestone: Milestone,
    escrow: Escrow,
    a: Amounts,
    *,
    now: datetime,
    actor: uuid.UUID,
    actor_role: str,
) -> None:
    """Post ESCROW_FUND (client −G, platform +F, escrow +A) and mark the escrow FUNDED with the
    amounts it keeps (D206). A share of 0 is "funded" without a posting (D184)."""
    txn = await ledger.post(
        db,
        LedgerKind.ESCROW_FUND,
        reference_type="milestone",
        reference_id=milestone.id,
        key=ledger.fund_key(milestone.id),
        entries=[
            ledger.Entry(ledger.user(project.client_id), -a.gross),
            ledger.Entry(ledger.PLATFORM, a.fee),
            ledger.Entry(ledger.escrow(milestone.id), a.amount),
        ],
        at=now,
        note="Escrow funded",
        acting_for=actor,
    )
    escrow.gross_paisa, escrow.fee_paisa, escrow.amount_paisa = a.gross, a.fee, a.amount
    escrow.status = EscrowStatus.FUNDED
    escrow.funded_at = now
    escrow.transaction_id = txn
    if milestone.status == MilestoneStatus.PLANNED:
        milestone.status = MilestoneStatus.FUNDED
    await write_audit(
        db,
        action="escrow.fund",
        entity_type="milestone",
        entity_id=milestone.id,
        actor_id=actor,
        actor_role=actor_role,
        after={
            "gross_paisa": a.gross,
            "fee_paisa": a.fee,
            "amount_paisa": a.amount,
            "milestone_status": milestone.status.value,
        },
    )


async def activate_ready(
    db: AsyncSession, project: Project, start: date, now: datetime
) -> tuple[list[Milestone], list[Milestone]]:
    """§8: FUNDED milestones whose predecessors are done become ACTIVE from `start` (Asia/Dhaka).
    Returns (activated, ready but unfunded). `ready_at` starts the client's funding time (§25.3.2,
    D401), once. Runs in the caller's transaction, after its locks."""
    milestones = await _milestones(db, project.id, lock=False)
    status = {m.id: m.status for m in milestones}
    preds = await _predecessors(db, project.id)
    activated: list[Milestone] = []
    waiting: list[Milestone] = []
    for m in sorted(milestones, key=lambda x: (x.position, x.id)):
        pred_statuses = [status[p] for p in preds.get(m.id, set())]
        if may_activate(m, pred_statuses):
            m.status = MilestoneStatus.ACTIVE
            m.actual_start = start
            activated.append(m)
        elif m.status == MilestoneStatus.PLANNED and is_ready(m, pred_statuses):
            waiting.append(m)
            m.ready_at = m.ready_at or now
    for m in activated:
        await write_audit(
            db,
            action="milestone.activate",
            entity_type="milestone",
            entity_id=m.id,
            actor_id=None,
            actor_role="SYSTEM",
            after={"actual_start": start.isoformat()},
        )
    return activated, waiting


@dataclass(frozen=True)
class StartQuote:
    lines: list[tuple[Milestone, Amounts]]
    bonus_pool_paisa: int
    fee_bp: int

    @property
    def total_without_pool(self) -> int:
        return sum(a.gross for _m, a in self.lines)

    @property
    def total_with_pool(self) -> int:
        return self.total_without_pool + self.bonus_pool_paisa


async def start_quote(db: AsyncSession, project: Project) -> StartQuote:
    """What "Start project" will charge: each first milestone's G, F, A and the bonus pool."""
    _version, values = await platform_settings.get_active(db)
    milestones = await _milestones(db, project.id, lock=False)
    preds = await _predecessors(db, project.id)
    roots = sorted((m for m in milestones if not preds.get(m.id)), key=lambda m: (m.position, m.id))
    gross = gross_of(project, milestones)
    fee_bp = fee_of(project, values.pay.platform_fee_bp)
    return StartQuote(
        lines=[(m, amounts(gross[m.id], fee_bp)) for m in roots],
        bonus_pool_paisa=bonus_pool_amount(project.budget_paisa, values.pay.bonus_pool_bp),
        fee_bp=fee_bp,
    )


def _check_amount(expected: int, current: int, what: str) -> None:
    if expected != current:
        raise DomainError(
            f"The {what} changed to {current} paisa since you looked. Check it and confirm again.",
            code=ErrorCode.AMOUNT_CHANGED,
            extra={"current_paisa": current},
        )


async def _check_wallet(db: AsyncSession, client_id: uuid.UUID, needed: int) -> None:
    have = await ledger.balance(db, ledger.user(client_id))
    if have < needed:
        raise DomainError(
            "There isn't enough money in your wallet. Add money and try again.",
            code=ErrorCode.INSUFFICIENT_FUNDS,
            extra={"needed_paisa": needed, "shortfall_paisa": needed - have},
        )


async def fund_for_start(
    db: AsyncSession,
    project: Project,
    *,
    bonus_pool: bool,
    expected_total_paisa: int,
    now: datetime,
    actor: uuid.UUID,
) -> int:
    """Inside the start's transaction (D184): check the quote and the wallet, create every
    milestone's escrow row, fund the first milestones and (optionally) the bonus pool. Returns
    the total charged. Nothing is half-applied: any refusal rolls the start back."""
    quote = await start_quote(db, project)
    total = quote.total_with_pool if bonus_pool else quote.total_without_pool
    _check_amount(expected_total_paisa, total, "total")
    await _check_wallet(db, project.client_id, total)
    milestones = await _milestones(db, project.id, lock=True)
    escrows = await ensure_escrows(db, project.id, milestones)
    for m, a in quote.lines:
        await _fund_one(db, project, m, escrows[m.id], a, now=now, actor=actor, actor_role="CLIENT")
    if bonus_pool and quote.bonus_pool_paisa > 0:
        txn = await ledger.post(
            db,
            LedgerKind.BONUS_FUND,
            reference_type="project",
            reference_id=project.id,
            key=ledger.bonus_fund_key(project.id),
            entries=[
                ledger.Entry(ledger.user(project.client_id), -quote.bonus_pool_paisa),
                ledger.Entry(ledger.bonus(project.id), quote.bonus_pool_paisa),
            ],
            at=now,
            note="Bonus pool funded at the start",
            acting_for=actor,
        )
        await write_audit(
            db,
            action="bonus_pool.fund",
            entity_type="project",
            entity_id=project.id,
            actor_id=actor,
            actor_role="CLIENT",
            after={"amount_paisa": quote.bonus_pool_paisa, "transaction_id": str(txn)},
        )
    return total


def _escrow_out(m: Milestone, esc: Escrow) -> EscrowOut:
    return EscrowOut(
        milestone_id=m.id,
        milestone_status=m.status.value,
        escrow_status=esc.status.value,
        payment_stage=payment_stage(esc, m).value,
        gross_paisa=esc.gross_paisa,
        fee_paisa=esc.fee_paisa,
        amount_paisa=esc.amount_paisa,
        funded_at=esc.funded_at,
    )


async def fund_milestone(
    ctx: Ctx, milestone_id: uuid.UUID, expected_gross_paisa: int, idempotency_key: str | None
) -> EscrowOut:
    """The client funds a milestone while the project is in progress (D184): PLANNED → FUNDED (→
    ACTIVE when its predecessors are done), or a legacy ACTIVE milestone that was never funded.
    A fresh key after a success is 409 INVALID_STATE: the escrow is no longer unfunded (D182)."""
    authorize(ctx.principal, "escrow.fund")
    key = idempotency.parse_key(idempotency_key)
    fingerprint = idempotency.request_fingerprint(
        "POST", f"/api/v1/milestones/{milestone_id}/escrow/fund",
        {"expected_gross_paisa": expected_gross_paisa},
    )  # fmt: skip
    async with _system() as db:
        stored = await idempotency.begin(
            db, user_id=ctx.uid, key=key, fingerprint=fingerprint, now=ctx.now
        )
        if stored is not None:
            await db.rollback()
            return EscrowOut.model_validate(stored.body)
        project_id = await db.scalar(
            select(Milestone.project_id).where(Milestone.id == milestone_id)
        )
        if project_id is None:
            raise NotFoundError
        project = await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
        if project is None or project.client_id != ctx.uid:
            raise NotFoundError  # another client's milestone (members are refused by the policy)
        if project.status != ProjectStatus.IN_PROGRESS:
            raise InvalidStateTransition(
                project.status.value, [], "Milestones are funded while the project is in progress."
            )
        milestones = await _milestones(db, project.id, lock=True)
        milestone = next(m for m in milestones if m.id == milestone_id)
        escrows = await ensure_escrows(db, project.id, milestones)
        esc = escrows[milestone.id]
        if esc.status is not EscrowStatus.UNFUNDED or milestone.status not in FUNDABLE:
            raise InvalidStateTransition(
                esc.status.value, [], "This milestone is already funded or past funding."
            )
        _version, values = await platform_settings.get_active(db)
        a = amounts(
            gross_of(project, milestones)[milestone.id],
            fee_of(project, values.pay.platform_fee_bp),
        )
        _check_amount(expected_gross_paisa, a.gross, "amount")
        await _check_wallet(db, project.client_id, a.gross)
        await _fund_one(
            db, project, milestone, esc, a, now=ctx.now, actor=ctx.uid, actor_role="CLIENT"
        )
        await activate_ready(db, project, _dhaka_today(ctx.now), ctx.now)
        out = _escrow_out(milestone, esc)
        await idempotency.complete(
            db, user_id=ctx.uid, key=key, status_code=200, body=out.model_dump(mode="json")
        )
        await db.commit()
    await monitoring.mark_dirty(project_id, ctx.now)  # (the rows expired with the session)
    client_trust.touch(project_id)
    return out


# --------------------------------------------------------------------------- the money facts


@dataclass
class MilestoneMoney:
    milestone: Milestone
    escrow: Escrow | None
    quote: Amounts  # what funding would charge now (used while unfunded)
    stage: PaymentStage
    waiting_for_funding: bool
    pending_submission: MilestoneSubmission | None = None


@dataclass
class ProjectMoney:
    """One project's money facts (D199): every response that shows them reads them here."""

    project: Project
    fee_bp: int
    milestones: list[MilestoneMoney]
    bonus_funded: int = 0
    bonus_rewards: int = 0
    bonus_returned: int = 0
    bonus_remaining: int = 0
    released_paisa: int = 0  # Σ member payments from escrows (D205)
    committed_paisa: int = 0  # Σ A while FUNDED or FROZEN (D205)
    client_wallet_paisa: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def next_unfunded_gross(self) -> int | None:
        """G of the earliest unfunded milestone by plan order (D205: the wallet must cover it)."""
        for mm in self.milestones:
            unfunded = mm.escrow is None or mm.escrow.status is EscrowStatus.UNFUNDED
            if unfunded and mm.milestone.status in FUNDABLE and mm.quote.gross > 0:
                return mm.quote.gross
        return None


async def _sum_kind(db: AsyncSession, account: Account | None, kind: LedgerKind, sign: int) -> int:
    if account is None:
        return 0
    amount = LedgerEntry.amount_paisa if sign > 0 else -LedgerEntry.amount_paisa
    value = await db.scalar(
        select(func.coalesce(func.sum(amount), 0))
        .select_from(LedgerEntry)
        .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
        .where(LedgerEntry.account_id == account.id, LedgerTransaction.kind == kind)
    )
    return int(value or 0)


async def project_money(db: AsyncSession, project: Project) -> ProjectMoney:
    """Read as SYSTEM after the caller was admitted (D181: escrow, fee and pool amounts are
    visible to every participant; members never read raw escrow or bonus entries)."""
    _version, values = await platform_settings.get_active(db)
    milestones = sorted(
        await _milestones(db, project.id, lock=False), key=lambda m: (m.position, m.id)
    )
    escrows = {
        e.milestone_id: e
        for e in (await db.scalars(select(Escrow).where(Escrow.project_id == project.id)))
    }
    pending = {
        s.milestone_id: s
        for s in (
            await db.scalars(
                select(MilestoneSubmission).where(
                    MilestoneSubmission.project_id == project.id,
                    MilestoneSubmission.decision == "PENDING",
                )
            )
        )
    }
    preds = await _predecessors(db, project.id)
    status = {m.id: m.status for m in milestones}
    fee_bp = fee_of(project, values.pay.platform_fee_bp)
    gross = gross_of(project, milestones)
    out = ProjectMoney(project=project, fee_bp=fee_bp, milestones=[])
    live = project.status == ProjectStatus.IN_PROGRESS
    for m in milestones:
        esc = escrows.get(m.id)
        unfunded = esc is None or esc.status is EscrowStatus.UNFUNDED
        waiting = (
            live
            and m.status == MilestoneStatus.PLANNED
            and unfunded
            and is_ready(m, [status[p] for p in preds.get(m.id, set())])
        )
        out.milestones.append(
            MilestoneMoney(
                milestone=m,
                escrow=esc,
                quote=amounts(gross[m.id], fee_bp),
                stage=payment_stage(esc, m),
                waiting_for_funding=waiting,
                pending_submission=pending.get(m.id),
            )
        )
        if esc is not None and esc.status in (EscrowStatus.FUNDED, EscrowStatus.FROZEN):
            out.committed_paisa += esc.amount_paisa
    bonus_acc = await db.scalar(
        select(Account).where(Account.owner_type == "BONUS", Account.project_id == project.id)
    )
    out.bonus_funded = await _sum_kind(db, bonus_acc, LedgerKind.BONUS_FUND, +1)
    out.bonus_rewards = await _sum_kind(db, bonus_acc, LedgerKind.REWARD, -1)
    out.bonus_returned = await _sum_kind(db, bonus_acc, LedgerKind.BONUS_RETURN, -1)
    out.bonus_remaining = await ledger.balance(db, ledger.bonus(project.id))
    out.released_paisa = int(
        await db.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount_paisa), 0))
            .select_from(LedgerEntry)
            .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
            .join(Account, Account.id == LedgerEntry.account_id)
            # A RELEASE references its milestone; a DISPUTE_PARTIAL references the dispute, whose
            # milestone is the one paid (D268: without this no dispute payment was ever counted).
            .outerjoin(
                Dispute,
                and_(
                    LedgerTransaction.reference_type == "dispute",
                    Dispute.id == LedgerTransaction.reference_id,
                ),
            )
            .join(
                Milestone,
                Milestone.id
                == case(
                    (LedgerTransaction.reference_type == "dispute", Dispute.milestone_id),
                    else_=LedgerTransaction.reference_id,
                ),
            )
            .where(
                Milestone.project_id == project.id,
                LedgerTransaction.kind.in_([LedgerKind.RELEASE, LedgerKind.DISPUTE_PARTIAL]),
                Account.owner_type == "USER",
                Account.owner_id != project.client_id,
            )
        )
        or 0
    )
    out.client_wallet_paisa = await ledger.balance(db, ledger.user(project.client_id))
    return out


async def project_money_as_system(project_id: uuid.UUID) -> ProjectMoney | None:
    """`project_money` in its own SYSTEM session (callers already admitted the user)."""
    async with _system() as db:
        project = await db.get(Project, project_id)
        if project is None:
            return None
        return await project_money(db, project)
