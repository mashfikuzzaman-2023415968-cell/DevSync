"""Async engine and per-request session dependency (spec §5.2, §15.3).

The app connects as `devsync_app` (DML only); jobs use `devsync_worker` with a
longer statement timeout. Every connection sets `statement_timeout`,
`lock_timeout` and `idle_in_transaction_session_timeout` so a slow query can
never hold resources indefinitely.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import event
from sqlalchemy import exc as sa_exc
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool

from app.core import cache_tracking, metrics
from app.core.config import Environment, get_settings
from app.db.context import CONTEXT_KEY, DbContext, RlsSession

cache_tracking.install()  # shared caches are bumped after every commit that wrote their tables

LOCK_TIMEOUT_MS = 3000
IDLE_IN_TX_TIMEOUT_MS = 10000


class _MeteredPool(AsyncAdaptedQueuePool):
    """Counts the waits for a connection that hit `pool_timeout` (D458)."""

    engine_label = "web"

    def _do_get(self) -> Any:
        try:
            return super()._do_get()
        except sa_exc.TimeoutError:
            metrics.record_pool_timeout(self.engine_label)
            raise


class _WebPool(_MeteredPool):
    engine_label = "web"


class _JobPool(_MeteredPool):
    engine_label = "job"


def _meter(engine: AsyncEngine, label: str) -> None:
    """Connections in use and overflow, per process (added up across processes on scrape)."""

    def checked_out(_dbapi: Any, _record: Any, _proxy: Any) -> None:
        metrics.pool_checked_out(label, 1)
        pool = engine.sync_engine.pool
        if isinstance(pool, AsyncAdaptedQueuePool):
            metrics.pool_overflow(label, pool.overflow())

    def checked_in(_dbapi: Any, _record: Any) -> None:
        metrics.pool_checked_out(label, -1)

    event.listen(engine.sync_engine, "checkout", checked_out)
    event.listen(engine.sync_engine, "checkin", checked_in)


def make_engine(
    url: str,
    statement_timeout_ms: int,
    pool_size: int,
    max_overflow: int,
    *,
    pooled: bool = False,
    label: str = "web",
) -> AsyncEngine:
    """Create an asyncpg engine whose connections carry the §15.3 server-side timeouts.

    In the test environment connections are pooled only for an event loop an app's lifespan
    registered (`pool_this_loop`): tests run many short-lived event loops, and an asyncpg
    connection cannot move between loops.
    """
    pooling: dict[str, Any] = (
        {"poolclass": NullPool}
        if get_settings().DEVSYNC_ENV is Environment.TEST and not pooled
        else {
            "poolclass": _JobPool if label == "job" else _WebPool,
            "pool_size": pool_size,
            "max_overflow": max_overflow,
            "pool_pre_ping": True,
            "pool_timeout": 3,
        }
    )
    engine = create_async_engine(
        url,
        **pooling,
        connect_args={
            "timeout": 3,
            "command_timeout": max(1, statement_timeout_ms // 1000 + 1),
            "server_settings": {
                "statement_timeout": str(statement_timeout_ms),
                "lock_timeout": str(LOCK_TIMEOUT_MS),
                "idle_in_transaction_session_timeout": str(IDLE_IN_TX_TIMEOUT_MS),
                "application_name": "devsync",
            },
        },
    )
    if pooling.get("poolclass") is not NullPool:
        _meter(engine, label)
    return engine


# Engines and session factories: one shared set, plus (tests only) one set per registered loop.
_shared: dict[str, Any] = {}
_per_loop: dict[asyncio.AbstractEventLoop, dict[str, Any]] = {}


def _cache() -> dict[str, Any]:
    try:
        return _per_loop.get(asyncio.get_running_loop(), _shared)
    except RuntimeError:  # no running loop
        return _shared


def _cached(key: str, build: Callable[[bool], Any]) -> Any:
    cache = _cache()
    if key not in cache:
        cache[key] = build(cache is not _shared)
    return cache[key]


def pool_this_loop() -> None:
    """Test environment: give the running loop (an app's lifespan) its own pooled engines,
    so each test client reuses connections instead of a new login per session (D307)."""
    if get_settings().DEVSYNC_ENV is Environment.TEST:
        _per_loop.setdefault(asyncio.get_running_loop(), {})


def get_engine() -> AsyncEngine:
    """Engine for web requests (`devsync_app`)."""
    s = get_settings()
    engine: AsyncEngine = _cached("web", lambda pooled: make_engine(
        s.DATABASE_URL, s.DB_STATEMENT_TIMEOUT_MS, s.DB_POOL_SIZE, s.DB_MAX_OVERFLOW,
        pooled=pooled))  # fmt: skip
    return engine


def get_job_engine() -> AsyncEngine:
    """Engine for background jobs (`devsync_worker`, 30 s statement timeout)."""
    s = get_settings()
    url = s.WORKER_DATABASE_URL or s.DATABASE_URL
    engine: AsyncEngine = _cached("job", lambda pooled: make_engine(
        url, s.DB_JOB_STATEMENT_TIMEOUT_MS, 5, 2, pooled=pooled, label="job"))  # fmt: skip
    return engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Session factory bound to the web engine; sessions apply the RLS context per transaction."""
    maker: async_sessionmaker[AsyncSession] = _cached("web_maker", lambda _: async_sessionmaker(
        get_engine(), expire_on_commit=False, sync_session_class=RlsSession))  # fmt: skip
    return maker


def get_job_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Session factory for background jobs (`devsync_worker`)."""
    maker: async_sessionmaker[AsyncSession] = _cached("job_maker", lambda _: async_sessionmaker(
        get_job_engine(), expire_on_commit=False, sync_session_class=RlsSession))  # fmt: skip
    return maker


@asynccontextmanager
async def open_session(ctx: DbContext, *, job: bool = False) -> AsyncIterator[AsyncSession]:
    """A session acting for `ctx`; rolled back unless the caller committed."""
    maker = get_job_sessionmaker() if job else get_sessionmaker()
    async with maker() as session:
        session.info[CONTEXT_KEY] = ctx
        try:
            yield session
        finally:
            await session.rollback()


async def dispose_engines() -> None:
    """Close pooled connections (app shutdown) and forget cached engines: the running loop's
    own set if it has one, otherwise the shared set."""
    cache = _cache()
    for key in ("web", "job"):
        if key in cache:
            await cache[key].dispose()
    cache.clear()
    _per_loop.pop(asyncio.get_running_loop(), None)


def forget_engines() -> None:
    """Tests: drop every cached engine without closing it (each test starts fresh)."""
    _shared.clear()
    _per_loop.clear()
