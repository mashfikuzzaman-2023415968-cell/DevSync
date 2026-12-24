"""Which exceptions mean "a service we depend on is unavailable" (spec §15.6, D457, D470).

Such an error becomes a 503 `DEPENDENCY_UNAVAILABLE` with the standard error body and the request
id; the body never names the service, its address, SQL or a trace. Everything else stays a 500.

- **Redis:** a connection error or a timeout (`RedisUnavailable` included), not a refused
  command (`ResponseError` is a bug, so a 500).
- **Database:** the pool timed out (all connections busy), a connection could not be opened
  (refused, unknown host, connect timeout, too many connections, the server starting or shutting
  down), or a connection broke mid-request. A statement cut by `statement_timeout`, a constraint
  or a serialization failure is not an outage.
"""

from __future__ import annotations

import socket
from typing import Literal

import asyncpg  # type: ignore[import-untyped]
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy import exc as sa_exc

Dependency = Literal["redis", "database"]

_ASYNCPG_DOWN: tuple[type[BaseException], ...] = (
    asyncpg.exceptions.CannotConnectNowError,
    asyncpg.exceptions.ConnectionDoesNotExistError,
    asyncpg.exceptions.ConnectionFailureError,
    asyncpg.exceptions.TooManyConnectionsError,
    asyncpg.exceptions.AdminShutdownError,
    asyncpg.exceptions.CrashShutdownError,
)
_SOCKET_DOWN: tuple[type[BaseException], ...] = (
    ConnectionRefusedError,
    ConnectionResetError,
    ConnectionAbortedError,
    BrokenPipeError,
    socket.gaierror,
)
_MAX_CHAIN = 10


def _chain(exc: BaseException) -> list[BaseException]:
    seen: list[BaseException] = []
    current: BaseException | None = exc
    while current is not None and current not in seen and len(seen) < _MAX_CHAIN:
        seen.append(current)
        current = current.__cause__ or current.__context__
    return seen


def classify(exc: BaseException) -> Dependency | None:
    """The unavailable dependency behind `exc`, or None if it is not an outage."""
    chain = _chain(exc)
    if any(isinstance(e, (RedisConnectionError, RedisTimeoutError)) for e in chain):
        return "redis"
    if any(_database_down(e) for e in chain):
        return "database"
    return None


def _database_down(e: BaseException) -> bool:
    if isinstance(e, sa_exc.TimeoutError):  # QueuePool limit reached: every connection busy
        return True
    if isinstance(e, sa_exc.DBAPIError):
        return bool(e.connection_invalidated)
    if isinstance(e, _ASYNCPG_DOWN):
        return True
    if isinstance(e, _SOCKET_DOWN):
        return _raised_in(e, "asyncpg")
    return isinstance(e, TimeoutError | OSError) and _raised_in(e, "asyncpg.connect")


def _raised_in(exc: BaseException, package: str) -> bool:
    """A socket error or bare timeout counts only if the database driver raised it (an HTTP
    client's reset connection is that integration's business, with its own breaker)."""
    tb = exc.__traceback__
    while tb is not None:
        module = str(tb.tb_frame.f_globals.get("__name__", ""))
        if module.startswith(package):
            return True
        tb = tb.tb_next
    return False
