"""Read-through cache in Redis (spec §15.1; D151, D454, D493).

- Cache-aside: `cached()` returns the stored JSON text or loads, stores and returns it.
- Versioned keys: every key embeds the generation of each scope it depends on
  (`cache:gen:{scope}`). Invalidating a scope gives it a new random generation, so stale entries
  are never read again and simply expire.
- **A missing generation is a new one** (D454). The cache instance evicts keys under memory
  pressure (`allkeys-lru`), generation keys included. Reading a missing generation as a fixed
  value ("0") would make entries written before the eviction readable again although they were
  invalidated since; a fresh random token never matches an old key.
- Invalidation runs after the commit: `app.core.cache_tracking` bumps the scopes of every table a
  committed transaction wrote, and services may call `invalidate()` after their own commit.
- Single flight: one caller loads a missing entry while the others wait briefly for it (a short
  Redis lock, released in `finally`, so a failing loader never holds the others up).
- The cache is an optimisation, never a gate: if Redis is down the loader runs directly. Errors
  are never stored (a loader that raises stores nothing). Bumps that failed during an outage
  are made up for: the first time this process reaches the cache instance again, it bumps every
  shared scope (`cache_scopes.SCOPES`), so entries that survived a network split aren't served
  stale.
- What goes in a key decides who shares it: callers authorise first and put any difference
  between callers in `parts` (or don't cache that caller at all).
"""

from __future__ import annotations

import asyncio
import hmac
import secrets
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.cache_scopes import SCOPES
from app.core.logging import get_logger
from app.core.metrics import record_cache
from app.core.redis_health import CACHE, take_recovered

log = get_logger(__name__)
LOCK_MS = 5000
WAIT_SECONDS = 2.0
POLL_SECONDS = 0.05
MIN_TTL_SECONDS = 1


@dataclass(frozen=True)
class Entry:
    """A loaded value with its own TTL (shorter than the default when the value changes on its
    own at a known time, e.g. a bidding deadline)."""

    text: str
    ttl_seconds: int


def _gen_key(scope: str) -> str:
    return f"cache:gen:{scope}"


def _text(raw: object) -> str:
    return raw.decode() if isinstance(raw, bytes) else str(raw)


def new_token() -> str:
    return secrets.token_hex(8)


async def generation(redis: Redis, scope: str) -> str:
    """The scope's current generation; a missing one is created as a fresh random token.

    `SET … NX GET` creates it atomically: when two callers race, both end up with the token that
    was stored first."""
    key = _gen_key(scope)
    raw = await redis.get(key)
    if raw is not None:
        return _text(raw)
    token = new_token()
    previous = await redis.set(key, token, nx=True, get=True)
    return token if previous is None else _text(previous)


async def cached(
    redis: Redis,
    *,
    name: str,
    scope: str,
    parts: tuple[str, ...],
    ttl_seconds: int,
    loader: Callable[[], Awaitable[str | Entry]],
    also: Iterable[str] = (),
) -> str:
    """The cached JSON text for (name, scope, parts), loading it on a miss.

    `also` names more scopes the value depends on; a bump of any of them makes it stale."""
    lock: str | None = None
    try:
        gens = [await generation(redis, s) for s in (scope, *also)]
        if take_recovered(CACHE):  # back after an outage: bumps may have been lost meanwhile
            await invalidate_many(redis, [*SCOPES, scope, *also])
            gens = [await generation(redis, s) for s in (scope, *also)]
        key = f"cache:v1:{name}:{scope}:{'.'.join(gens)}:{':'.join(parts)}"
        hit = await redis.get(key)
        if hit is not None:
            record_cache(name, "hit")
            return _text(hit)
        record_cache(name, "miss")
        token = new_token()
        if await redis.set(f"{key}:lock", token, nx=True, px=LOCK_MS):
            lock = token
        else:
            waited = 0.0
            while waited < WAIT_SECONDS:  # someone else is loading it: wait for their result
                await asyncio.sleep(POLL_SECONDS)
                waited += POLL_SECONDS
                hit = await redis.get(key)
                if hit is not None:
                    return _text(hit)
        loaded = await loader()
        text, ttl = (
            (loaded.text, min(ttl_seconds, loaded.ttl_seconds))
            if isinstance(loaded, Entry)
            else (loaded, ttl_seconds)
        )
        if ttl >= MIN_TTL_SECONDS:
            await redis.set(key, text, ex=ttl)
        return text
    except RedisError as exc:
        log.warning("cache_unavailable", name=name, error=type(exc).__name__)
        record_cache(name, "error")
        loaded = await loader()
        return loaded.text if isinstance(loaded, Entry) else loaded
    finally:
        if lock is not None:
            await _release(redis, f"{key}:lock", lock)


async def _release(redis: Redis, lock_key: str, token: str) -> None:
    """Drop our own lock (not one a later loader took after ours expired)."""
    try:
        held = await redis.get(lock_key)
        if held is not None and hmac.compare_digest(_text(held).encode(), token.encode()):
            await redis.delete(lock_key)
    except RedisError:  # it expires on its own (LOCK_MS)
        pass


async def invalidate(redis: Redis, scope: str) -> None:
    """Make every cached entry of `scope` stale (call after the change has committed)."""
    await invalidate_many(redis, [scope])


async def invalidate_many(redis: Redis, scopes: Iterable[str]) -> None:
    """New random generations for these scopes; never raises (entries expire on their own)."""
    for scope in sorted(set(scopes)):
        try:
            await redis.set(_gen_key(scope), new_token())
        except RedisError as exc:
            log.warning("cache_invalidate_failed", scope=scope, error=type(exc).__name__)
            return  # the instance is unreachable: the rest would fail the same way
