"""Hypothesis properties of the ledger (spec §16.4 Money, §9.12.1 invariants; D182, D203).

Random sequences of postings through `ledger.post` always leave the ledger with the six
invariants holding and each wallet's balance equal to the sum of the postings that were accepted:
- deposits of any size (below ৳100 or above ৳10,00,000 they are refused);
- replays of an earlier key (the same entries return the original and write nothing; other
  entries are refused);
- postings with the signs the wrong way round, and unbalanced postings (both refused).
Refused postings write nothing. Overdrafts are covered in tests/integration/test_ledger_db.py.

Modules driven: `app/services/ledger.py`, `app/services/ledger_verify.py` (the definer and the
deferred Σ = 0 trigger underneath).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.core.errors import DomainError
from app.core.money_types import LedgerKind
from app.db.context import DbContext
from app.db.session import open_session
from app.services import ledger, ledger_verify
from app.services.testing.seed import create_user
from tests.security.formation_world import _job

pytestmark = [pytest.mark.property, pytest.mark.integration]

USERS = 3
_users: list[uuid.UUID] = []

op = st.one_of(
    st.tuples(st.just("deposit"), st.integers(0, USERS - 1), st.integers(1, 5_000_000)),
    st.tuples(st.just("wrong_sign"), st.integers(0, USERS - 1), st.integers(1, 5_000_000)),
    st.tuples(st.just("replay"), st.integers(0, USERS - 1), st.integers(1, 5_000_000)),
    st.tuples(st.just("unbalanced"), st.integers(0, USERS - 1), st.integers(1, 5_000_000)),
)


async def _people() -> list[uuid.UUID]:
    if not _users:
        for _ in range(USERS):
            tag = uuid.uuid4().hex[:12]
            made = await create_user(
                get_settings(), role="CLIENT", email=f"ledger-{tag}@example.test", phone=None,
                password="A long passphrase 42!", display_name=f"Ledger {tag}", verified=True,
                with_totp=False,
            )  # fmt: skip
            _users.append(uuid.UUID(str(made["user_id"])))
    return _users


async def _post(user: uuid.UUID, amount: int, key: str, *, unbalanced: bool = False) -> bool:
    """A SYSTEM posting between EXTERNAL and the user's wallet; True when it was written."""
    entries = [
        ledger.Entry(ledger.EXTERNAL, -amount),
        ledger.Entry(ledger.user(user), amount + (1 if unbalanced else 0)),
    ]
    try:
        async with open_session(DbContext.system(), job=True) as db:
            txn = await ledger.post(
                db, LedgerKind.DEPOSIT, reference_type="user", reference_id=user, key=key,
                entries=entries, at=datetime.now(UTC),
            )  # fmt: skip
            await db.commit()
            return txn is not None
    # A refusal, at either gate: `ledger.post` checks Σ = 0 before calling the definer
    # (ValueError); the definer and the triggers refuse the rest. The session rolled back.
    except (DomainError, DBAPIError, ValueError):
        return False


async def _balance(user: uuid.UUID) -> int:
    async with open_session(DbContext.system(), job=True) as db:
        return await ledger.balance(db, ledger.user(user))


async def _run(ops: list[tuple[str, int, int]]) -> dict[str, Any]:
    users = await _people()
    before = {u: await _balance(u) for u in users}
    expected = dict(before)
    keys: list[tuple[uuid.UUID, int, str]] = []
    for name, who, amount in ops:
        user = users[who]
        if name == "deposit":
            key = f"prop:{uuid.uuid4()}"
            if await _post(user, amount, key):
                expected[user] += amount
                keys.append((user, amount, key))
        elif name == "wrong_sign":
            # A "deposit" taking money from the wallet: DEPOSIT is EXTERNAL − and USER + only.
            assert not await _post(user, -amount, f"prop:{uuid.uuid4()}")
        elif name == "replay" and keys:
            u, original, key = keys[amount % len(keys)]
            assert await _post(u, original, key)  # the same entries: the original, no new rows
            assert not await _post(u, original + 1, key)  # other entries: refused
        elif name == "unbalanced":
            assert not await _post(user, amount, f"prop:{uuid.uuid4()}", unbalanced=True)
    async with open_session(DbContext.system(), job=True) as db:
        verified = await ledger_verify.check(db)
    return {
        "ok": verified.ok,
        "expected": expected,
        "actual": {u: await _balance(u) for u in users},
    }


@settings(
    max_examples=15,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(ops=st.lists(op, min_size=1, max_size=12))
def test_random_postings_keep_every_invariant(
    migrated: str, ops: list[tuple[str, int, int]]
) -> None:
    result = _job(_run(ops))
    assert result["ok"]
    assert result["actual"] == result["expected"]
