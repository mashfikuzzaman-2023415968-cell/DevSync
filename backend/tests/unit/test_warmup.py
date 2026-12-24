"""Worker warm-up (D490): bounded, never fatal, off in tests."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import warmup
from app.core.config import Environment

pytestmark = pytest.mark.unit


def _settings(env: Environment = Environment.PRODUCTION, warm: int = 4) -> SimpleNamespace:
    return SimpleNamespace(DEVSYNC_ENV=env, DB_POOL_SIZE=5, DB_MAX_OVERFLOW=2,
                           DB_WARM_CONNECTIONS=warm)  # fmt: skip


@pytest.mark.parametrize(
    ("pool", "overflow", "wanted", "expected"),
    [(10, 5, 4, 4), (2, 1, 4, 3), (1, 0, 100, 1), (10, 5, 0, 0), (10, 5, -3, 0), (3, 0, 3, 3)],
)
def test_connection_count_never_passes_the_pool_bound(
    pool: int, overflow: int, wanted: int, expected: int
) -> None:
    assert warmup.connection_count(pool, overflow, wanted) == expected


async def test_off_in_the_test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []

    async def _db(_n: int) -> None:
        called.append("db")

    monkeypatch.setattr(warmup, "get_settings", lambda: _settings(Environment.TEST))
    monkeypatch.setattr(warmup, "_warm_database", _db)
    assert await warmup.warm_up() is False
    assert called == []


async def test_success_opens_the_bounded_count(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def _db(n: int) -> None:
        seen["db"] = n

    async def _redis() -> None:
        seen["redis"] = True

    monkeypatch.setattr(warmup, "get_settings", lambda: _settings(warm=50))
    monkeypatch.setattr(warmup, "_warm_database", _db)
    monkeypatch.setattr(warmup, "_warm_redis", _redis)
    assert await warmup.warm_up() is True
    assert seen == {"db": 7, "redis": True}  # 50 asked, pool 5 + overflow 2


@pytest.mark.parametrize("error", [OSError("refused"), ConnectionError(), RuntimeError("x")])
async def test_a_failure_never_raises(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    async def _db(_n: int) -> None:
        raise error

    async def _redis() -> None:
        return None

    monkeypatch.setattr(warmup, "get_settings", _settings)
    monkeypatch.setattr(warmup, "_warm_database", _db)
    monkeypatch.setattr(warmup, "_warm_redis", _redis)
    assert await warmup.warm_up() is False


async def test_a_hung_dependency_is_cut_at_the_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _hang() -> None:
        await asyncio.sleep(60)

    async def _db(_n: int) -> None:
        return None

    monkeypatch.setattr(warmup, "WARMUP_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(warmup, "get_settings", _settings)
    monkeypatch.setattr(warmup, "_warm_database", _db)
    monkeypatch.setattr(warmup, "_warm_redis", _hang)
    assert await asyncio.wait_for(warmup.warm_up(), 2) is False


async def test_connections_are_held_together_so_the_pool_keeps_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each task holds its connection until all are open: `count` distinct connections."""
    live = 0
    peak = 0

    class _Conn:
        async def __aenter__(self) -> _Conn:
            nonlocal live, peak
            live += 1
            peak = max(peak, live)
            return self

        async def __aexit__(self, *_a: object) -> None:
            nonlocal live
            live -= 1

        async def execute(self, _stmt: object) -> None:
            await asyncio.sleep(0)

    engine = SimpleNamespace(connect=_Conn)
    monkeypatch.setattr(warmup, "get_engine", lambda: engine)
    await warmup._warm_database(4)
    assert peak == 4
    assert live == 0
    await warmup._warm_database(0)  # nothing to open
    assert peak == 4


async def test_redis_pinged_once_when_both_names_share_a_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pings: list[int] = []

    class _Client:
        async def ping(self) -> bool:
            pings.append(1)
            return True

    one = _Client()
    monkeypatch.setattr(warmup, "get_redis", lambda: one)
    monkeypatch.setattr(warmup, "get_cache_redis", lambda: one)
    await warmup._warm_redis()
    assert pings == [1]
    monkeypatch.setattr(warmup, "get_cache_redis", _Client)
    await warmup._warm_redis()
    assert len(pings) == 3
