"""One circuit breaker for the calls to GitHub and Judge0 (spec §15; D319).

The state is in Redis, so every worker shares it. Closed: calls go through. After `THRESHOLD`
failures in a row it opens for `OPEN_SECONDS`, and calls fail at once. Then it is half-open: one
trial call goes through; its success closes the breaker, its failure opens it again.

An answer the caller doesn't like (a 404, say) still proves the service is up: only the exception
types in `counts` are failures. If Redis can't be reached the call goes through; the client's own
timeouts still bound it.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.logging import get_logger

log = get_logger(__name__)

THRESHOLD = 5
OPEN_SECONDS = 60
_KEEP_SECONDS = 3600  # an idle breaker's state disappears

# KEYS[1] = hash {failures, open_until, trial_until} in ms; ARGV = now_ms, open_ms.
# Returns the ms to wait, or 0 when the call may go ahead. A trial that never reports back
# (its worker died) gives its place up after open_ms.
_ACQUIRE = """
local open_until = tonumber(redis.call('HGET', KEYS[1], 'open_until') or 0)
local now = tonumber(ARGV[1])
if open_until == 0 then return 0 end
if now < open_until then return open_until - now end
local trial_until = tonumber(redis.call('HGET', KEYS[1], 'trial_until') or 0)
if now < trial_until then return trial_until - now end
redis.call('HSET', KEYS[1], 'trial_until', now + tonumber(ARGV[2]))
return 0
"""

# ARGV = now_ms, open_ms, threshold, keep_s. Returns 1 when this failure opened the breaker.
# A late failure of a call that started before it opened changes nothing.
_FAILURE = """
local open_until = tonumber(redis.call('HGET', KEYS[1], 'open_until') or 0)
local now = tonumber(ARGV[1])
if now < open_until then return 0 end
local failures = redis.call('HINCRBY', KEYS[1], 'failures', 1)
redis.call('EXPIRE', KEYS[1], ARGV[4])
if open_until > 0 or failures >= tonumber(ARGV[3]) then
  redis.call('HSET', KEYS[1], 'open_until', now + tonumber(ARGV[2]), 'trial_until', 0)
  return 1
end
return 0
"""

# A late success doesn't close an open breaker either; only the trial's does.
_SUCCESS = """
local open_until = tonumber(redis.call('HGET', KEYS[1], 'open_until') or 0)
if tonumber(ARGV[1]) < open_until then return 0 end
return redis.call('DEL', KEYS[1])
"""


class BreakerOpen(Exception):  # noqa: N818 - reads as the condition
    """The service failed repeatedly; nothing was sent."""

    def __init__(self, name: str, retry_after: float) -> None:
        self.retry_after = retry_after
        super().__init__(f"{name} is paused for {retry_after:.0f} s after repeated failures")


class CircuitBreaker:
    """`async with breaker.guard(): …` around one logical call."""

    def __init__(
        self,
        name: str,
        redis: Redis,
        *,
        counts: tuple[type[Exception], ...],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.name = name
        self._key = f"breaker:{name}"
        self._redis = redis
        self._counts = counts
        self._clock = clock

    async def _eval(self, script: str, *args: int) -> int:
        now = int(self._clock() * 1000)
        try:
            result = await self._redis.eval(script, 1, self._key, *(str(a) for a in (now, *args)))
        except (RedisError, OSError) as exc:
            log.warning("breaker_unavailable", breaker=self.name, error=type(exc).__name__)
            return 0
        return int(result)

    async def _failed(self) -> None:
        opened = await self._eval(_FAILURE, OPEN_SECONDS * 1000, THRESHOLD, _KEEP_SECONDS)
        if opened:
            log.warning("breaker_opened", breaker=self.name, seconds=OPEN_SECONDS)

    @asynccontextmanager
    async def guard(self) -> AsyncIterator[None]:
        """Raise `BreakerOpen` instead of calling while the breaker is open."""
        wait_ms = await self._eval(_ACQUIRE, OPEN_SECONDS * 1000)
        if wait_ms > 0:
            raise BreakerOpen(self.name, wait_ms / 1000)
        try:
            yield
        except self._counts:
            await self._failed()
            raise
        except Exception:
            await self._eval(_SUCCESS)
            raise
        except BaseException:  # cancelled: the job ran out of time waiting for the service
            await self._failed()
            raise
        await self._eval(_SUCCESS)
