"""The app's database connections through a real PgBouncer in transaction mode (D451, D468, D469).

The test stack's pooler gives `devsync_app` only 3 server connections (`PGB_POOL_APP=3`), so 50
concurrent transactions here really share connections: what one transaction sets must never be
seen by another, the roles' timeouts must apply although PgBouncer ignores the startup
parameters, and asyncpg's prepared statements must keep working.
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import ROLE_JOB_STATEMENT_TIMEOUT_MS, ROLE_STATEMENT_TIMEOUT_MS
from app.db.session import make_engine
from tests.helpers import stack_available

pytestmark = [pytest.mark.integration, pytest.mark.pooler]

CONCURRENT = 50
# Client connections an API worker keeps open (DB_POOL_SIZE + DB_MAX_OVERFLOW = 15); opened
# before the run, as in the app, so the test measures sharing, not connection set-up.
CLIENTS = 12


def _url(name: str) -> str:
    url = os.environ.get(name, "")
    if not url:
        # The test stack always sets it (docker-compose.test.yml); a silent skip would hide a
        # pooler that was never tested.
        pytest.fail(f"{name} is not set: run the pooler tests in the test stack")
    return url


@pytest.fixture
def _stack(migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")


async def _engine(name: str, timeout_ms: int, label: str = "web") -> AsyncEngine:
    return make_engine(_url(name), timeout_ms, CLIENTS, 0, pooled=True, label=label)


async def _warm(engine: AsyncEngine) -> None:
    """Open every client connection once, one after another."""
    conns = [await engine.connect() for _ in range(CLIENTS)]
    for conn in conns:
        await conn.close()


@pytest.mark.usefixtures("_stack")
async def test_role_timeouts_apply_behind_the_pooler() -> None:
    app = await _engine("POOLER_DATABASE_URL", ROLE_STATEMENT_TIMEOUT_MS)
    worker = await _engine("POOLER_WORKER_DATABASE_URL", ROLE_JOB_STATEMENT_TIMEOUT_MS, "job")
    try:
        async with app.connect() as conn:
            assert (await conn.execute(text("show statement_timeout"))).scalar() == "5s"
            assert (await conn.execute(text("show lock_timeout"))).scalar() == "3s"
            idle = await conn.execute(text("show idle_in_transaction_session_timeout"))
            assert idle.scalar() == "10s"
            assert (await conn.execute(text("select current_user"))).scalar() == "devsync_app"
        async with worker.connect() as conn:
            assert (await conn.execute(text("show statement_timeout"))).scalar() == "30s"
            assert (await conn.execute(text("select current_user"))).scalar() == "devsync_worker"
    finally:
        await app.dispose()
        await worker.dispose()


@pytest.mark.usefixtures("_stack")
async def test_a_slow_statement_is_cut_by_the_role_timeout() -> None:
    app = await _engine("POOLER_DATABASE_URL", ROLE_STATEMENT_TIMEOUT_MS)
    try:
        async with app.connect() as conn:
            with pytest.raises(sa_exc.DBAPIError) as caught:
                await conn.execute(text("select pg_sleep(6)"))
            assert "statement timeout" in str(caught.value.orig)
        # The server connection went back to the pool clean and still works.
        async with app.connect() as conn:
            assert (await conn.execute(text("select 1"))).scalar() == 1
    finally:
        await app.dispose()


@pytest.mark.usefixtures("_stack")
async def test_transaction_context_never_leaks_between_clients() -> None:
    app = await _engine("POOLER_DATABASE_URL", ROLE_STATEMENT_TIMEOUT_MS)
    seen: dict[uuid.UUID, tuple[str | None, str]] = {}
    await _warm(app)

    async def one(user: uuid.UUID) -> None:
        async with app.connect() as conn:
            async with conn.begin():
                await conn.execute(
                    text(
                        "select set_config('app.user_id', :u, true),"
                        " set_config('app.role', 'CLIENT', true)"
                    ),
                    {"u": str(user)},
                )
                await asyncio.sleep(0.02)  # let other clients run on the shared server connections
                row = (await conn.execute(text("select app_uid()::text, app_role()"))).one()
                seen[user] = (row[0], row[1])
            async with conn.begin():
                fresh = (await conn.execute(text("select app_uid(), app_role()"))).one()
                assert fresh[0] is None
                assert fresh[1] == "GUEST"

    users = [uuid.uuid4() for _ in range(CONCURRENT)]
    try:
        await asyncio.gather(*(one(u) for u in users))
    finally:
        await app.dispose()
    assert seen == {u: (str(u), "CLIENT") for u in users}


@pytest.mark.usefixtures("_stack")
async def test_prepared_statements_survive_shared_server_connections() -> None:
    app = await _engine("POOLER_DATABASE_URL", ROLE_STATEMENT_TIMEOUT_MS)

    async def one(n: int) -> int:
        total = 0
        async with app.connect() as conn:
            for i in range(5):  # the same statement again: asyncpg reuses its prepared statement
                total += (
                    await conn.execute(
                        text("select cast(:a as integer) + cast(:b as integer)"), {"a": n, "b": i}
                    )
                ).scalar_one()
                await conn.commit()
        return total

    await _warm(app)
    try:
        results = await asyncio.gather(*(one(n) for n in range(CONCURRENT)))
    finally:
        await app.dispose()
    assert results == [5 * n + 10 for n in range(CONCURRENT)]


@pytest.mark.usefixtures("_stack")
async def test_an_error_rolls_back_and_the_next_transaction_is_clean() -> None:
    app = await _engine("POOLER_DATABASE_URL", ROLE_STATEMENT_TIMEOUT_MS)
    try:
        async with app.connect() as conn:
            failing = await conn.begin()
            await conn.execute(text("select set_config('app.role', 'ADMIN', true)"))
            with pytest.raises(sa_exc.DBAPIError):
                await conn.execute(text("select 1/0"))
            await failing.rollback()
            async with conn.begin():
                assert (await conn.execute(text("select app_role()"))).scalar() == "GUEST"
    finally:
        await app.dispose()
