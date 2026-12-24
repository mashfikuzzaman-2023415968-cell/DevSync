""" "Redis is down", remembered in this process for a few seconds (spec §15.6, D457, D478).

Every Redis command waits up to 1 s and tries once more (§15.3). While Redis is unreachable one
request makes several commands, so without a memory each request would pay several seconds and
could hit the 10 s route limit. After a connection error or timeout, commands to that Redis
instance fail at once with :class:`RedisUnavailable` for `DOWN_SECONDS`; then one command tries
again. The memory lives in the process: `core/circuit_breaker.py` keeps its state in Redis itself.

`RedisUnavailable` is a `redis.exceptions.ConnectionError`, so every existing
`except RedisError` keeps working (rate limits fail open or closed, caches read the database), and
anything else becomes a 503 `DEPENDENCY_UNAVAILABLE` (D470).

When an instance answers again after an outage, `take_recovered()` reports it once, so the
session middleware can drop the cached sessions written before the outage (sessions are restored
from the database, where revocations and suspensions made during the outage were written).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.logging import get_logger

log = get_logger(__name__)

DOWN_SECONDS = 5.0
MAIN = "redis"
CACHE = "redis-cache"


class RedisUnavailable(RedisConnectionError):  # noqa: N818 - reads as the condition
    """Redis was unreachable a moment ago; the command was not sent."""


@dataclass
class _State:
    down_until: float = 0.0  # time.monotonic() until which commands are not sent
    down: bool = False  # an outage was seen and no command has succeeded since
    recovered: bool = False  # it answered again; the session middleware hasn't acted yet


_states: dict[str, _State] = {}


def _state(name: str) -> _State:
    return _states.setdefault(name, _State())


def available(name: str = MAIN) -> bool:
    """False while this process remembers `name` as unreachable."""
    return time.monotonic() >= _state(name).down_until


def mark_down(name: str, error: BaseException) -> None:
    """Remember an outage of `name` for `DOWN_SECONDS`."""
    state = _state(name)
    if not state.down:
        log.error("redis_unavailable", instance=name, error=type(error).__name__)
    state.down = True
    state.down_until = time.monotonic() + DOWN_SECONDS


def mark_up(name: str) -> None:
    """A command to `name` succeeded."""
    state = _state(name)
    if state.down:
        log.info("redis_recovered", instance=name)
        state.down = False
        state.recovered = True


def take_recovered(name: str = MAIN) -> bool:
    """True once after `name` answered again following an outage seen by this process."""
    state = _state(name)
    if state.recovered:
        state.recovered = False
        return True
    return False


def is_down(name: str = MAIN) -> bool:
    """True from an outage until the next successful command (for skipping optional writes)."""
    return _state(name).down


def reset() -> None:
    """Forget every outage (tests)."""
    _states.clear()


class TrackedRedis(Redis):
    """An asyncio Redis client whose commands consult and update the outage memory.

    Single commands and Lua scripts (which call `evalsha` through `execute_command`) are
    covered. Pipelines and pub/sub fail with the ordinary connection error instead.
    """

    health_name: str = MAIN

    async def execute_command(self, *args: Any, **options: Any) -> Any:
        if not available(self.health_name):
            raise RedisUnavailable("redis is unavailable")
        try:
            result = await super().execute_command(*args, **options)  # type: ignore[no-untyped-call]
        except (RedisConnectionError, RedisTimeoutError) as exc:
            mark_down(self.health_name, exc)
            raise
        mark_up(self.health_name)
        return result
