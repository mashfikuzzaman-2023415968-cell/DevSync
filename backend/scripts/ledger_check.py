"""`scripts/ledger_check.py`: the Phase 10 gate's money check (spec §17 Phase 10, §9.12.1; D190).

Independent of `ledger.verify` (which reconciles accounts and entries), this reconciles each
funded milestone from the business rows and the ledger together:

    the client paid G = platform fee + member payments + client refunds + escrow remaining

where G and the fee are the escrow's ESCROW_FUND posting, the member payments are the `payouts`
rows (each matching its RELEASE entry to the paisa) plus the members' shares of a dispute decision
(its DISPUTE_PARTIAL entries to users other than the client: `payouts.dispute_partial` pays them
from escrow without a payout row, and `ledger.verify` counts them as paid too; D222), the refunds
are the client's entries in the milestone's RELEASE / REFUND / DISPUTE_PARTIAL postings, and the
remaining is the escrow account's balance. Rewards are checked separately: each payout's reward
equals its REWARD entry. Then the totals over all milestones. It also runs `ledger.verify`'s six
invariants read-only (no run row, no alert). It fails when anything differs, and when no milestone
was ever paid (a gate that checks nothing proves nothing). Read-only, as SYSTEM.

    python scripts/ledger_check.py
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import format_taka
from app.core.money_types import EscrowStatus, LedgerKind
from app.db.context import DbContext
from app.db.session import open_session
from app.models.money import (
    Account,
    Dispute,
    Escrow,
    LedgerEntry,
    LedgerTransaction,
    Payout,
)
from app.models.projects import Project
from app.services import ledger, ledger_verify

PAID = frozenset({EscrowStatus.RELEASED, EscrowStatus.PARTIALLY_RELEASED})
NOTHING_PAID = "no milestone was ever paid: the check would prove nothing"
OUT_OF_ESCROW = (LedgerKind.RELEASE, LedgerKind.REFUND, LedgerKind.DISPUTE_PARTIAL)
# (milestone or reference, kind, owner type, owner, transaction, amount)
Posting = tuple[uuid.UUID | None, LedgerKind, str, uuid.UUID | None, uuid.UUID, int]


@dataclass
class Totals:
    gross: int = 0
    fee: int = 0
    paid: int = 0
    refunded: int = 0
    remaining: int = 0
    milestones: int = 0
    paid_milestones: int = 0
    problems: list[str] = field(default_factory=list)
    verify: dict[str, int] = field(default_factory=dict)


async def _entries(
    db: AsyncSession, kinds: tuple[LedgerKind, ...], refs: list[uuid.UUID]
) -> list[Posting]:
    """(reference, kind, owner type, owner id, transaction id, amount) for postings on `refs`."""
    if not refs:
        return []
    rows = await db.execute(
        select(
            LedgerTransaction.reference_id,
            LedgerTransaction.kind,
            Account.owner_type,
            Account.owner_id,
            LedgerTransaction.id,
            LedgerEntry.amount_paisa,
        )
        .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
        .join(Account, Account.id == LedgerEntry.account_id)
        .where(LedgerTransaction.kind.in_(kinds), LedgerTransaction.reference_id.in_(refs))
    )
    return [
        (ref, kind, str(owner_type), owner, txn, int(amount))
        for ref, kind, owner_type, owner, txn, amount in rows.all()
    ]


async def _posted(db: AsyncSession, mids: list[uuid.UUID]) -> list[Posting]:
    """The milestones' escrow postings; a dispute decision's (it references the dispute) is
    counted on the dispute's milestone."""
    disputes: dict[uuid.UUID, uuid.UUID | None] = dict(
        (await db.execute(
            select(Dispute.id, Dispute.milestone_id).where(Dispute.milestone_id.in_(mids))
        )).all()
    )  # fmt: skip
    rows = await _entries(db, (LedgerKind.ESCROW_FUND, *OUT_OF_ESCROW), [*mids, *disputes])
    return [
        (disputes.get(ref, ref) if ref is not None else None, kind, ot, owner, txn, amount)
        for ref, kind, ot, owner, txn, amount in rows
    ]


def dispute_shares(rows: list[Posting], client: uuid.UUID | None) -> int:
    """What a dispute decision paid the members: DISPUTE_PARTIAL entries to any user but the
    client (the client's share is a refund). They have no `payouts` row (D222)."""
    return sum(
        a for _r, k, ot, o, _t, a in rows
        if k == LedgerKind.DISPUTE_PARTIAL and ot == "USER" and o != client
    )  # fmt: skip


def _sum(rows: list[Posting], kinds: tuple[LedgerKind, ...], owner_type: str,
         owner: uuid.UUID | None = None) -> int:  # fmt: skip
    return sum(
        a for _r, k, ot, o, _t, a in rows
        if k in kinds and ot == owner_type and (owner is None or o == owner)
    )  # fmt: skip


async def _check_payouts(
    db: AsyncSession, name: str, payouts: list[Payout], posted: list[Posting], t: Totals
) -> None:
    """Each payment equals its RELEASE entry; each reward its REWARD entry."""
    released: dict[tuple[uuid.UUID | None, uuid.UUID | None], int] = defaultdict(int)
    for _r, kind, owner_type, owner, txn, amount in posted:
        if kind in OUT_OF_ESCROW and owner_type == "USER":
            released[(txn, owner)] += amount
    # A reward posting references its milestone, like the release (one per rewarded member).
    milestones = sorted({p.milestone_id for p in payouts}, key=str)
    rewards: dict[tuple[uuid.UUID | None, uuid.UUID | None], int] = {}
    for _r, _k, ot, owner, txn, amount in await _entries(db, (LedgerKind.REWARD,), milestones):
        if ot == "USER":
            rewards[(txn, owner)] = amount
    for p in payouts:
        if p.paid_paisa and released.get((p.transaction_id, p.developer_id)) != p.paid_paisa:
            t.problems.append(f"{name}: payout {p.id} of {p.paid_paisa} isn't its RELEASE entry")
        reward = max(p.adjustment_paisa, 0)
        if reward and rewards.get((p.reward_transaction_id, p.developer_id)) != reward:
            t.problems.append(f"{name}: reward {reward} of payout {p.id} isn't its REWARD entry")


async def check() -> Totals:
    t = Totals()
    async with open_session(DbContext.system(), job=True) as db:
        escrows = list(
            await db.scalars(select(Escrow).where(Escrow.status != EscrowStatus.UNFUNDED))
        )
        clients: dict[uuid.UUID, uuid.UUID] = dict(
            (await db.execute(select(Project.id, Project.client_id))).all()
        )
        mids = [e.milestone_id for e in escrows]
        posted = await _posted(db, mids)
        by_milestone: dict[uuid.UUID, list[Payout]] = defaultdict(list)
        for p in await db.scalars(select(Payout).where(Payout.milestone_id.in_(mids))):
            by_milestone[p.milestone_id].append(p)
        for e in escrows:
            name = str(e.milestone_id)
            mine = [x for x in posted if x[0] == e.milestone_id]
            gross = -_sum(mine, (LedgerKind.ESCROW_FUND,), "USER")
            fee = _sum(mine, (LedgerKind.ESCROW_FUND,), "PLATFORM")
            refunded = _sum(mine, OUT_OF_ESCROW, "USER", clients.get(e.project_id))
            paid = sum(p.paid_paisa for p in by_milestone[e.milestone_id]) + dispute_shares(
                mine, clients.get(e.project_id)
            )
            remaining = await ledger.balance(db, ledger.escrow(e.milestone_id))
            if (gross, fee) != (e.gross_paisa, e.fee_paisa):
                t.problems.append(f"{name}: escrow row G/F {e.gross_paisa}/{e.fee_paisa} "
                                  f"but posted {gross}/{fee}")  # fmt: skip
            if gross != fee + paid + refunded + remaining:
                t.problems.append(f"{name}: client paid {gross} ≠ fee {fee} + payments {paid} + "
                                  f"refunds {refunded} + escrow left {remaining}")  # fmt: skip
            await _check_payouts(db, name, by_milestone[e.milestone_id], mine, t)
            t.milestones += 1
            t.paid_milestones += e.status in PAID
            t.gross += gross
            t.fee += fee
            t.paid += paid
            t.refunded += refunded
            t.remaining += remaining
    if t.gross != t.fee + t.paid + t.refunded + t.remaining:
        t.problems.append("the totals don't reconcile")
    if t.paid_milestones == 0:
        t.problems.append(NOTHING_PAID)
    async with open_session(DbContext.system(), job=True) as db:
        verified = await ledger_verify.check(db)
    t.verify = verified.counts
    t.problems.extend(
        f"ledger.verify invariant {m['invariant']}: {m['entity_type']} {m['entity_id']}"
        for m in verified.mismatches
    )
    return t


def main() -> int:
    t = asyncio.run(check())
    print(
        f"ledger_check: {t.milestones} funded milestones, {t.paid_milestones} paid; clients paid "
        f"{format_taka(t.gross)} = fees {format_taka(t.fee)} + payments {format_taka(t.paid)} + "
        f"refunds {format_taka(t.refunded)} + in escrow {format_taka(t.remaining)}"
    )
    print(f"ledger_check: ledger.verify {t.verify}")
    for problem in t.problems[:50]:
        print(f"ledger_check: FAIL {problem}")
    print(f"ledger_check: {'PASS' if not t.problems else 'FAIL'}")
    return 0 if not t.problems else 1


if __name__ == "__main__":
    sys.exit(main())
