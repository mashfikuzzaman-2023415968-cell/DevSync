"""`ledger.verify`: the six reconciliation invariants of spec §9.12.1 over the whole ledger, every
night (D190; §14.11 "recomputes balances from entries and raises a CRITICAL platform alert").

1. every transaction's entries sum to 0 (and it has at least two);
2. every account balance equals the sum of its entries;
3. per milestone: G = fee + member payments + client refunds + escrow remaining (and the escrow
   row's G, F, A match what was posted at funding);
4. per bonus pool: funded = rewards + returned + remaining;
5. the platform-wide sum of all balances is 0;
6. no balance but EXTERNAL's is negative.

Each run is recorded in `ledger_verify_runs` (counts and mismatches; the gate and `make
ledger-report` read the latest). Each problem raises one CRITICAL `platform_alerts` row: an OPEN
alert for the same invariant and entity is updated, not duplicated; only an admin resolves it
(Phase 12). Admins are told in-app. Read-only on the ledger; SYSTEM.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money_types import AlertSeverity, AlertStatus
from app.db.context import DbContext
from app.db.session import open_session
from app.models.money import LedgerVerifyRun, PlatformAlert

# One alert type per invariant; the CHECK allows letters, "_" and "." only.
ALERT_TYPES = {
    1: "ledger.unbalanced",
    2: "ledger.balance",
    3: "ledger.escrow",
    4: "ledger.bonus_pool",
    5: "ledger.platform_sum",
    6: "ledger.negative",
}

# Read-only reconciliation queries over the ledger (fixed SQL, no user input). Raw SQL is the
# clearest form for these GROUP BY / HAVING checks; they run as SYSTEM (`devsync_worker`).
UNBALANCED = text(  # forbidden-ok: fixed reconciliation query, no input
    "SELECT transaction_id::text, sum(amount_paisa), count(*) FROM ledger_entries "
    "GROUP BY transaction_id HAVING sum(amount_paisa) <> 0 OR count(*) < 2"
)
BALANCE_MISMATCH = text(  # forbidden-ok: fixed reconciliation query, no input
    "SELECT b.account_id::text, b.balance_paisa, coalesce(x.s, 0) FROM account_balances b "
    "LEFT JOIN (SELECT account_id, sum(amount_paisa) AS s FROM ledger_entries "
    "GROUP BY account_id) x "
    "ON x.account_id = b.account_id WHERE b.balance_paisa <> coalesce(x.s, 0)"
)
TOTAL = text(  # forbidden-ok: fixed reconciliation query, no input
    "SELECT coalesce(sum(balance_paisa), 0) FROM account_balances"
)
NEGATIVE = text(  # forbidden-ok: fixed reconciliation query, no input
    "SELECT a.id::text, a.owner_type::text, b.balance_paisa FROM account_balances b "
    "JOIN accounts a ON a.id = b.account_id "
    "WHERE a.owner_type <> 'EXTERNAL' AND b.balance_paisa < 0"
)
# Per escrow: what was posted for it, split by who received it. A dispute's postings reference the
# dispute; their milestone comes from the disputes table.
ESCROW_FLOWS = text(  # forbidden-ok: fixed reconciliation query, no input
    """
    WITH refs AS (
      SELECT t.id, t.kind,
             CASE WHEN t.reference_type = 'dispute' THEN d.milestone_id ELSE t.reference_id END
               AS milestone_id
        FROM ledger_transactions t LEFT JOIN disputes d ON d.id = t.reference_id
       WHERE t.kind IN ('ESCROW_FUND', 'RELEASE', 'REFUND', 'DISPUTE_PARTIAL')
    )
    SELECT e.milestone_id::text, e.gross_paisa, e.fee_paisa, e.amount_paisa, e.status::text,
      coalesce(sum(CASE WHEN r.kind = 'ESCROW_FUND' AND a.owner_type = 'USER'
                        THEN -le.amount_paisa END), 0) AS gross_posted,
      coalesce(sum(CASE WHEN r.kind = 'ESCROW_FUND' AND a.owner_type = 'PLATFORM'
                        THEN le.amount_paisa END), 0) AS fee_posted,
      coalesce(sum(CASE WHEN r.kind IN ('RELEASE', 'DISPUTE_PARTIAL') AND a.owner_type = 'USER'
                         AND a.owner_id <> p.client_id THEN le.amount_paisa END), 0) AS paid,
      coalesce(sum(CASE WHEN r.kind IN ('RELEASE', 'DISPUTE_PARTIAL', 'REFUND')
                         AND a.owner_type = 'USER' AND a.owner_id = p.client_id
                        THEN le.amount_paisa END), 0) AS refunded,
      coalesce((SELECT b.balance_paisa FROM accounts ea JOIN account_balances b
                 ON b.account_id = ea.id
                 WHERE ea.owner_type = 'ESCROW' AND ea.milestone_id = e.milestone_id), 0)
        AS remaining
      FROM escrows e
      JOIN projects p ON p.id = e.project_id
      LEFT JOIN refs r ON r.milestone_id = e.milestone_id
      LEFT JOIN ledger_entries le ON le.transaction_id = r.id
      LEFT JOIN accounts a ON a.id = le.account_id
     GROUP BY e.milestone_id, e.gross_paisa, e.fee_paisa, e.amount_paisa, e.status
    """
)
POOL_FLOWS = text(  # forbidden-ok: fixed reconciliation query, no input
    """
    SELECT a.project_id::text, b.balance_paisa,
      coalesce(sum(CASE WHEN t.kind = 'BONUS_FUND' THEN le.amount_paisa END), 0) AS funded,
      coalesce(sum(CASE WHEN t.kind = 'REWARD' THEN -le.amount_paisa END), 0) AS rewards,
      coalesce(sum(CASE WHEN t.kind = 'BONUS_RETURN' THEN -le.amount_paisa END), 0) AS returned
      FROM accounts a
      JOIN account_balances b ON b.account_id = a.id
      LEFT JOIN ledger_entries le ON le.account_id = a.id
      LEFT JOIN ledger_transactions t ON t.id = le.transaction_id
     WHERE a.owner_type = 'BONUS'
     GROUP BY a.project_id, b.balance_paisa
    """
)
COUNTS = text(  # forbidden-ok: fixed reconciliation query, no input
    "SELECT (SELECT count(*) FROM ledger_transactions), (SELECT count(*) FROM ledger_entries), "
    "(SELECT count(*) FROM accounts), (SELECT count(*) FROM escrows), "
    "(SELECT count(*) FROM accounts WHERE owner_type = 'BONUS')"
)


@dataclass
class VerifyResult:
    ok: bool
    counts: dict[str, int]
    mismatches: list[dict[str, Any]] = field(default_factory=list)
    run_id: uuid.UUID | None = None


def _miss(invariant: int, entity_type: str, entity_id: str | None, **detail: Any) -> dict[str, Any]:
    return {"invariant": invariant, "entity_type": entity_type, "entity_id": entity_id,
            "detail": detail}  # fmt: skip


async def check(db: AsyncSession) -> VerifyResult:
    """The six invariants (pure reads)."""
    mismatches: list[dict[str, Any]] = []
    for txn, total, n in (await db.execute(UNBALANCED)).all():
        mismatches.append(_miss(1, "ledger_transaction", txn, sum=int(total), entries=int(n)))
    for acc, balance, entries in (await db.execute(BALANCE_MISMATCH)).all():
        mismatches.append(_miss(2, "account", acc, balance=int(balance), entries=int(entries)))
    for row in (await db.execute(ESCROW_FLOWS)).all():
        mid, gross, fee, amount, status, g_posted, f_posted, paid, refunded, remaining = row
        if status == "UNFUNDED":
            continue
        if (int(g_posted), int(f_posted)) != (int(gross), int(fee)) or int(gross) != int(fee) + int(
            amount
        ):
            mismatches.append(_miss(3, "milestone", mid, escrow=[int(gross), int(fee), int(amount)],
                                    posted=[int(g_posted), int(f_posted)]))  # fmt: skip
        elif int(gross) != int(fee) + int(paid) + int(refunded) + int(remaining):
            mismatches.append(_miss(3, "milestone", mid, gross=int(gross), fee=int(fee),
                                    paid=int(paid), refunded=int(refunded),
                                    remaining=int(remaining)))  # fmt: skip
    for project, balance, funded, rewards, returned in (await db.execute(POOL_FLOWS)).all():
        if int(funded) != int(rewards) + int(returned) + int(balance):
            mismatches.append(_miss(4, "project", project, funded=int(funded),
                                    rewards=int(rewards), returned=int(returned),
                                    remaining=int(balance)))  # fmt: skip
    total = int((await db.execute(TOTAL)).scalar_one())
    if total != 0:
        mismatches.append(_miss(5, "ledger", None, total=total))
    for acc, owner, balance in (await db.execute(NEGATIVE)).all():
        mismatches.append(_miss(6, "account", acc, owner_type=owner, balance=int(balance)))
    txns, entries, accounts, escrows, pools = (await db.execute(COUNTS)).one()
    counts = {
        "transactions": int(txns),
        "entries": int(entries),
        "accounts": int(accounts),
        "escrows": int(escrows),
        "bonus_pools": int(pools),
        "mismatches": len(mismatches),
    }
    return VerifyResult(ok=not mismatches, counts=counts, mismatches=mismatches)


async def _raise_alert(db: AsyncSession, miss: dict[str, Any], now: datetime) -> PlatformAlert:
    """One OPEN alert per (invariant, entity): updated on later runs, never duplicated (D190)."""
    entity_id = uuid.UUID(miss["entity_id"]) if miss["entity_id"] else None
    alert_type = ALERT_TYPES[miss["invariant"]]
    existing = await db.scalar(
        select(PlatformAlert)
        .where(
            PlatformAlert.type == alert_type,
            PlatformAlert.entity_type == miss["entity_type"],
            PlatformAlert.entity_id.is_(None) if entity_id is None
            else PlatformAlert.entity_id == entity_id,
            PlatformAlert.status == AlertStatus.OPEN,
        )
        .with_for_update()
    )  # fmt: skip
    if existing is not None:
        existing.details = miss["detail"]
        existing.last_seen_at = now
        return existing
    alert = PlatformAlert(
        type=alert_type,
        severity=AlertSeverity.CRITICAL,
        entity_type=miss["entity_type"],
        entity_id=entity_id,
        message=f"Ledger invariant {miss['invariant']} failed ({miss['entity_type']}).",
        details=miss["detail"],
        last_seen_at=now,
    )
    db.add(alert)
    return alert


async def verify(now: datetime) -> VerifyResult:
    """Run the check, record it, and raise or refresh one alert per problem."""
    async with open_session(DbContext.system(), job=True) as db:
        result = await check(db)
        run = LedgerVerifyRun(
            at=now, ok=result.ok, counts=result.counts, mismatches=result.mismatches[:200]
        )
        db.add(run)
        new_alerts: list[PlatformAlert] = []
        for miss in result.mismatches:
            alert = await _raise_alert(db, miss, now)
            if alert.id is None:
                new_alerts.append(alert)
        await db.flush()
        result.run_id = run.id
        await db.commit()
    if new_alerts:
        from app.services import alerts  # noqa: PLC0415 - notifications arrive with item 10

        await alerts.tell_admins(len(new_alerts), now)
    return result


async def latest() -> dict[str, Any] | None:
    """The last run's result as plain values (the gate and the report read it)."""
    async with open_session(DbContext.system(), job=True) as db:
        row = await db.scalar(
            select(LedgerVerifyRun).order_by(LedgerVerifyRun.at.desc(), LedgerVerifyRun.id.desc())
        )
        if row is None:
            return None
        return {"at": row.at, "ok": row.ok, "counts": row.counts, "mismatches": row.mismatches}
