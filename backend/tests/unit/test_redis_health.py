"""The process's "Redis is down" memory (D478)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError

from app.core import redis_health as rh

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _fresh() -> Iterator[None]:
    rh.reset()
    yield
    rh.reset()


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    c = _Clock()
    monkeypatch.setattr(rh.time, "monotonic", c)
    return c


def test_down_for_a_while_then_one_try(clock: _Clock) -> None:
    assert rh.available()
    rh.mark_down(rh.MAIN, RedisConnectionError("x"))
    assert not rh.available()
    assert rh.is_down()
    clock.now += rh.DOWN_SECONDS - 0.01
    assert not rh.available()
    clock.now += 0.02
    assert rh.available()  # one command may try again
    assert rh.is_down()  # but the outage isn't over until one succeeds


def test_recovery_is_reported_once(clock: _Clock) -> None:
    assert not rh.take_recovered()
    rh.mark_up(rh.MAIN)
    assert not rh.take_recovered()  # never down: nothing to report
    rh.mark_down(rh.MAIN, RedisConnectionError("x"))
    rh.mark_up(rh.MAIN)
    assert not rh.is_down()
    assert rh.take_recovered()
    assert not rh.take_recovered()


def test_instances_are_separate(clock: _Clock) -> None:
    rh.mark_down(rh.CACHE, RedisConnectionError("x"))
    assert rh.available(rh.MAIN)
    assert not rh.available(rh.CACHE)


class _Server:
    """Stands in for `redis.asyncio.Redis.execute_command` (the command actually being sent)."""

    def __init__(self) -> None:
        self.outcome: Any = "OK"
        self.calls = 0

    def answer(self) -> Any:
        self.calls += 1
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> _Server:
    srv = _Server()

    async def execute_command(_client: Any, *_a: Any, **_k: Any) -> Any:
        return srv.answer()

    monkeypatch.setattr(Redis, "execute_command", execute_command)
    return srv


def _client() -> rh.TrackedRedis:
    client = rh.TrackedRedis()  # builds a pool; connects only when a command is sent
    client.health_name = rh.MAIN
    return client


async def test_tracked_client_skips_redis_while_down(clock: _Clock, server: _Server) -> None:
    client = _client()
    server.outcome = RedisConnectionError("refused")
    with pytest.raises(RedisConnectionError):
        await client.get("k")
    assert server.calls == 1
    assert rh.is_down()
    with pytest.raises(rh.RedisUnavailable):
        await client.get("k")
    assert server.calls == 1  # not sent
    clock.now += rh.DOWN_SECONDS + 0.1
    server.outcome = b"v"
    assert await client.get("k") == b"v"
    assert server.calls == 2
    assert not rh.is_down()
    assert rh.take_recovered()


async def test_a_refused_command_is_not_an_outage(clock: _Clock, server: _Server) -> None:
    server.outcome = ResponseError("WRONGTYPE")
    with pytest.raises(ResponseError):
        await _client().get("k")
    assert rh.available()
    assert not rh.is_down()
