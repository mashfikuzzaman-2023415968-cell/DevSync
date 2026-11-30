"""The simulated wallet (spec §0.2 rule 17, §10.2 Money; D181, D183, D202, D207).

- `get_wallet`: your balance; clients and developers have one, admins don't (404).
- `list_transactions`: your own entries only, newest first, in a total order (at, id) (D140),
  with the project and milestone they belong to (names read as SYSTEM, for your entries only).
- `deposit`: clients add simulated money. It runs in the client's own web session, so
  `post_transaction()`'s web branch checks "DEPOSIT, own account" itself (D202). The request's
  `Idempotency-Key` is reserved and completed in the same transaction as the posting; under a
  per-user advisory lock it counts today's deposits (Asia/Dhaka, at most 20) and checks the
  wallet ceiling (D207). Every deposit is audited. No real money moves.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from datetime import datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select

from app.algorithms import weeks
from app.core import idempotency
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.money_types import DEPOSITS_PER_DAY, WALLET_MAX_PAISA, LedgerKind
from app.db.context import DbContext
from app.db.session import open_session
from app.models.money import Account, LedgerEntry, LedgerTransaction
from app.models.projects import Milestone, Project
from app.schemas.common import Page
from app.schemas.money import Wallet, WalletLine
from app.services import ledger
from app.services.context import Ctx

DEPOSIT_PATH = "/api/v1/wallet/deposit"


def _check_has_wallet(ctx: Ctx) -> None:
    if ctx.principal.role == "ADMIN":
        raise NotFoundError  # admins have no wallet (D183); support views come with Phase 12


async def _wallet(ctx: Ctx) -> Wallet:
    bal = await ledger.balance(ctx.db, ledger.user(ctx.uid))
    return Wallet(
        balance_paisa=bal,
        can_deposit=ctx.principal.role == "CLIENT" and ctx.principal.status == "ACTIVE",
    )


async def get_wallet(ctx: Ctx) -> Wallet:
    """Your balance (D183)."""
    _check_has_wallet(ctx)
    return await _wallet(ctx)


def _cursor(at: datetime, kind: LedgerKind, entry_id: uuid.UUID) -> str:
    payload = json.dumps([at.isoformat(), kind.value, str(entry_id)])
    return base64.urlsafe_b64encode(payload.encode()).decode()


def _decode(cursor: str) -> tuple[datetime, LedgerKind, uuid.UUID]:
    try:
        at, kind, eid = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(at), LedgerKind(kind), uuid.UUID(str(eid))
    except (ValueError, TypeError, binascii.Error) as exc:
        raise DomainError(
            "That page link is invalid.", code=ErrorCode.BAD_REQUEST, fields={"cursor": "Invalid"}
        ) from exc


Names = tuple[dict[uuid.UUID, tuple[uuid.UUID, str]], dict[uuid.UUID, tuple[str, uuid.UUID]]]


async def _names(refs: list[tuple[str, uuid.UUID | None]]) -> Names:
    """Milestone → (project, name) and project → (title, client) for the caller's own entries.
    Read as SYSTEM: a former member keeps seeing what their money was for (D181)."""
    milestone_ids = {rid for rt, rid in refs if rt == "milestone" and rid is not None}
    project_ids = {rid for rt, rid in refs if rt == "project" and rid is not None}
    milestones: dict[uuid.UUID, tuple[uuid.UUID, str]] = {}
    projects: dict[uuid.UUID, tuple[str, uuid.UUID]] = {}
    if not milestone_ids and not project_ids:
        return milestones, projects
    async with open_session(DbContext.system(), job=True) as db:
        if milestone_ids:
            rows = await db.execute(
                select(Milestone.id, Milestone.project_id, Milestone.name)
                .where(Milestone.id.in_(milestone_ids))
            )  # fmt: skip
            for mid, pid, name in rows:
                milestones[mid] = (pid, name)
                project_ids.add(pid)
        if project_ids:
            rows2 = await db.execute(
                select(Project.id, Project.title, Project.client_id).where(
                    Project.id.in_(project_ids)
                )
            )
            for pid, title, client in rows2:
                projects[pid] = (title, client)
    return milestones, projects


async def list_transactions(ctx: Ctx, *, cursor: str | None, limit: int) -> Page[WalletLine]:
    """Your own wallet entries, newest first. Total order: time, then the ledger kind (the enum's
    own order), then the entry id (D140, D222). Several postings of one database transaction
    (the start funds the first milestones and the bonus pool together) share one `at`; sorting
    them by a random id would swap them from run to run."""
    _check_has_wallet(ctx)
    stmt = (
        select(LedgerEntry, LedgerTransaction)
        .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
        .join(Account, Account.id == LedgerEntry.account_id)
        .where(Account.owner_type == "USER", Account.owner_id == ctx.uid)
        .order_by(LedgerTransaction.at.desc(), LedgerTransaction.kind.desc(), LedgerEntry.id.desc())
        .limit(limit + 1)
    )
    if cursor is not None:
        at, kind, eid = _decode(cursor)
        stmt = stmt.where(
            (LedgerTransaction.at < at)
            | ((LedgerTransaction.at == at) & (LedgerTransaction.kind < kind))
            | (
                (LedgerTransaction.at == at)
                & (LedgerTransaction.kind == kind)
                & (LedgerEntry.id < eid)
            )
        )
    rows = [(e, t) for e, t in (await ctx.db.execute(stmt)).all()]
    more = len(rows) > limit
    rows = rows[:limit]
    milestones, projects = await _names([(t.reference_type, t.reference_id) for _e, t in rows])
    items: list[WalletLine] = []
    for entry, txn in rows:
        project_id: uuid.UUID | None = None
        milestone_id: uuid.UUID | None = None
        milestone_name: str | None = None
        if txn.reference_type == "milestone" and txn.reference_id in milestones:
            project_id, milestone_name = milestones[txn.reference_id]
            milestone_id = txn.reference_id
        elif txn.reference_type == "project":
            project_id = txn.reference_id
        title, client = projects.get(project_id, (None, None)) if project_id else (None, None)
        items.append(
            WalletLine(
                id=entry.id,
                kind=txn.kind.value,
                amount_paisa=entry.amount_paisa,
                is_refund=txn.kind == LedgerKind.RELEASE and client == ctx.uid,
                project_id=project_id,
                project_title=title,
                milestone_id=milestone_id,
                milestone_name=milestone_name,
                at=txn.at,
            )
        )
    next_cursor = (
        _cursor(rows[-1][1].at, rows[-1][1].kind, rows[-1][0].id) if more and rows else None
    )
    return Page[WalletLine](items=items, next_cursor=next_cursor)


def _dhaka_day_start(now: datetime) -> datetime:
    """Midnight of today in Asia/Dhaka, as an aware datetime (UTC+6, no DST)."""
    day = weeks.dhaka_date(now)
    return datetime.combine(day, time(0), tzinfo=weeks.DHAKA)


async def deposit(ctx: Ctx, amount_paisa: int, idempotency_key: str | None) -> tuple[int, Wallet]:
    """Add simulated money (clients only). Returns (status, wallet): 201 on the first request,
    the stored status and body for a repeat of the same request (§10.1)."""
    authorize(ctx.principal, "wallet.deposit")
    key = idempotency.parse_key(idempotency_key)
    body: dict[str, Any] = {"amount_paisa": amount_paisa}
    stored = await idempotency.begin(
        ctx.db,
        user_id=ctx.uid,
        key=key,
        fingerprint=idempotency.request_fingerprint("POST", DEPOSIT_PATH, body),
        now=ctx.now,
    )
    if stored is not None:
        await ctx.db.rollback()
        return stored.status_code, Wallet.model_validate(stored.body)
    await ledger.lock_advisory(ctx.db, f"deposit:{ctx.uid}")
    since = _dhaka_day_start(ctx.now)
    today = await ctx.db.scalar(
        select(func.count())
        .select_from(LedgerTransaction)
        .where(
            LedgerTransaction.kind == LedgerKind.DEPOSIT,
            LedgerTransaction.created_by == ctx.uid,
            LedgerTransaction.at >= since,
        )
    )
    if (today or 0) >= DEPOSITS_PER_DAY:
        retry = int((since + timedelta(days=1) - ctx.now).total_seconds()) + 1
        raise DomainError(
            f"You can add money {DEPOSITS_PER_DAY} times a day. Try again tomorrow.",
            code=ErrorCode.DEPOSIT_LIMIT,
            extra={"retry_after_seconds": retry},
        )
    current = await ledger.balance(ctx.db, ledger.user(ctx.uid))
    if current + amount_paisa > WALLET_MAX_PAISA:
        raise DomainError(
            "Your wallet can't hold more than ৳20,00,00,000.",
            code=ErrorCode.DEPOSIT_LIMIT,
            extra={"room_paisa": max(0, WALLET_MAX_PAISA - current)},
        )
    txn = await ledger.post(
        ctx.db,
        LedgerKind.DEPOSIT,
        reference_type="user",
        reference_id=ctx.uid,
        key=ledger.deposit_key(ctx.uid, key),
        entries=[
            ledger.Entry(ledger.EXTERNAL, -amount_paisa),
            ledger.Entry(ledger.user(ctx.uid), amount_paisa),
        ],
        at=ctx.now,
        note="Simulated deposit",
    )
    await write_audit(
        ctx.db,
        action="wallet.deposit",
        entity_type="ledger_transaction",
        entity_id=txn,
        actor_id=ctx.uid,
        actor_role=ctx.principal.role,
        after={"amount_paisa": amount_paisa, "balance_paisa": current + amount_paisa},
    )
    wallet = Wallet(balance_paisa=current + amount_paisa, can_deposit=True)
    await idempotency.complete(
        ctx.db, user_id=ctx.uid, key=key, status_code=201, body=wallet.model_dump(mode="json")
    )
    await ctx.db.commit()
    return 201, wallet
