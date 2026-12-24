"""Open a worker's connections before its first request (D490).

A fresh Gunicorn worker opens its database and Redis connections lazily, so the first requests
after a start or a deploy each pay for a TCP connect, SCRAM sign-in and (behind PgBouncer) a new
server connection: the mixed load smoke measured 1.0–1.8 s for every first request. Warming up
moves that cost before the worker takes traffic.

Warming never stops a worker from starting: a database or Redis that is down is reported by the
readiness check, not here. It is bounded by `WARMUP_TIMEOUT_SECONDS` and is off in tests.
"""

from __future__ import annotations

import asyncio
import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Environment, get_settings
from app.core.logging import get_logger
from app.core.redis import get_cache_redis, get_redis
from app.db.session import get_engine

log = get_logger(__name__)

WARMUP_TIMEOUT_SECONDS = 5.0


def connection_count(pool_size: int, max_overflow: int, wanted: int) -> int:
    """How many web connections to open: what was asked for, never past the pool's bound."""
    return max(0, min(wanted, pool_size + max_overflow))


async def _hold_one(engine: AsyncEngine, opened: asyncio.Barrier) -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
        # Keep this connection until all are open, so the pool really holds `count` of them
        # (otherwise one connection would be returned and reused by every task).
        await opened.wait()


async def _warm_database(count: int) -> None:
    if count == 0:
        return
    engine = get_engine()
    opened = asyncio.Barrier(count)
    await asyncio.gather(*(_hold_one(engine, opened) for _ in range(count)))


async def _warm_redis() -> None:
    clients = {id(c): c for c in (get_redis(), get_cache_redis())}
    await asyncio.gather(*(client.ping() for client in clients.values()))


async def warm_up() -> bool:
    """Open the web pool's first connections and both Redis clients. True if all succeeded."""
    s = get_settings()
    if s.DEVSYNC_ENV is Environment.TEST:
        return False
    count = connection_count(s.DB_POOL_SIZE, s.DB_MAX_OVERFLOW, s.DB_WARM_CONNECTIONS)
    started = time.perf_counter()
    try:
        async with asyncio.timeout(WARMUP_TIMEOUT_SECONDS):
            await asyncio.gather(_warm_database(count), _warm_redis())
    except Exception as exc:
        log.warning("warmup_failed", error=type(exc).__name__)
        return False
    log.info("warmup_done", connections=count,
             ms=round((time.perf_counter() - started) * 1000))  # fmt: skip
    return True
