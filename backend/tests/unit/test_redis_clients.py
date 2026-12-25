"""One Redis client per instance and event loop (`app/core/redis.py`, D452).

The regression: the cache was keyed by `id(loop)`, and Python reuses the id of a collected loop
almost every time, so a new loop was handed a client whose connections belong to a loop that no
longer runs. A request on that client hung inside the gate's backend tests, spinning a core.
"""

from __future__ import annotations

import asyncio
import gc
import pathlib

import pytest
from redis.asyncio import Redis

from app.core import redis as redis_mod
from app.core.config import get_settings
from app.core.redis_health import CACHE, MAIN, TrackedRedis

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _fresh() -> None:
    redis_mod.forget_clients()


def _client_in(loop: asyncio.AbstractEventLoop) -> Redis:
    async def grab() -> Redis:
        return redis_mod.get_redis()

    return loop.run_until_complete(grab())


def test_one_loop_gets_one_client() -> None:
    loop = asyncio.new_event_loop()
    try:
        assert _client_in(loop) is _client_in(loop)
    finally:
        loop.close()


def test_two_live_loops_get_their_own_clients() -> None:
    a, b = asyncio.new_event_loop(), asyncio.new_event_loop()
    try:
        assert _client_in(a) is not _client_in(b)
    finally:
        a.close()
        b.close()


def test_a_new_loop_never_inherits_a_dead_loops_client_even_with_its_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Python gives a new loop a collected loop's id almost every time, but not on demand, so the
    # reuse is simulated: every object reports the same id. A cache keyed by id() then returns
    # the dead loop's client; one keyed by the loop itself cannot.
    monkeypatch.setattr(redis_mod, "id", lambda _obj: 1, raising=False)
    old = asyncio.new_event_loop()
    stale = _client_in(old)
    old.close()
    new = asyncio.new_event_loop()
    try:
        assert _client_in(new) is not stale
    finally:
        new.close()


def test_a_dead_loops_client_is_dropped_with_it() -> None:
    loop = asyncio.new_event_loop()
    _client_in(loop)
    assert len(redis_mod._clients[MAIN]) == 1
    loop.close()
    del loop
    gc.collect()
    assert len(redis_mod._clients[MAIN]) == 0


def test_code_outside_a_loop_shares_one_client() -> None:
    assert redis_mod.get_redis() is redis_mod.get_redis()


def test_forget_clients_drops_every_cached_client() -> None:
    outside = redis_mod.get_redis()
    loop = asyncio.new_event_loop()
    try:
        _client_in(loop)
        redis_mod.forget_clients()
        assert len(redis_mod._clients[MAIN]) == 0
        assert redis_mod.get_redis() is not outside
    finally:
        loop.close()


def test_clients_skip_the_maintenance_notification_handshake() -> None:
    client = redis_mod.get_redis()
    # redis-py records a disabled config as None; the default is an "auto" config that sends
    # CLIENT MAINT_NOTIFICATIONS on every new connection.
    assert client.connection_pool.connection_kwargs.get("maint_notifications_config") is None


def _url_of(client: Redis) -> tuple[str, int, str | None]:
    kw = client.connection_pool.connection_kwargs
    return kw["host"], kw["port"], kw.get("password")


def test_main_and_cache_are_separate_clients_with_their_own_outage_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://:main-pw@redis:6379/0")
    monkeypatch.setenv("REDIS_CACHE_URL", "redis://:cache-pw@redis-cache:6379/0")
    get_settings.cache_clear()
    try:
        main, cache = redis_mod.get_redis(), redis_mod.get_cache_redis()
        assert main is not cache
        assert _url_of(main) == ("redis", 6379, "main-pw")
        assert _url_of(cache) == ("redis-cache", 6379, "cache-pw")
        assert isinstance(main, TrackedRedis)
        assert isinstance(cache, TrackedRedis)
        assert (main.health_name, cache.health_name) == (MAIN, CACHE)
    finally:
        get_settings.cache_clear()


def test_without_a_cache_url_the_cache_uses_the_main_instance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://:main-pw@redis:6379/0")
    monkeypatch.delenv("REDIS_CACHE_URL", raising=False)
    get_settings.cache_clear()
    try:
        assert _url_of(redis_mod.get_cache_redis()) == ("redis", 6379, "main-pw")
        # Still its own client, so a cache outage is remembered apart from the main one.
        assert redis_mod.get_cache_redis() is not redis_mod.get_redis()
    finally:
        get_settings.cache_clear()


# Everything written to the cache Redis may be evicted at any moment (allkeys-lru, D452). These
# are the only modules allowed to use it; each holds cache-aside entries only. A new user must be
# reviewed and added here.
CACHE_USERS = {
    "app/api/v1/public.py",  # /public/stats counts (D471)
    "app/services/marketplace.py",  # recommended projects
    "app/services/monitoring.py",  # workspace dashboard
    "app/services/profiles.py",  # skills, public developer profile (D494)
    "app/services/reputation.py",  # developer reputation, other viewers only (D494)
    "app/services/client_reputation.py",  # client profile without `is_you` (D494)
    "app/services/projects.py",  # the CPM computation only (D472)
    "app/core/cache_tracking.py",  # invalidation after commit (D493)
    "app/core/warmup.py",  # opens the connection before traffic (D490)
}


def test_only_reviewed_modules_use_the_cache_redis() -> None:
    root = pathlib.Path(__file__).resolve().parents[2]
    users = {
        str(path.relative_to(root)).replace("\\", "/")
        for path in (root / "app").rglob("*.py")
        if "get_cache_redis(" in path.read_text(encoding="utf-8") and path.name != "redis.py"
    }
    assert users == CACHE_USERS
