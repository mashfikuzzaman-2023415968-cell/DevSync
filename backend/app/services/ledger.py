"""The ledger service: the only caller of `post_transaction()` (spec §9.12.1, §14.11, §14.15;
D182, D202, D203).

The services decide *whether* money moves (authorization, state, amounts, locks); this module
turns that into one balanced posting:

- entries name accounts by owner (`user`, `escrow`, `bonus`, `PLATFORM`, `EXTERNAL`) and the
  database function resolves them (D203);
- an entry of 0 is never written; a posting left with fewer than two non-zero entries isn't
  posted and the caller is told so (`None`) to record why (D182);
- the idempotency keys are exactly §9.12.1's (`fund:{milestone}`, `release:{milestone}:r{n}`, …);
- the database's refusals become domain errors: an overdraft is `INSUFFICIENT_FUNDS`, a full
  wallet `DEPOSIT_LIMIT`, a key reused for other entries `IDEMPOTENCY_CONFLICT`; a broken rule is
  a programming error and surfaces as a 500 (the services must never ask for one).

No float and no `math` here (`check_forbidden`): every amount is an integer number of paisa.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, cast, func, literal, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError, ErrorCode
from app.core.money_types import AccountOwnerType, LedgerKind
from app.models.money import Account, AccountBalance

# SQLSTATEs post_transaction() and the balance CHECK raise (migration 0017).
CHECK_VIOLATION = "23514"
UNIQUE_VIOLATION = "23505"
WALLET_FULL = "DS001"
DEADLOCK = "40P01"
SERIALIZATION_FAILURE = "40001"


@dataclass(frozen=True)
class Acct:
    """An account named by its owner, as `post_transaction()` expects (D203)."""

    type: AccountOwnerType
    user_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None

    def as_json(self) -> dict[str, str]:
        out = {"type": self.type.value}
        if self.user_id is not None:
            out["user_id"] = str(self.user_id)
        if self.project_id is not None:
            out["project_id"] = str(self.project_id)
        if self.milestone_id is not None:
            out["milestone_id"] = str(self.milestone_id)
        return out


def user(user_id: uuid.UUID) -> Acct:
    return Acct(AccountOwnerType.USER, user_id=user_id)


def escrow(milestone_id: uuid.UUID) -> Acct:
    return Acct(AccountOwnerType.ESCROW, milestone_id=milestone_id)


def bonus(project_id: uuid.UUID) -> Acct:
    return Acct(AccountOwnerType.BONUS, project_id=project_id)


PLATFORM = Acct(AccountOwnerType.PLATFORM)
EXTERNAL = Acct(AccountOwnerType.EXTERNAL)


@dataclass(frozen=True)
class Entry:
    account: Acct
    amount_paisa: int


# --------------------------------------------------------------------------- keys (§9.12.1)


def deposit_key(user_id: uuid.UUID, request_key: str) -> str:
    return f"deposit:{user_id}:{request_key}"


def fund_key(milestone_id: uuid.UUID) -> str:
    return f"fund:{milestone_id}"


def bonus_fund_key(project_id: uuid.UUID) -> str:
    return f"bonus-fund:{project_id}"


def release_key(milestone_id: uuid.UUID, round_: int) -> str:
    return f"release:{milestone_id}:r{round_}"


def reward_key(milestone_id: uuid.UUID, member_id: uuid.UUID) -> str:
    return f"reward:{milestone_id}:{member_id}"


def bonus_return_key(project_id: uuid.UUID) -> str:
    return f"bonus-return:{project_id}"


def dispute_key(dispute_id: uuid.UUID) -> str:
    return f"dispute:{dispute_id}"


def refund_key(milestone_id: uuid.UUID) -> str:
    return f"refund:{milestone_id}"


# --------------------------------------------------------------------------- posting


def _sqlstate(exc: DBAPIError) -> str | None:
    """The PostgreSQL error code behind a SQLAlchemy error (asyncpg or psycopg)."""
    for err in (exc.orig, getattr(exc.orig, "__cause__", None)):
        for attr in ("sqlstate", "pgcode"):
            code = getattr(err, attr, None)
            if isinstance(code, str):
                return code
    return None


async def post(
    db: AsyncSession,
    kind: LedgerKind,
    *,
    reference_type: str,
    reference_id: uuid.UUID | None,
    key: str,
    entries: list[Entry],
    at: datetime,
    note: str = "",
    acting_for: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """Post one balanced transaction; returns its id (the original one for a repeated key with
    the same entries), or None when fewer than two non-zero entries remain (nothing to post)."""
    kept = [e for e in entries if e.amount_paisa != 0]
    if len(kept) < 2:  # noqa: PLR2004 - a transaction moves money between two accounts at least
        return None
    if sum(e.amount_paisa for e in kept) != 0:
        raise ValueError("a posting must balance")  # a service bug, never the user's
    payload: list[dict[str, Any]] = [
        {"account": e.account.as_json(), "amount_paisa": e.amount_paisa} for e in kept
    ]
    call = func.post_transaction(
        kind.value,
        reference_type,
        cast(literal(reference_id, PG_UUID(as_uuid=True)), PG_UUID(as_uuid=True)),
        key,
        cast(literal(json.dumps(payload)), JSONB),
        note,
        cast(literal(acting_for, PG_UUID(as_uuid=True)), PG_UUID(as_uuid=True)),
        cast(literal(at, DateTime(timezone=True)), DateTime(timezone=True)),
    )
    try:
        # A savepoint, so a refusal leaves the caller's transaction usable for its error path.
        async with db.begin_nested():
            value = await db.scalar(select(call))
            if value is None:  # the definer always returns an id or raises
                raise RuntimeError("post_transaction returned nothing")
            txn = uuid.UUID(str(value))
    except DBAPIError as exc:
        code = _sqlstate(exc)
        if code == CHECK_VIOLATION and "balance_nonneg" in str(exc):
            raise DomainError(
                "There isn't enough money in the wallet for this.",
                code=ErrorCode.INSUFFICIENT_FUNDS,
            ) from exc
        if code == WALLET_FULL:
            raise DomainError(
                "Your wallet can't hold more than ৳20,00,00,000.", code=ErrorCode.DEPOSIT_LIMIT
            ) from exc
        if code == UNIQUE_VIOLATION:
            raise DomainError(
                "This payment was already made with other amounts.",
                code=ErrorCode.IDEMPOTENCY_CONFLICT,
            ) from exc
        if code in (DEADLOCK, SERIALIZATION_FAILURE):
            # D221: PostgreSQL aborted this transaction to break a lock cycle with another money
            # write. Everything rolls back (the idempotency reservation too), so a retry with the
            # same key is safe.
            raise DomainError(
                "Another payment was being made at the same moment. Nothing was charged; "
                "please try again.",
                code=ErrorCode.DEPENDENCY_UNAVAILABLE,
            ) from exc
        raise
    return txn


# --------------------------------------------------------------------------- balances


async def balance(db: AsyncSession, account: Acct) -> int:
    """An account's balance as the session may see it (0 when it doesn't exist yet)."""
    cond: Any
    if account.type is AccountOwnerType.USER:
        cond = Account.owner_id == account.user_id
    elif account.type is AccountOwnerType.ESCROW:
        cond = Account.milestone_id == account.milestone_id
    elif account.type is AccountOwnerType.BONUS:
        cond = Account.project_id == account.project_id
    else:
        cond = Account.owner_type == account.type
    value = await db.scalar(
        select(AccountBalance.balance_paisa)
        .join(Account, Account.id == AccountBalance.account_id)
        .where(Account.owner_type == account.type, cond)
    )
    return int(value or 0)


async def lock_advisory(db: AsyncSession, name: str) -> None:
    """A transaction-scoped advisory lock (released at commit or rollback)."""
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(name, 0))))
