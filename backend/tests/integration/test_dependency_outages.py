"""What a signed-in user and the API see while Redis or Postgres is unreachable (spec §15.6,
D457, D470, D478). Written before the fix: on `ba32ab7` these requests ended in a 500 raised
inside the session middleware, without a request id.

Redis is made unreachable by pointing `REDIS_URL` at a closed port (refused at once) or at a
socket that accepts and never answers (every command waits for its 1 s timeout); Postgres by
pointing both database URLs at a closed port."""

from __future__ import annotations

import contextlib
import importlib
import os
import re
import socket
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.redis import forget_clients
from app.db import session as db_session
from app.db.context import DbContext
from app.db.session import open_session
from tests.helpers import Api, stack_app

pytestmark = pytest.mark.integration

LEAKS = re.compile(r"postgres|asyncpg|redis://|SELECT|Traceback|password|6379|5432", re.I)


def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = int(s.getsockname()[1])
    s.close()
    return port


@contextlib.contextmanager
def _silent_server() -> Iterator[int]:
    """Accepts TCP connections (the kernel's backlog) and never answers."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(256)
    try:
        yield int(s.getsockname()[1])
    finally:
        s.close()


def _redis_at(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("REDIS_URL", url)
    get_settings.cache_clear()
    forget_clients()


_DB_URLS = {k: os.environ.get(k, "") for k in ("DATABASE_URL", "WORKER_DATABASE_URL")}


def _database_at(monkeypatch: pytest.MonkeyPatch, port: int | None) -> None:
    for key, original in _DB_URLS.items():
        if port is None:
            monkeypatch.setenv(key, original)
        else:
            monkeypatch.setenv(key, re.sub(r"@[^/@]+/", f"@127.0.0.1:{port}/", original))
    get_settings.cache_clear()
    db_session.forget_engines()


@pytest.fixture
def health() -> Iterator[Any]:
    """The process's "Redis is down" memory (D478), reset around each test. None before it
    existed, so these tests ran (and failed) on the old code too."""
    try:
        module = importlib.import_module("app.core.redis_health")
    except ModuleNotFoundError:
        yield None
        return
    module.reset()
    yield module
    module.reset()


@pytest.fixture
def real_redis() -> str:
    return os.environ["REDIS_URL"]


def _assert_unavailable(r: Any) -> None:
    assert r.status_code == 503, r.text
    body = r.json()["error"]
    assert body["code"] == "DEPENDENCY_UNAVAILABLE"
    assert body["request_id"], body
    assert body["request_id"] == r.headers["x-request-id"]
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"  # security headers kept
    assert not LEAKS.search(r.text), r.text


def _session_cookie(api: Api) -> str:
    token = api.client.cookies.get("__Host-ds_session")
    assert token
    return str(token)


def _fresh_client_with(token: str) -> TestClient:
    c = TestClient(stack_app("api3"), base_url="https://testserver")
    c.cookies.set("__Host-ds_session", token, domain="testserver.local", path="/")
    return c


async def _system(sql: str, **params: Any) -> None:
    async with open_session(DbContext.system(), job=True) as db:
        await db.execute(text(sql), params)
        await db.commit()


# ------------------------------------------------------------------------------ Redis


def test_redis_refused_signed_in_reads_still_work(
    api: Api, monkeypatch: pytest.MonkeyPatch, health: Any
) -> None:
    api.sign_in_as("CLIENT")
    _redis_at(monkeypatch, f"redis://:x@127.0.0.1:{_closed_port()}/0")
    me = api.get("/api/v1/me")
    assert me.status_code == 200, me.text
    assert api.get("/api/v1/public/projects").status_code == 200


def test_redis_hanging_reads_answer_quickly(
    api: Api, monkeypatch: pytest.MonkeyPatch, health: Any
) -> None:
    """Every command to a hanging Redis waits 1 s and tries once more. Without a memory of the
    outage each request would pay that several times over (and the 10 s route limit)."""
    api.sign_in_as("DEVELOPER")
    with _silent_server() as port:
        _redis_at(monkeypatch, f"redis://:x@127.0.0.1:{port}/0")
        started = time.perf_counter()
        for _ in range(4):
            r = api.get("/api/v1/me")
            assert r.status_code == 200, r.text
        elapsed = time.perf_counter() - started
    # the first request discovers the outage (one command: up to 2 × 1 s), the rest skip Redis
    assert elapsed < 5.0, f"4 reads took {elapsed:.1f} s"


async def test_redis_refused_revoked_session_still_refused(
    api: Api, monkeypatch: pytest.MonkeyPatch, health: Any
) -> None:
    user = api.sign_in_as("CLIENT")
    await _system("UPDATE sessions SET revoked_at = now() WHERE user_id = :u", u=user.user_id)
    _redis_at(monkeypatch, f"redis://:x@127.0.0.1:{_closed_port()}/0")
    r = api.get("/api/v1/me")
    assert r.status_code == 401, r.text


async def test_redis_refused_suspended_account_still_restricted(
    api: Api, monkeypatch: pytest.MonkeyPatch, health: Any
) -> None:
    user = api.sign_in_as("CLIENT")
    await _system("UPDATE users SET status = 'SUSPENDED' WHERE id = :u", u=user.user_id)
    _redis_at(monkeypatch, f"redis://:x@127.0.0.1:{_closed_port()}/0")
    r = api.get("/api/v1/skills")  # not on the restricted-mode list
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "ACCOUNT_SUSPENDED"


def test_redis_refused_sign_in_fails_closed(
    api: Api, api2: Api, monkeypatch: pytest.MonkeyPatch, health: Any
) -> None:
    user = api.seed("CLIENT")
    token = api2.csrf_token()
    _redis_at(monkeypatch, f"redis://:x@127.0.0.1:{_closed_port()}/0")
    r = api2.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": user.password, "captcha": "test-bypass"},
        headers={"X-CSRF-Token": token},
    )
    _assert_unavailable(r)


def test_sign_out_during_outage_ends_the_cached_session_after_recovery(
    api: Api, monkeypatch: pytest.MonkeyPatch, health: Any, real_redis: str
) -> None:
    """Signing out writes the database; the copy Redis still holds must not sign anyone in
    once Redis is back (D478)."""
    api.sign_in_as("DEVELOPER")
    token = _session_cookie(api)
    csrf = api.csrf_token()
    if health is not None:
        monkeypatch.setattr(health, "DOWN_SECONDS", 0.2)
    _redis_at(monkeypatch, f"redis://:x@127.0.0.1:{_closed_port()}/0")
    out = api.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert out.status_code in (200, 204), out.text
    _redis_at(monkeypatch, real_redis)
    time.sleep(0.3)
    with _fresh_client_with(token) as other:
        assert other.get("/api/v1/me").status_code == 401


# --------------------------------------------------------------------------- Postgres


def test_postgres_down_signed_in_request_fast_503(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.sign_in_as("CLIENT")
    _database_at(monkeypatch, _closed_port())
    started = time.perf_counter()
    r = api.get("/api/v1/me")
    assert time.perf_counter() - started < 4.0
    _assert_unavailable(r)


def test_postgres_down_unknown_cookie_and_public_page_503(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unknown cookie makes the session middleware ask the database: the error is raised
    there, outside the routes, and must still carry the request id."""
    _database_at(monkeypatch, _closed_port())
    with _fresh_client_with("A" * 43) as other:
        _assert_unavailable(other.get("/api/v1/me"))
    _assert_unavailable(api.get("/api/v1/public/projects"))


def test_postgres_recovers_without_a_restart(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    api.sign_in_as("CLIENT")
    _database_at(monkeypatch, _closed_port())
    assert api.get("/api/v1/me").status_code == 503
    _database_at(monkeypatch, None)
    r = api.get("/api/v1/me")
    assert r.status_code == 200, r.text


async def test_a_connection_lost_mid_transaction_is_an_outage_not_a_500() -> None:
    """Postgres going away under an open transaction (a chaos run's `postgres-restart`, D496):
    the error must stay the driver's, so it becomes a 503. Before the fix the cache tracker's
    rollback hook asked the invalidated connection for its info, and that `PendingRollbackError`
    replaced the real error: every request in the outage was a 500."""
    from app.core.dependency_errors import classify  # noqa: PLC0415

    caught: BaseException | None = None
    try:
        async with open_session(DbContext.system(), job=True) as db:
            pid = await db.scalar(text("SELECT pg_backend_pid()"))
            await db.execute(text("SELECT count(*) FROM skills"))  # inside a transaction now
            # Another session of the same role may end it (as a server shutdown would).
            async with open_session(DbContext.system(), job=True) as killer:
                await killer.execute(text("SELECT pg_terminate_backend(:p)"), {"p": pid})
            await db.execute(text("SELECT 1"))
    except Exception as exc:  # which error it is, is the point of the test
        caught = exc
    assert caught is not None
    assert type(caught).__name__ != "PendingRollbackError", repr(caught)
    assert classify(caught) == "database", repr(caught)
    # And the pool hands out a working connection again (no restart).
    async with open_session(DbContext.system(), job=True) as db:
        assert await db.scalar(text("SELECT 1")) == 1
