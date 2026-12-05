"""Payments for admins (spec §9.12.1, §13.5 screen 51, §14.11; D190, D279).

Read as SYSTEM: totals by account type (a balanced ledger sums to zero across them) and by
transaction kind; ledger search (kind, reference, a user's account, Asia/Dhaka days; newest
first); one transaction's entries with who or what each account is; a user's wallet (support
view: balance and the latest 50 lines); the latest nightly `ledger.verify` and "Run now", which
queues the same job.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, select

from app.core import task_queue
from app.core.authz import authorize
from app.core.clock import dhaka_day_start
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.money_types import AccountOwnerType, LedgerKind
from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User
from app.models.money import Account, LedgerEntry, LedgerTransaction, LedgerVerifyRun
from app.models.projects import Milestone, Project
from app.schemas.admin_payments import (
    AdminWallet,
    AdminWalletLine,
    KindTotal,
    LedgerLine,
    LedgerPage,
    LedgerTxn,
    LedgerTxnDetail,
    PaymentsSummary,
    VerifyQueued,
    VerifyRun,
)
from app.services.context import Ctx

PAGE = 25
WALLET_LINES = 50


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _credits() -> Any:
    return func.coalesce(func.sum(case((LedgerEntry.amount_paisa > 0,
                                        LedgerEntry.amount_paisa), else_=0)), 0)  # fmt: skip


async def _latest(db: Any) -> VerifyRun | None:
    run = await db.scalar(select(LedgerVerifyRun).order_by(LedgerVerifyRun.at.desc()).limit(1))
    if run is None:
        return None
    return VerifyRun(at=run.at, ok=run.ok, counts=dict(run.counts),
                     mismatches=len(run.mismatches or []))  # fmt: skip


async def summary(ctx: Ctx) -> PaymentsSummary:
    """`GET /admin/payments/summary`."""
    authorize(ctx.principal, "admin.payments.read")
    async with _system() as db:
        balances = dict((await db.execute(
            select(Account.owner_type, func.coalesce(func.sum(LedgerEntry.amount_paisa), 0))
            .join(LedgerEntry, LedgerEntry.account_id == Account.id)
            .group_by(Account.owner_type))).tuples().all())  # fmt: skip
        per_txn = (
            select(LedgerTransaction.kind.label("kind"), _credits().label("volume"))
            .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
            .group_by(LedgerTransaction.id, LedgerTransaction.kind)
        ).subquery()
        kinds = (await db.execute(
            select(per_txn.c.kind, func.count(), func.coalesce(func.sum(per_txn.c.volume), 0))
            .group_by(per_txn.c.kind).order_by(per_txn.c.kind))).all()  # fmt: skip
        return PaymentsSummary(
            balances={t.value: int(balances.get(t, 0)) for t in AccountOwnerType},
            by_kind=[KindTotal(kind=k.value, transactions=int(n), volume_paisa=int(v))
                     for k, n, v in kinds],
            latest_verify=await _latest(db),
        )  # fmt: skip


def _cursor(at: datetime, tid: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(json.dumps([at.isoformat(), str(tid)]).encode()).decode()


def _decode(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        at, tid = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(at), uuid.UUID(str(tid))
    except (ValueError, TypeError, binascii.Error) as exc:
        raise DomainError("That page link is invalid.", code=ErrorCode.BAD_REQUEST,
                          fields={"cursor": "Invalid"}) from exc  # fmt: skip


async def transactions(
    ctx: Ctx, *, kind: str | None = None, reference_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None, date_from: date | None = None,
    date_to: date | None = None, cursor: str | None = None,
) -> LedgerPage:  # fmt: skip
    """`GET /admin/ledger/transactions`: newest first, 25 a page."""
    authorize(ctx.principal, "admin.payments.read")
    async with _system() as db:
        volume = select(_credits()).where(
            LedgerEntry.transaction_id == LedgerTransaction.id).scalar_subquery()  # fmt: skip
        q = select(LedgerTransaction, volume)
        if kind:
            q = q.where(LedgerTransaction.kind == LedgerKind(kind))
        if reference_id:
            q = q.where(LedgerTransaction.reference_id == reference_id)
        if user_id:
            mine = (
                select(LedgerEntry.transaction_id)
                .join(Account, Account.id == LedgerEntry.account_id)
                .where(Account.owner_type == AccountOwnerType.USER, Account.owner_id == user_id)
            )
            q = q.where(LedgerTransaction.id.in_(mine))
        if date_from:
            q = q.where(LedgerTransaction.at >= dhaka_day_start(date_from))
        if date_to:
            q = q.where(LedgerTransaction.at < dhaka_day_start(date_to + timedelta(days=1)))
        if cursor:
            at, tid = _decode(cursor)
            t = LedgerTransaction
            q = q.where((t.at < at) | ((t.at == at) & (t.id < tid)))
        q = q.order_by(LedgerTransaction.at.desc(), LedgerTransaction.id.desc()).limit(PAGE + 1)
        rows = list((await db.execute(q)).all())
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        items = [_txn(t, int(v or 0)) for t, v in rows]
        last = rows[-1][0] if rows else None
        cursor_out = _cursor(last.at, last.id) if more and last else None
        return LedgerPage(items=items, next_cursor=cursor_out)


def _txn(t: LedgerTransaction, volume: int) -> LedgerTxn:
    return LedgerTxn(id=t.id, kind=t.kind.value, reference_type=t.reference_type,
                     reference_id=t.reference_id, note=t.note, at=t.at,
                     volume_paisa=volume)  # fmt: skip


async def transaction(ctx: Ctx, txn_id: uuid.UUID) -> LedgerTxnDetail:
    """`GET /admin/ledger/transactions/{id}`: its entries and whose accounts they are."""
    authorize(ctx.principal, "admin.payments.read")
    async with _system() as db:
        t = await db.get(LedgerTransaction, txn_id)
        if t is None:
            raise NotFoundError
        rows = (await db.execute(
            select(LedgerEntry.amount_paisa, Account, User.display_name, Project.title,
                   Milestone.name)
            .join(Account, Account.id == LedgerEntry.account_id)
            .outerjoin(User, User.id == Account.owner_id)
            .outerjoin(Project, Project.id == Account.project_id)
            .outerjoin(Milestone, Milestone.id == Account.milestone_id)
            .where(LedgerEntry.transaction_id == txn_id)
            .order_by(LedgerEntry.amount_paisa))).all()  # fmt: skip
        lines = [
            LedgerLine(account_type=a.owner_type.value,
                       label=_label(a.owner_type, name, title, milestone),
                       user_id=a.owner_id, project_id=a.project_id, milestone_id=a.milestone_id,
                       amount_paisa=int(amount))
            for amount, a, name, title, milestone in rows
        ]  # fmt: skip
        volume = sum(x.amount_paisa for x in lines if x.amount_paisa > 0)
        return LedgerTxnDetail(transaction=_txn(t, volume), entries=lines,
                               balanced=sum(x.amount_paisa for x in lines) == 0)  # fmt: skip


def _label(kind: AccountOwnerType, name: str | None, title: str | None,
           milestone: str | None) -> str:  # fmt: skip
    if kind is AccountOwnerType.USER:
        return f"Wallet of {name or 'a deleted user'}"
    if kind is AccountOwnerType.ESCROW:
        return f"Escrow of “{milestone or 'a milestone'}”"
    if kind is AccountOwnerType.BONUS:
        return f"Bonus pool of “{title or 'a project'}”"
    if kind is AccountOwnerType.PLATFORM:
        return "Platform (fees)"
    return "Outside DevSync (deposits)"


async def wallet(ctx: Ctx, user_id: uuid.UUID) -> AdminWallet:
    """`GET /admin/users/{id}/wallet`: the support view of one wallet."""
    authorize(ctx.principal, "admin.payments.read")
    async with _system() as db:
        user = await db.get(User, user_id)
        if user is None:
            raise NotFoundError
        acct = select(Account.id).where(Account.owner_type == AccountOwnerType.USER,
                                        Account.owner_id == user_id)  # fmt: skip
        balance = int(await db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_paisa), 0))
                                      .where(LedgerEntry.account_id.in_(acct))) or 0)  # fmt: skip
        rows = (await db.execute(
            select(LedgerTransaction, LedgerEntry.amount_paisa)
            .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
            .where(LedgerEntry.account_id.in_(acct))
            .order_by(LedgerTransaction.at.desc()).limit(WALLET_LINES))).all()  # fmt: skip
        lines = [
            AdminWalletLine(
                transaction_id=t.id, kind=t.kind.value, note=t.note, at=t.at, amount_paisa=int(a)
            )
            for t, a in rows
        ]
        return AdminWallet(
            user_id=user_id, name=user.display_name, balance_paisa=balance, lines=lines
        )


async def latest_verify(ctx: Ctx) -> VerifyRun | None:
    """`GET /admin/ledger/verify`: the latest run, or null before the first."""
    authorize(ctx.principal, "admin.payments.read")
    async with _system() as db:
        return await _latest(db)


def run_verify(ctx: Ctx) -> VerifyQueued:
    """`POST /admin/ledger/verify`: queue the nightly check now."""
    authorize(ctx.principal, "admin.payments.verify")
    task_queue.enqueue("ledger.verify")
    return VerifyQueued(queued=True)
