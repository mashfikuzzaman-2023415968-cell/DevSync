"""Each cached loader reads only the tables its scope lists (D482, D493).

A cache is invalidated by writes to the tables in `core/cache_scopes.SCOPES`; a loader that
read an unlisted table would serve stale data after a write there. For every cached read, the
statements that run only on a miss (a cold read minus a warm one) are parsed for the tables they
read, SQL functions expanded to the tables their bodies read, and compared with the scope.
Also: signed-in cached reads still answer `no-store` and never carry an ETag (D455).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.core.cache_scopes import READ_LIVE, ROW_SCOPES, SCOPES
from tests.api.test_cache_rows import _developer, anon_get, bump
from tests.helpers import Api
from tests.security.formation_world import BASE, _publish, _sql
from tests.security.workspace_world import act_as, reset_limits

pytestmark = pytest.mark.api

MIGRATIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"
_READ = re.compile(r"\b(?:FROM|JOIN)\s+\"?([a-z_][a-z0-9_]*)\b\"?(?!\s*\()", re.I)
_CALL = re.compile(r"\b([a-z_][a-z0-9_]*)\s*\(", re.I)


def _function_bodies() -> dict[str, str]:
    src = "".join(p.read_text(encoding="utf-8") for p in sorted(MIGRATIONS.glob("*.py")))
    out: dict[str, str] = {}
    pattern = r"CREATE (?:OR REPLACE )?FUNCTION\s+([a-z_0-9.]+)\s*\((.*?)\$(\w*)\$(.*?)\$\3\$"
    for m in re.finditer(pattern, src, re.S | re.I):
        out[m.group(1).lower()] = m.group(4)
    return out


BODIES = _function_bodies()


def tables_read(sql: str, seen: frozenset[str] = frozenset()) -> set[str]:
    """Tables a statement reads, through any SQL functions it calls (recursively)."""
    tables = {t.lower() for t in _READ.findall(sql)}
    for name in {n.lower() for n in _CALL.findall(sql)} & BODIES.keys() - seen:
        tables |= tables_read(BODIES[name], seen | {name})
    return tables - {"lateral", "unnest", "select", "jsonb_array_elements"}


@contextmanager
def capture() -> Iterator[list[str]]:
    seen: list[str] = []

    def keep(_c: Any, _cur: Any, statement: str, *_rest: Any) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", keep)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", keep)


def loader_tables(scope: str, read: Callable[[], Any]) -> set[str]:
    bump(scope)
    with capture() as cold:
        assert read().status_code == 200
    with capture() as warm:
        assert read().status_code == 200
    extra = Counter(cold) - Counter(warm)
    assert extra, f"{scope}: the warm read ran every statement again (no cache hit?)"
    out: set[str] = set()
    for statement in extra.elements():
        out |= tables_read(statement)
    return out


def test_every_loader_reads_only_its_scope_tables(api: Api, api2: Api, migration_url: str) -> None:
    owner = api.sign_in_as("CLIENT")
    pid, slot = _publish(api)
    skill = _sql(migration_url, "SELECT skill_id FROM project_slots WHERE id = :s", s=slot)[0][0]
    dev = _developer(api2)
    api2.put(f"{BASE}/me/skills", json={"skills": [{"skill_id": str(skill), "self_level": 4}]})
    _sql(
        migration_url,
        "INSERT INTO reputation_snapshots (developer_id, omega, x, xm, beta, mu, t, c, p, "
        "completed_projects, distinct_clients) VALUES (:u, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, "
        "0.5, 3, 2) ON CONFLICT (developer_id) DO NOTHING",
        u=dev.user_id,
    )

    def as_owner(path: str) -> Callable[[], Any]:
        def go() -> Any:
            reset_limits(api)
            act_as(api, owner)
            return api.get(f"{BASE}{path}")

        return go

    def as_dev(path: str) -> Callable[[], Any]:
        return lambda: api2.get(f"{BASE}{path}")

    reads: list[tuple[str, Callable[[], Any]]] = [
        ("public-projects", lambda: anon_get(api, "/public/projects?limit=100")),
        ("public-project", lambda: anon_get(api, f"/public/projects/{pid}")),
        ("skills", as_dev("/skills")),
        ("developer-public", lambda: anon_get(api, f"/public/developers/{dev.user_id}")),
        ("developer-public", as_owner(f"/public/developers/{dev.user_id}")),
        ("developer-reputation", as_owner(f"/developers/{dev.user_id}/reputation")),
        ("client-public", as_dev(f"/clients/{owner.user_id}/profile")),
        ("recommended", as_dev("/projects/recommended")),
    ]
    problems = {}
    for scope, read in reads:
        row_scoped = {t for t, (_, key) in ROW_SCOPES.items() if key.split(":")[0] == scope}
        allowed = SCOPES[scope] | row_scoped | READ_LIVE.get(scope, frozenset())
        unlisted = loader_tables(scope, read) - allowed
        if unlisted:
            problems[scope] = sorted(unlisted)
    assert not problems, f"loaders read tables their scope doesn't list: {problems}"


@pytest.mark.parametrize("path", ["/skills", "/projects/recommended", "/me/developer-profile"])
def test_signed_in_cached_reads_stay_no_store(api: Api, path: str) -> None:
    api.sign_in_as("DEVELOPER")
    for _ in range(2):  # a miss, then a hit
        r = api.get(f"{BASE}{path}")
        assert r.status_code == 200, r.text
        assert r.headers["cache-control"] == "no-store"
        assert "etag" not in r.headers
