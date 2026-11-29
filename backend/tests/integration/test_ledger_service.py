"""`app/services/ledger.py`, the only caller of `post_transaction()` (D182, D202, D203): §9.12.1's
keys, zero entries dropped (and nothing posted when fewer than two remain), an unbalanced request
refused before the database, the database's refusals turned into domain errors (an overdraft is
INSUFFICIENT_FUNDS, a full wallet DEPOSIT_LIMIT, a key reused for other entries
IDEMPOTENCY_CONFLICT, a broken rule a plain database error), the caller's transaction still
usable after a refusal (savepoint), and balances for every kind of account."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import DBAPIError

from app.core.config import Environment
from app.core.errors import DomainError, ErrorCode
from app.core.money_types import LedgerKind
from app.services import ledger
from tests.helpers import stack_available
from tests.integration.test_ledger_db import funded_world, money_world, system
from tests.integration.test_rls_bids import make_user

pytestmark = pytest.mark.integration
NOW = datetime(2026, 11, 29, 6, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def test_the_keys_are_exactly_those_of_9_12_1() -> None:
    m, p, u, d = (uuid.UUID(int=i) for i in (1, 2, 3, 4))
    assert ledger.fund_key(m) == f"fund:{m}"
    assert ledger.release_key(m, 2) == f"release:{m}:r2"
    assert ledger.reward_key(m, u) == f"reward:{m}:{u}"
    assert ledger.bonus_fund_key(p) == f"bonus-fund:{p}"
    assert ledger.bonus_return_key(p) == f"bonus-return:{p}"
    assert ledger.dispute_key(d) == f"dispute:{d}"
    assert ledger.refund_key(m) == f"refund:{m}"
    assert ledger.deposit_key(u, "k") == f"deposit:{u}:k"


def test_accounts_name_their_owner() -> None:
    m, p, u = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    assert ledger.user(u).as_json() == {"type": "USER", "user_id": str(u)}
    assert ledger.escrow(m).as_json() == {"type": "ESCROW", "milestone_id": str(m)}
    assert ledger.bonus(p).as_json() == {"type": "BONUS", "project_id": str(p)}
    assert ledger.PLATFORM.as_json() == {"type": "PLATFORM"}
    assert ledger.EXTERNAL.as_json() == {"type": "EXTERNAL"}


async def test_post_and_balances_for_every_kind_of_account() -> None:
    w = await funded_world()
    async with system() as db:
        txn = await ledger.post(
            db,
            LedgerKind.RELEASE,
            reference_type="milestone",
            reference_id=w["m2"],
            key=ledger.release_key(w["m2"], 1),
            entries=[
                ledger.Entry(ledger.escrow(w["m2"]), -2_280_000),
                ledger.Entry(ledger.user(w["dev_a"]), 1_368_000),
                ledger.Entry(ledger.user(w["dev_b"]), 912_000),
                ledger.Entry(ledger.user(w["client"]), 0),  # dropped, never written
            ],
            at=NOW,
            acting_for=w["client"],
            note="test release",
        )
        await db.commit()
        assert txn is not None
        assert await ledger.balance(db, ledger.escrow(w["m2"])) == 0
        assert await ledger.balance(db, ledger.user(w["dev_a"])) == 1_368_000
        assert await ledger.balance(db, ledger.bonus(w["pid"])) == 1_200_000
        assert await ledger.balance(db, ledger.PLATFORM) > 0
        assert await ledger.balance(db, ledger.EXTERNAL) < 0
        assert await ledger.balance(db, ledger.user(uuid.uuid4())) == 0  # no account yet
        again = await ledger.post(
            db,
            LedgerKind.RELEASE,
            reference_type="milestone",
            reference_id=w["m2"],
            key=ledger.release_key(w["m2"], 1),
            entries=[
                ledger.Entry(ledger.escrow(w["m2"]), -2_280_000),
                ledger.Entry(ledger.user(w["dev_a"]), 1_368_000),
                ledger.Entry(ledger.user(w["dev_b"]), 912_000),
            ],
            at=NOW,
        )
        assert again == txn  # §9.12.1 row 6


async def test_fewer_than_two_non_zero_entries_post_nothing() -> None:
    w = await money_world()
    async with system() as db:
        nothing = await ledger.post(
            db,
            LedgerKind.RELEASE,
            reference_type="milestone",
            reference_id=w["m2"],
            key=ledger.release_key(w["m2"], 1),
            entries=[
                ledger.Entry(ledger.escrow(w["m2"]), 0),
                ledger.Entry(ledger.user(w["dev_a"]), 0),
            ],
            at=NOW,
        )
        assert nothing is None
        with pytest.raises(ValueError, match="balance"):
            await ledger.post(
                db,
                LedgerKind.REFUND,
                reference_type="milestone",
                reference_id=w["m2"],
                key=ledger.refund_key(w["m2"]),
                entries=[
                    ledger.Entry(ledger.escrow(w["m2"]), -5),
                    ledger.Entry(ledger.user(w["client"]), 4),
                ],
                at=NOW,
            )


async def test_refusals_become_domain_errors_and_keep_the_transaction_usable() -> None:
    w = await money_world()
    async with system() as db:
        await ledger.post(
            db,
            LedgerKind.DEPOSIT,
            reference_type="user",
            reference_id=w["client"],
            key=ledger.deposit_key(w["client"], "a"),
            entries=[
                ledger.Entry(ledger.EXTERNAL, -10_000),
                ledger.Entry(ledger.user(w["client"]), 10_000),
            ],
            at=NOW,
        )
        with pytest.raises(DomainError) as overdraft:
            await ledger.post(
                db,
                LedgerKind.ESCROW_FUND,
                reference_type="milestone",
                reference_id=w["m2"],
                key=ledger.fund_key(w["m2"]),
                entries=[
                    ledger.Entry(ledger.user(w["client"]), -2_400_000),
                    ledger.Entry(ledger.PLATFORM, 120_000),
                    ledger.Entry(ledger.escrow(w["m2"]), 2_280_000),
                ],
                at=NOW,
            )
        assert overdraft.value.code is ErrorCode.INSUFFICIENT_FUNDS
        # The savepoint kept the deposit: the transaction is still usable.
        assert await ledger.balance(db, ledger.user(w["client"])) == 10_000
        with pytest.raises(DomainError) as reused:
            await ledger.post(
                db,
                LedgerKind.DEPOSIT,
                reference_type="user",
                reference_id=w["client"],
                key=ledger.deposit_key(w["client"], "a"),
                entries=[
                    ledger.Entry(ledger.EXTERNAL, -20_000),
                    ledger.Entry(ledger.user(w["client"]), 20_000),
                ],
                at=NOW,
            )
        assert reused.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
        with pytest.raises(DBAPIError, match="breaks the rules"):
            await ledger.post(
                db,
                LedgerKind.REWARD,
                reference_type="milestone",
                reference_id=w["m2"],
                key=ledger.reward_key(w["m2"], w["member_a"]),
                entries=[
                    ledger.Entry(ledger.PLATFORM, -5),
                    ledger.Entry(ledger.user(w["dev_a"]), 5),
                ],
                at=NOW,
            )
        await db.commit()
    async with system() as db:
        assert await ledger.balance(db, ledger.user(w["client"])) == 10_000


async def test_a_full_wallet_is_a_deposit_limit() -> None:
    client = await make_user("CLIENT")
    async with system() as db:
        for i in range(200):
            await ledger.post(
                db,
                LedgerKind.DEPOSIT,
                reference_type="user",
                reference_id=client,
                key=ledger.deposit_key(client, str(i)),
                entries=[
                    ledger.Entry(ledger.EXTERNAL, -100_000_000),
                    ledger.Entry(ledger.user(client), 100_000_000),
                ],
                at=NOW,
            )
        with pytest.raises(DomainError) as full:
            await ledger.post(
                db,
                LedgerKind.DEPOSIT,
                reference_type="user",
                reference_id=client,
                key=ledger.deposit_key(client, "one-more"),
                entries=[
                    ledger.Entry(ledger.EXTERNAL, -10_000),
                    ledger.Entry(ledger.user(client), 10_000),
                ],
                at=NOW,
            )
        assert full.value.code is ErrorCode.DEPOSIT_LIMIT
        await db.rollback()  # leave the shared test database as it was


async def test_advisory_locks_are_taken_and_released_with_the_transaction() -> None:
    async with system() as db:
        await ledger.lock_advisory(db, "deposit:test")
        await db.commit()
    async with system() as db:  # free again after the commit
        await ledger.lock_advisory(db, "deposit:test")
        await db.rollback()
