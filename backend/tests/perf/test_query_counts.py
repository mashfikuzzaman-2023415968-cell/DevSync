"""Reads at a fixed number of SQL statements (spec §15.1 "no N+1", D456; Phase 15 item 5).

Each list endpoint is read with 2 rows behind it and again with 20; the number of statements
(every engine counted: the caller's session and the SYSTEM reads) must not grow. The rows are
inserted as the migrator so the test measures reading only; everyone reads through the real API.

Also: the workspace's name lookup finds people by primary key (it read the whole users table
under RLS, 33 ms with 1,351 users, D492).

Modules driven: `app/services/tasks.py`, `monitoring.py`, `workspace.py`, `plan_changes.py`,
`marketplace.py`, `bids.py`, `notifications.py`, `admin_flags.py`, `admin_users.py`, `audit`.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine

from app.core import cache
from app.core.cache_scopes import SCOPES
from app.core.redis import forget_clients, get_cache_redis
from tests.helpers import Api, SeededUser
from tests.security.formation_world import BASE, _sql
from tests.security.workspace_world import act_as, reset_limits, started_project

pytestmark = [pytest.mark.perf, pytest.mark.api]

SMALL, LARGE = 2, 20


@contextmanager
def counting() -> Iterator[list[str]]:
    seen: list[str] = []

    def count(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", count)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", count)


def cold() -> None:
    """Every Redis cache cold, so the measured read runs its loader (from the test's own loop)."""

    async def run() -> None:
        await cache.invalidate_many(get_cache_redis(), SCOPES)

    try:
        asyncio.run(run())
    finally:
        forget_clients()


LAST: dict[str, list[str]] = {}  # each path's statements from its latest read, for failures


def statements(api: Api, path: str, *, rows: int | None = None) -> int:
    """Statements for one read of `path` with the Redis caches cold, after a first read that
    warms the process caches.
    `rows`: the list must hold at least this many items, so the read really covers them."""
    reset_limits(api)
    assert api.get(f"{BASE}{path}").status_code == 200, path
    cold()  # a cache hit runs no SQL: count what the loader does (D493)
    with counting() as seen:
        r = api.get(f"{BASE}{path}")
    assert r.status_code == 200, (path, r.text)
    assert seen, path  # the listener saw the request's statements
    if rows is not None:
        body = r.json()
        items = body if isinstance(body, list) else body.get("items", body.get("bids"))
        assert len(items) >= rows, (path, len(items))
    LAST[path] = list(seen)
    return len(seen)


def _many(url: str, stmt: str, rows: list[dict[str, Any]]) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text(stmt), rows)
    finally:
        engine.dispose()


def assert_flat(small: dict[str, int], large: dict[str, int]) -> None:
    # Never more statements with more rows (a warmer cache may make the second read cheaper).
    grew = {p: (small[p], large[p]) for p in small if large[p] > small[p]}
    repeated = {
        p: Counter(" ".join(s.split())[-220:] for s in LAST[p]).most_common(3) for p in grew
    }
    assert not grew, (
        f"statements grew with the rows (path: {SMALL} rows → {LARGE} rows): {grew}; "
        f"most repeated at {LARGE} rows: {repeated}"
    )


def measure(api: Api, paths: dict[str, int | None]) -> dict[str, int]:
    return {p: statements(api, p, rows=n) for p, n in paths.items()}


# --------------------------------------------------------------------------- the workspace


def _grow_workspace(url: str, w: dict[str, Any], upto: int, have: int) -> None:
    people = [w["lead"].user_id, w["member"].user_id, w["former"].user_id]
    now = datetime.now(UTC)
    tasks = [
        {"id": str(uuid.uuid4()), "pid": w["pid"], "m": w["m1"], "title": f"Task {n:03d}",
         "who": people[n % 3], "by": w["client"].user_id, "pos": f"a{n:04d}"}
        for n in range(have, upto)
    ]  # fmt: skip
    _many(url, "INSERT INTO tasks (id, project_id, milestone_id, title, assignee_id, "
               "estimate_hours, difficulty, position, created_by) VALUES "
               "(:id, :pid, :m, :title, :who, 2, 'EASY', :pos, :by)", tasks)  # fmt: skip
    _many(url, "INSERT INTO activity_events (id, project_id, type, entity_type, entity_id, "
               "actor_id, at) VALUES (gen_random_uuid(), :pid, 'task.moved', 'task', :id, "
               ":who, now())", tasks)  # fmt: skip
    changes = [
        {"pid": w["pid"], "m": w["m1"],
         "by": w["client"].user_id if n % 2 else w["lead"].user_id,
         "answered": w["lead"].user_id if n % 2 else w["client"].user_id,
         "due": now + timedelta(days=3)}
        for n in range(have, upto)
    ]  # fmt: skip
    _many(url, "INSERT INTO plan_change_requests (id, project_id, proposed_by, changes, status, "
               "kind, milestone_id, description, respond_by, responded_by, responded_at) VALUES "
               "(gen_random_uuid(), :pid, :by, '{}', 'WITHDRAWN', 'EXTEND_MILESTONE', :m, "
               "'Two more days for the integration tests.', :due, :answered, now())",
          changes)  # fmt: skip


def test_workspace_reads_do_not_grow_with_tasks_events_and_changes(
    api: Api, migration_url: str
) -> None:
    w = started_project(api, migration_url)  # signed in as the client
    pid, m1 = w["pid"], w["m1"]
    paths: dict[str, int | None] = {
        f"/projects/{pid}/tasks": None, f"/milestones/{m1}/tasks": None,
        f"/projects/{pid}/activity": None, f"/projects/{pid}/plan-changes": None,
        f"/projects/{pid}/dashboard": None, f"/projects/{pid}/risks": None,
    }  # fmt: skip

    def both(rows: int) -> tuple[dict[str, int], dict[str, int]]:
        sized = {p: (rows if p.endswith(("/tasks", "/activity", "/plan-changes")) else None)
                 for p in paths}  # fmt: skip
        act_as(api, w["client"])
        as_client = measure(api, sized)
        act_as(api, w["lead"])
        as_lead = measure(api, sized)
        return as_client, as_lead

    _grow_workspace(migration_url, w, SMALL, 0)
    client_small, lead_small = both(SMALL)
    _grow_workspace(migration_url, w, LARGE, SMALL)
    client_large, lead_large = both(LARGE)
    assert_flat(client_small, client_large)
    assert_flat(lead_small, lead_large)


def test_the_workspace_finds_people_by_primary_key(api: Api, migration_url: str) -> None:
    """The name lookup behind tasks and activity uses `pk_users` even with sequential scans
    off: `id = client OR id IN (members)` could only read the whole table (D492)."""
    w = started_project(api, migration_url)
    reset_limits(api)
    with counting() as seen:
        assert api.get(f"{BASE}/projects/{w['pid']}/tasks").status_code == 200
    lookup = [s for s in seen if "users.display_name" in s and "team_members" in s]
    assert len(lookup) == 1, lookup
    # asyncpg placeholders ($1, $2): PREPARE takes them as they are, with their types given.
    sql = re.sub(r"(\$\d+)::UUID", r"\1", lookup[0])
    team = re.search(r"team_members\.team_id = \$(\d+)", sql)
    assert team is not None, sql
    assert sorted(set(re.findall(r"\$(\d+)", sql))) == ["1", "2"], sql
    params = [w["team"], w["client"].user_id]
    if team.group(1) == "2":
        params.reverse()
    engine = create_engine(migration_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL enable_seqscan = off"))
            conn.exec_driver_sql(f"PREPARE people_q (uuid, uuid) AS {sql}")
            # Typed literals (the test's own ids, checked as UUIDs): EXPLAIN EXECUTE can't type
            # bound parameters.
            args = ", ".join(f"'{uuid.UUID(str(p))}'::uuid" for p in params)
            plan = "\n".join(
                r[0] for r in conn.exec_driver_sql(f"EXPLAIN EXECUTE people_q({args})")
            )  # fmt: skip
            conn.exec_driver_sql("DEALLOCATE people_q")
    finally:
        engine.dispose()
    assert "pk_users" in plan, plan
    assert "Seq Scan on users" not in plan, plan


# --------------------------------------------------------------------------- the marketplace


def _open_project(url: str, client: SeededUser, skill: str, n: int) -> tuple[str, str]:
    pid, slot = str(uuid.uuid4()), str(uuid.uuid4())
    _sql(url, "INSERT INTO projects (id, client_id, title, budget_paisa, deadline_days, "
              "team_size, status, bidding_deadline) VALUES (:pid, :client, :title, 1200000, 30, "
              "2, 'BIDDING', now() + interval '7 days')",
         pid=pid, client=client.user_id, title=f"Open project {n:03d}")  # fmt: skip
    _sql(
        url,
        "INSERT INTO project_slots (id, project_id, skill_id, label, count) "
        "VALUES (:slot, :pid, :skill, 'Developer', 2)",
        slot=slot,
        pid=pid,
        skill=skill,
    )
    return pid, slot


def _bid(pid: str, slot: str, dev: SeededUser) -> dict[str, Any]:
    return {"pid": pid, "slot": slot, "dev": dev.user_id}


BID_SQL = (
    "INSERT INTO bids (id, project_id, developer_id, slot_id, price_paisa, days_needed, "
    "hours_per_week_committed, status) VALUES (gen_random_uuid(), :pid, :dev, :slot, 500000, "
    "20, 20, 'ACTIVE')"
)


def test_marketplace_and_bid_reads_do_not_grow_with_projects_bids_and_clients(
    api: Api, migration_url: str
) -> None:
    """Every open project has its own client (the client filters work per client), the main
    developer bids on all of them, and every developer bids on the first one."""
    skill = _sql(migration_url, "SELECT id FROM skills WHERE active ORDER BY name LIMIT 1")[0][0]
    dev = api.seed("DEVELOPER")
    _sql(
        migration_url,
        "INSERT INTO developer_skills (id, user_id, skill_id, self_level) "
        "VALUES (gen_random_uuid(), :d, :s, 3) ON CONFLICT DO NOTHING",
        d=dev.user_id,
        s=skill,
    )
    projects: list[tuple[str, str]] = []
    bidders: list[SeededUser] = []
    owner: SeededUser | None = None

    def grow(upto: int) -> None:
        nonlocal owner
        rows = []
        for n in range(len(projects), upto):
            client = api.seed("CLIENT")
            owner = owner or client
            projects.append(_open_project(migration_url, client, skill, n))
            rows.append(_bid(*projects[-1], dev))
        first_pid, first_slot = projects[0]
        for _ in range(len(bidders), upto - 1):  # `dev` already bid on the first project
            bidders.append(api.seed("DEVELOPER"))
            rows.append(_bid(first_pid, first_slot, bidders[-1]))
        _many(migration_url, BID_SQL, rows)

    def read(rows: int) -> dict[str, int]:
        assert owner is not None
        act_as(api, dev)
        out = measure(api, {
            "/public/projects": rows, "/projects/search": rows,
            "/projects/search?client_min_projects=0&client_no_open_disputes=true": rows,
            "/projects/recommended": None, "/me/bids": rows,
        })  # fmt: skip
        act_as(api, owner)
        out |= measure(api, {f"/projects/{projects[0][0]}/bids": None})
        return out

    grow(SMALL)
    small = read(SMALL)
    grow(LARGE)
    assert_flat(small, read(LARGE))


# --------------------------------------------------------------------------- notifications


def test_notifications_do_not_grow_with_their_number(api: Api, migration_url: str) -> None:
    user = api.sign_in_as("DEVELOPER")

    def grow(n: int) -> None:
        _many(migration_url, "INSERT INTO notifications (id, user_id, type, title, body) "
                             "VALUES (gen_random_uuid(), :u, 'project.published', :t, 'Body')",
              [{"u": user.user_id, "t": f"Notice {i}"} for i in range(n)])  # fmt: skip

    grow(SMALL)
    small = measure(api, {"/notifications": SMALL})
    grow(LARGE - SMALL)
    assert_flat(small, measure(api, {"/notifications": LARGE}))


# --------------------------------------------------------------------------- admin lists


def test_admin_lists_do_not_grow_with_their_rows(api: Api, migration_url: str) -> None:
    people = [api.seed("DEVELOPER") for _ in range(LARGE)]
    api.sign_in_as("ADMIN")
    # Flags are append-only and the page holds 25, so earlier runs' flags would fill it and hide
    # a per-flag statement. This run's flags come after every existing one in the list's order
    # (created_at, id), and the read starts from the list's own cursor just before them.
    latest = _sql(migration_url, "SELECT max(created_at) FROM integrity_flags")[0][0]
    base = max(latest or datetime.now(UTC), datetime.now(UTC)) + timedelta(days=1)
    start = json.dumps([(base - timedelta(seconds=1)).isoformat(), str(uuid.UUID(int=0))])
    cursor = base64.urlsafe_b64encode(start.encode()).decode()
    flag_list = f"/admin/flags?status=CONFIRMED&rule=OUTLIER&cursor={cursor}"
    made: list[int] = [0]

    def flags(upto: int) -> None:
        rows = [{"u": people[i].user_id, "k": f"perf-{uuid.uuid4()}",
                 "at": base + timedelta(seconds=i)} for i in range(made[0], upto)]  # fmt: skip
        _many(
            migration_url,
            "INSERT INTO integrity_flags (id, rule, subject_type, subject_ids, subject_key, "
            "details, created_at, last_seen_at, status, decided_at, reason) VALUES "
            "(gen_random_uuid(), 'OUTLIER', 'USER', ARRAY[CAST(:u AS uuid)], :k, '{}', :at, "
            "now(), 'CONFIRMED', now(), 'Checked by hand against the review history.')",
            rows,
        )
        made[0] = upto

    def read(n: int) -> dict[str, int]:
        return measure(api, {flag_list: n, "/admin/users": None, "/admin/audit": None})

    flags(SMALL)
    small = read(SMALL)
    reset_limits(api)
    shown = len(api.get(f"{BASE}{flag_list}").json()["items"])
    assert shown == SMALL, f"{shown} flags on the page: the comparison would prove nothing"
    flags(LARGE)
    assert_flat(small, read(LARGE))
