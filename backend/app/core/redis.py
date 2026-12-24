"""Shared async Redis clients with the §15.3 timeouts (connect 1 s, socket 1 s, retry once).

One client per event loop: an asyncio connection belongs to the loop that opened
it. Production web workers run a single loop, so this is one client per process;
background jobs start a fresh loop per run (`asyncio.run`) and tests start many.

The cache is keyed by the loop object itself, held weakly, so a client lives exactly as long
as its loop. Keying by `id(loop)` (as before) handed a new loop the client of a dead one
whenever Python reused the id — in practice almost always — and that client's connections
belong to a loop that no longer runs: a request could spin there indefinitely.
"""

from __future__ import annotations

import asyncio
import weakref
from typing import cast

from redis.asyncio import Redis
from redis.backoff import NoBackoff
from redis.maint_notifications import MaintNotificationsConfig
from redis.retry import Retry

from app.core.config import get_settings
from app.core.redis_health import CACHE, MAIN, TrackedRedis

SOCKET_TIMEOUT_SECONDS = 1.0
# One client per (instance, event loop); `MAIN` holds sessions, limits, queues and locks, `CACHE`
# only cache-aside entries (D452).
_clients: dict[str, weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Redis]] = {
    MAIN: weakref.WeakKeyDictionary(),
    CACHE: weakref.WeakKeyDictionary(),
}
_loopless: dict[str, Redis] = {}  # built outside any running loop (start-up code)


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def _new_client(name: str = MAIN) -> Redis:
    settings = get_settings()
    url = settings.REDIS_URL if name == MAIN else settings.cache_redis_url
    client = cast(
        TrackedRedis,
        TrackedRedis.from_url(
            url,
            socket_connect_timeout=SOCKET_TIMEOUT_SECONDS,
            socket_timeout=SOCKET_TIMEOUT_SECONDS,
            retry=Retry(NoBackoff(), retries=1),
            decode_responses=False,
            # redis-py 8 asks every new connection to turn on "maintenance notifications" (a Redis
            # Enterprise/Cloud failover feature). Our Redis 7 refuses it, so each connection paid a
            # failed round trip and a warning; the handshake is also where a stale loop hung.
            maint_notifications_config=MaintNotificationsConfig(enabled=False),
        ),
    )
    client.health_name = name  # the outage memory of this instance (D478)
    return client


def _client(name: str) -> Redis:
    loop = _running_loop()
    if loop is None:
        if name not in _loopless:
            _loopless[name] = _new_client(name)
        return _loopless[name]
    client = _clients[name].get(loop)
    if client is None:
        client = _new_client(name)
        _clients[name][loop] = client
    return client


def get_redis() -> Redis:
    """The main Redis (sessions, rate limits, queues, locks, pub/sub) for this event loop."""
    return _client(MAIN)


def get_cache_redis() -> Redis:
    """The cache Redis (cache-aside entries only, `allkeys-lru`, D452). Nothing whose loss or
    eviction matters may be written here: `tests/unit/test_redis_clients.py` lists its users."""
    return _client(CACHE)


def forget_clients() -> None:
    """Drop all cached clients without closing them (tests, after loops ended)."""
    for clients in _clients.values():
        clients.clear()
    _loopless.clear()


async def close_redis() -> None:
    """Close this loop's clients (app shutdown)."""
    loop = _running_loop()
    if loop is None:
        return
    for clients in _clients.values():
        client = clients.pop(loop, None)
        if client is not None:
            await client.aclose()
