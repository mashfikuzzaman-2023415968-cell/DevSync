"""Which errors become 503 `DEPENDENCY_UNAVAILABLE` (D470), and the response they get."""

from __future__ import annotations

import asyncio
import json
import socket
from typing import Any

import asyncpg
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy import exc as sa_exc

from app.core.dependency_errors import classify
from app.core.logging import request_id_var
from app.core.middleware import DependencyGuardMiddleware, UnhandledExceptionMiddleware
from app.core.redis_health import RedisUnavailable

pytestmark = pytest.mark.unit


def _wrapped(inner: BaseException, outer: BaseException) -> BaseException:
    try:
        try:
            raise inner
        except BaseException as e:
            raise outer from e
    except BaseException as final:
        return final


@pytest.mark.parametrize(
    "exc",
    [
        RedisConnectionError("Error 111 connecting"),
        RedisTimeoutError("Timeout reading from socket"),
        RedisUnavailable("redis is unavailable"),
        _wrapped(ConnectionRefusedError(), RedisConnectionError("x")),
    ],
)
def test_redis_outages(exc: BaseException) -> None:
    assert classify(exc) == "redis"


@pytest.mark.parametrize(
    "exc",
    [
        sa_exc.TimeoutError("QueuePool limit of size 10 overflow 5 reached"),
        asyncpg.exceptions.CannotConnectNowError("the database system is starting up"),
        asyncpg.exceptions.TooManyConnectionsError("too many clients"),
        asyncpg.exceptions.ConnectionDoesNotExistError("connection was closed"),
        asyncpg.exceptions.AdminShutdownError("terminating connection"),
        _wrapped(
            asyncpg.exceptions.CannotConnectNowError("x"),
            sa_exc.OperationalError("s", {}, Exception("x")),
        ),
    ],
)
def test_database_outages(exc: BaseException) -> None:
    assert classify(exc) == "database"


def test_invalidated_connection_is_an_outage() -> None:
    err = sa_exc.DBAPIError("SELECT 1", {}, Exception("closed"), connection_invalidated=True)
    assert classify(err) == "database"


@pytest.mark.parametrize(
    "exc",
    [
        ValueError("bug"),
        ResponseError("WRONGTYPE"),  # a refused command is a bug, not an outage
        asyncpg.exceptions.QueryCanceledError("canceling statement due to statement timeout"),
        asyncpg.exceptions.UniqueViolationError("duplicate key"),
        sa_exc.DBAPIError("SELECT 1", {}, Exception("x"), connection_invalidated=False),
        ConnectionResetError(),  # not raised by the database driver: an integration's business
        socket.gaierror(-2, "Name or service not known"),
        TimeoutError(),
    ],
)
def test_not_outages(exc: BaseException) -> None:
    assert classify(exc) is None


def test_cycles_in_the_chain_end() -> None:
    a = ValueError("a")
    b = KeyError("b")
    a.__context__ = b
    b.__context__ = a
    assert classify(a) is None


class _Recorder:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    async def __call__(self, message: dict[str, Any]) -> None:
        self.messages.append(message)


async def _run(mw_cls: Any, exc: BaseException, *, started: bool = False) -> _Recorder:
    async def app(_scope: Any, _receive: Any, send: Any) -> None:
        if started:
            await send({"type": "http.response.start", "status": 200, "headers": []})
        raise exc

    rec = _Recorder()
    token = request_id_var.set("req_unit_test_123")
    try:
        await mw_cls(app)({"type": "http", "path": "/api/v1/x"}, None, rec)
    finally:
        request_id_var.reset(token)
    return rec


@pytest.mark.parametrize("mw", [DependencyGuardMiddleware, UnhandledExceptionMiddleware])
async def test_outage_becomes_503_with_request_id(mw: Any) -> None:
    rec = await _run(mw, RedisConnectionError("Error 111 connecting to redis:6379. password=x"))
    start, body = rec.messages
    assert start["status"] == 503
    assert (b"cache-control", b"no-store") in start["headers"]
    error = json.loads(body["body"])["error"]
    assert error["code"] == "DEPENDENCY_UNAVAILABLE"
    assert error["request_id"] == "req_unit_test_123"
    assert "6379" not in body["body"].decode()
    assert "password" not in body["body"].decode()


@pytest.mark.parametrize("mw", [DependencyGuardMiddleware, UnhandledExceptionMiddleware])
async def test_other_errors_stay_500(mw: Any) -> None:
    rec = await _run(mw, RuntimeError("SELECT secret FROM users"))
    start, body = rec.messages
    assert start["status"] == 500
    error = json.loads(body["body"])["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert error["request_id"] == "req_unit_test_123"
    assert b"SELECT" not in body["body"]


async def test_error_after_the_response_started_is_reraised() -> None:
    with pytest.raises(RedisConnectionError):
        await _run(DependencyGuardMiddleware, RedisConnectionError("x"), started=True)


async def test_non_http_scopes_pass_through() -> None:
    seen: list[str] = []

    async def app(scope: Any, _r: Any, _s: Any) -> None:
        seen.append(scope["type"])

    await DependencyGuardMiddleware(app)({"type": "lifespan"}, None, None)
    assert seen == ["lifespan"]
    await asyncio.sleep(0)
