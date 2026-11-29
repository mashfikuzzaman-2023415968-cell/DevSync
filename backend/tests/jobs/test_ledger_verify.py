"""`ledger.verify` (spec §9.12.1 invariants, §14.11; D190).

- On the shared test database (everything the other tests posted through the real services) the
  six invariants hold, and each run is recorded.
- Each invariant is broken on purpose **inside a transaction that is rolled back** (as the
  migrator, with the guards switched off where they would stop it), and the check names it.
- A problem raises one CRITICAL alert, which a second run updates instead of duplicating.
- The job entry point and the scheduler entry exist (daily, 03:30 Asia/Dhaka, 10 minutes).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import Environment
from app.core.task_queue import TASKS
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs import scheduler
from app.models.identity import Notification, User, UserRole, UserStatus
from app.models.money import PlatformAlert
from app.services import alerts, ledger_verify
from tests.helpers import stack_available
from tests.integration.test_ledger_db import funded_world

pytestmark = pytest.mark.jobs
NOW = datetime(2026, 11, 29, 21, 30, tzinfo=UTC)  # 03:30 Asia/Dhaka


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


@asynccontextmanager
async def rolled_back(migration_url: str) -> AsyncIterator[AsyncSession]:
    """The migrator in one transaction that is always rolled back: a broken row never stays."""
    engine = create_async_engine(migration_url)
    async with engine.connect() as conn:
        tx = await conn.begin()
        try:
            yield AsyncSession(bind=conn, expire_on_commit=False)
        finally:
            await tx.rollback()
    await engine.dispose()


async def test_the_shared_ledger_verifies_and_the_run_is_recorded() -> None:
    await funded_world()
    result = await ledger_verify.verify(NOW)
    assert result.ok, result.mismatches
    assert result.counts["transactions"] > 0
    assert result.counts["mismatches"] == 0
    run = await ledger_verify.latest()
    assert run is not None
    assert run["ok"]


async def _invariants(session: AsyncSession) -> set[int]:
    return {m["invariant"] for m in (await ledger_verify.check(session)).mismatches}


async def test_each_broken_invariant_is_named(migration_url: str) -> None:
    w = await funded_world()
    m2 = str(w["m2"])
    breakers: dict[int, list[str]] = {
        2: [
            "UPDATE account_balances SET balance_paisa = balance_paisa + 1 WHERE account_id = "
            "(SELECT id FROM accounts WHERE owner_type = 'ESCROW' AND milestone_id = :m)"
        ],
        # An escrow row whose G and A are a paisa off what was posted at funding.
        3: [
            "INSERT INTO escrows (project_id, milestone_id, gross_paisa, fee_paisa, amount_paisa, "
            "status, funded_at) SELECT project_id, id, 2400001, 120000, 2280001, 'FUNDED', now() "
            "FROM milestones WHERE id = :m"
        ],
        5: [
            "UPDATE account_balances SET balance_paisa = balance_paisa + 7 WHERE account_id = "
            "(SELECT id FROM accounts WHERE owner_type = 'PLATFORM')"
        ],
        6: [
            "ALTER TABLE account_balances DROP CONSTRAINT ck_account_balances_balance_nonneg",
            "UPDATE account_balances SET balance_paisa = -5 WHERE account_id = "
            "(SELECT id FROM accounts WHERE owner_type = 'USER' AND owner_id = :u)",
        ],
    }
    for invariant, statements in breakers.items():
        async with rolled_back(migration_url) as session:
            for stmt in statements:
                await session.execute(text(stmt), {"m": m2, "u": str(w["client"])})
            assert invariant in await _invariants(session), invariant
    # Invariant 1: a transaction whose entries don't sum to 0 (the deferred trigger is switched
    # off in this rolled-back transaction only).
    async with rolled_back(migration_url) as session:
        await session.execute(text("ALTER TABLE ledger_entries DISABLE TRIGGER USER"))
        await session.execute(
            text(
                "INSERT INTO ledger_entries (transaction_id, account_id, amount_paisa) "
                "SELECT t.id, e.account_id, 3 FROM ledger_transactions t JOIN ledger_entries e "
                "ON e.transaction_id = t.id WHERE t.idempotency_key = :k LIMIT 1"
            ),
            {"k": f"fund:{m2}"},
        )
        assert {1, 2} <= await _invariants(session)
    # Invariant 4: a bonus pool that doesn't add up.
    async with rolled_back(migration_url) as session:
        await session.execute(
            text(
                "UPDATE account_balances SET balance_paisa = balance_paisa - 1 WHERE account_id = "
                "(SELECT id FROM accounts WHERE owner_type = 'BONUS' AND project_id = :p)"
            ),
            {"p": str(w["pid"])},
        )
        assert 4 in await _invariants(session)
    # Nothing stayed: the real ledger still verifies.
    assert (await ledger_verify.verify(NOW)).ok


async def test_one_alert_per_problem_updated_not_duplicated(migration_url: str) -> None:
    miss: dict[str, Any] = {
        "invariant": 2,
        "entity_type": "account",
        "entity_id": str(uuid.uuid4()),
        "detail": {"balance": 1},
    }
    async with rolled_back(migration_url) as session:
        first = await ledger_verify._raise_alert(session, miss, NOW)
        await session.flush()
        again = await ledger_verify._raise_alert(session, {**miss, "detail": {"balance": 2}}, NOW)
        await session.flush()
        assert again.id == first.id
        assert again.details == {"balance": 2}
        rows = (
            await session.scalars(
                select(PlatformAlert).where(PlatformAlert.entity_id == uuid.UUID(miss["entity_id"]))
            )
        ).all()
        assert len(rows) == 1
        assert rows[0].severity.value == "CRITICAL"
        assert rows[0].type == "ledger.balance"


def test_the_job_is_registered_and_scheduled() -> None:
    spec = TASKS["ledger.verify"]
    assert (spec.path, spec.timeout, spec.retries) == (
        "app.jobs.money_jobs.ledger_verify_job",
        600,
        1,
    )
    jobs = {j.id: j for j in scheduler.build_scheduler().get_jobs()}
    trigger = str(jobs["ledger.verify"].trigger)
    assert "hour='3'" in trigger
    assert "minute='30'" in trigger


async def test_every_active_admin_is_told_once_per_call() -> None:
    """`alerts.tell_admins` (D190): one in-app PLATFORM_ALERT per active admin, linking to
    /admin; it says how many alerts are new."""
    async with open_session(DbContext.system(), job=True) as db:
        admins = set(
            await db.scalars(
                select(User.id).where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
            )
        )
    at = datetime(2026, 11, 29, 21, 31, 7, tzinfo=UTC)
    told = await alerts.tell_admins(2, at)
    assert told == len(admins)
    async with open_session(DbContext.system(), job=True) as db:
        rows = (
            await db.execute(
                select(Notification.user_id, Notification.title, Notification.link_path).where(
                    Notification.type == "PLATFORM_ALERT", Notification.created_at == at
                )
            )
        ).all()
    assert {r[0] for r in rows} == admins
    assert {(r[1], r[2]) for r in rows} == {("2 new critical platform alerts", "/admin")}
