"""`core/cache.py`: generations that survive eviction, single flight, errors never cached (D454)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core import cache

pytestmark = pytest.mark.unit


class MemoryRedis:
    """The few commands the cache uses, with Redis' semantics for them (no expiry clock)."""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}
        self.ttl: dict[str, int] = {}
        self.down = False

    def _check(self) -> None:
        if self.down:
            raise RedisConnectionError("down")

    async def get(self, key: str) -> bytes | None:
        self._check()
        return self.data.get(key)

    async def set(
        self, key: str, value: Any, *, nx: bool = False, get: bool = False,
        px: int | None = None, ex: int | None = None,
    ) -> Any:  # fmt: skip
        self._check()
        old = self.data.get(key)
        if nx and old is not None:
            return old if get else None
        self.data[key] = value.encode() if isinstance(value, str) else value
        if ex is not None:
            self.ttl[key] = ex
        if px is not None:
            self.ttl[key] = px // 1000
        return old if get else True

    async def delete(self, key: str) -> int:
        self._check()
        return 1 if self.data.pop(key, None) is not None else 0

    def entries(self) -> dict[str, bytes]:
        return {
            k: v for k, v in self.data.items() if k.startswith("cache:v1:") and ":lock" not in k
        }


def loader(values: list[str], calls: list[int]) -> Any:
    async def load() -> str:
        calls.append(1)
        return values[len(calls) - 1]

    return load


async def read(redis: MemoryRedis, load: Any, scope: str = "s", **kw: Any) -> str:
    return await cache.cached(
        redis, name="n", scope=scope, parts=("p",), ttl_seconds=60, loader=load, **kw
    )  # type: ignore[arg-type]


async def test_a_hit_is_served_without_loading() -> None:
    redis, calls = MemoryRedis(), []
    load = loader(["one", "two"], calls)
    assert await read(redis, load) == "one"
    assert await read(redis, load) == "one"
    assert len(calls) == 1


async def test_invalidate_makes_the_next_read_load_again() -> None:
    redis, calls = MemoryRedis(), []
    load = loader(["old", "new"], calls)
    assert await read(redis, load) == "old"
    await cache.invalidate(redis, "s")  # type: ignore[arg-type]
    assert await read(redis, load) == "new"


async def test_an_evicted_generation_never_brings_back_invalidated_entries() -> None:
    """The bug D454 names: with allkeys-lru the generation key itself can be evicted. Reading
    it back as a fixed "0" served entries written under "0" before an invalidation."""
    redis, calls = MemoryRedis(), []
    load = loader(["v1", "v2", "v3"], calls)
    assert await read(redis, load) == "v1"  # stored under the first generation
    first = redis.data["cache:gen:s"]
    await cache.invalidate(redis, "s")  # type: ignore[arg-type]
    assert await read(redis, load) == "v2"
    del redis.data["cache:gen:s"]  # evicted
    assert await read(redis, load) == "v3"  # neither v1 nor v2 comes back
    assert redis.data["cache:gen:s"] != first


async def test_a_missing_generation_is_created_once_when_two_callers_race() -> None:
    redis = MemoryRedis()
    a, b = await asyncio.gather(
        cache.generation(redis, "s"),  # type: ignore[arg-type]
        cache.generation(redis, "s"),  # type: ignore[arg-type]
    )
    assert a == b == redis.data["cache:gen:s"].decode()
    assert a != "0"


async def test_a_bump_of_another_scope_the_value_depends_on_makes_it_stale() -> None:
    redis, calls = MemoryRedis(), []
    load = loader(["a", "b"], calls)
    assert await read(redis, load, also=("other",)) == "a"
    await cache.invalidate(redis, "other")  # type: ignore[arg-type]
    assert await read(redis, load, also=("other",)) == "b"


async def test_a_failing_loader_stores_nothing_and_releases_the_lock() -> None:
    redis = MemoryRedis()

    async def broken() -> str:
        raise LookupError("not found")

    with pytest.raises(LookupError):
        await read(redis, broken)
    assert redis.entries() == {}
    assert not [k for k in redis.data if k.endswith(":lock")]
    calls: list[int] = []
    assert await read(redis, loader(["ok"], calls)) == "ok"  # nobody waits for a dead lock


async def test_one_caller_loads_while_the_others_wait() -> None:
    redis, calls = MemoryRedis(), []

    async def slow() -> str:
        calls.append(1)
        await asyncio.sleep(0.2)
        return "value"

    results = await asyncio.gather(*(read(redis, slow) for _ in range(5)))
    assert results == ["value"] * 5
    assert len(calls) == 1


async def test_an_entry_ttl_shortens_the_default_and_zero_stores_nothing() -> None:
    redis = MemoryRedis()

    async def short() -> cache.Entry:
        return cache.Entry("x", 7)

    assert await read(redis, short) == "x"
    assert [redis.ttl[k] for k in redis.entries()] == [7]

    other = MemoryRedis()

    async def private() -> cache.Entry:
        return cache.Entry("mine", 0)

    assert await read(other, private) == "mine"
    assert other.entries() == {}


async def test_redis_down_reads_from_the_loader_and_invalidate_doesnt_raise() -> None:
    redis, calls = MemoryRedis(), []
    redis.down = True
    load = loader(["a", "b"], calls)
    assert await read(redis, load) == "a"
    assert await read(redis, load) == "b"
    await cache.invalidate_many(redis, ["s", "t"])  # type: ignore[arg-type]


async def test_scopes_and_parts_never_share_an_entry() -> None:
    redis = MemoryRedis()

    async def a() -> str:
        return "a"

    async def b() -> str:
        return "b"

    assert await read(redis, a, scope="x") == "a"
    assert await read(redis, b, scope="y") == "b"
    assert (
        await cache.cached(redis, name="n", scope="x", parts=("q",), ttl_seconds=60, loader=b)  # type: ignore[arg-type]
        == "b"
    )


async def test_after_an_outage_every_shared_scope_is_bumped_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bumps lost while the cache was unreachable (a network split keeps its entries)."""
    redis, calls = MemoryRedis(), []
    load = loader(["before", "after", "again"], calls)
    assert await read(redis, load, scope="public-projects") == "before"
    gens = {k: v for k, v in redis.data.items() if k.startswith("cache:gen:")}
    flags = iter([True])
    monkeypatch.setattr(cache, "take_recovered", lambda _name: next(flags, False))
    assert await read(redis, load, scope="public-projects") == "after"  # not the old entry
    for scope in ("skills", "client-public", "developer-public"):
        assert redis.data[f"cache:gen:{scope}"]  # every shared scope got a generation
    assert redis.data["cache:gen:public-projects"] != gens["cache:gen:public-projects"]
    assert await read(redis, load, scope="public-projects") == "after"  # only once
