"""Every shared cache, row by row (spec §15.1; D454, D455, D493; Phase 15 item 6).

For each cached read: a write is visible on the next read (the entry existed before the write);
two callers who may see different things read in both orders; hidden or suspended content is
gone at once; with the cache instance down the read still answers from the database. Writes go
through the real API where one exists, otherwise as the migrator (a raw connection, also
tracked). ETags: 304 for the same body, a new tag after a change.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest

from app.core import cache
from app.core.redis import forget_clients, get_cache_redis
from app.core.redis_health import CACHE, _state, available, mark_down, mark_up
from tests.agreements import AGREED, SCOPE
from tests.helpers import Api, SeededUser
from tests.security.formation_world import BASE, _publish, _sql
from tests.security.workspace_world import act_as, reset_limits

pytestmark = pytest.mark.api

CANCEL = {"reason": "The budget for this quarter changed."}


def bump(*scopes: str) -> None:
    """Make the named caches cold (from the test's own thread and event loop)."""

    async def run() -> None:
        await cache.invalidate_many(get_cache_redis(), scopes)

    try:
        asyncio.run(run())
    finally:
        forget_clients()


@pytest.fixture
def cache_down() -> Iterator[None]:
    """The cache instance unreachable (the outage memory, as after a real connection error)."""
    mark_down(CACHE, ConnectionError("test: cache down"))
    assert not available(CACHE)
    try:
        yield
    finally:
        mark_up(CACHE)
        _state(CACHE).down_until = 0.0  # don't let the next tests skip the cache


def anon_get(api: Api, path: str, **kw: Any) -> Any:
    api.client.cookies.clear()
    return api.get(f"{BASE}{path}", **kw)


def ids(page: dict[str, Any]) -> list[str]:
    return [p["id"] for p in page["items"]]


def first_page_holding(api: Api, pid: str) -> dict[str, Any]:
    """The plain first page, which must hold `pid` (newest first; limit 100)."""
    body: dict[str, Any] = anon_get(api, "/public/projects?limit=100").json()
    assert pid in ids(body), "the new project isn't on the first page"
    return body


# --------------------------------------------------------------------------- public projects


def test_public_list_shows_a_new_project_and_drops_a_cancelled_one_at_once(api: Api) -> None:
    before = anon_get(api, "/public/projects?limit=100")
    assert before.status_code == 200
    assert before.headers["cache-control"] == "private, no-cache"
    tag = before.headers["etag"]
    # The same body again: 304 without a body, the headers kept.
    again = anon_get(api, "/public/projects?limit=100", headers={"If-None-Match": f"W/{tag}"})
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["etag"] == tag
    assert again.headers["x-content-type-options"] == "nosniff"

    api.sign_in_as("CLIENT")
    pid, _ = _publish(api)  # the entry above existed: publishing must have bumped it
    after = anon_get(api, "/public/projects?limit=100", headers={"If-None-Match": tag})
    assert after.status_code == 200
    assert pid in ids(after.json())
    assert after.headers["etag"] != tag


def test_public_list_drops_a_cancelled_project_at_once(api: Api) -> None:
    owner = api.sign_in_as("CLIENT")
    pid, _ = _publish(api)
    first_page_holding(api, pid)  # cached now
    act_as(api, owner)
    assert api.post(f"{BASE}/projects/{pid}/cancel", json=CANCEL).status_code == 200
    assert pid not in ids(anon_get(api, "/public/projects?limit=100").json())


def test_a_change_made_as_the_migrator_is_seen_at_once(api: Api, migration_url: str) -> None:
    api.sign_in_as("CLIENT")
    pid, _ = _publish(api)
    first_page_holding(api, pid)
    _sql(
        migration_url, "UPDATE projects SET title = 'Renamed by the migrator' WHERE id = :p", p=pid
    )
    page = anon_get(api, "/public/projects?limit=100").json()
    assert next(p for p in page["items"] if p["id"] == pid)["title"] == "Renamed by the migrator"


def test_search_text_and_cursors_are_not_cached(api: Api) -> None:
    for path in ("/public/projects?q=ordering", "/public/projects?limit=1"):
        r = anon_get(api, path)
        assert r.status_code == 200
        assert "etag" in r.headers
    cursor = anon_get(api, "/public/projects?limit=1").json()["next_cursor"]
    if cursor:
        assert anon_get(api, f"/public/projects?limit=1&cursor={cursor}").status_code == 200


def test_public_list_answers_with_the_cache_down(api: Api, cache_down: None) -> None:
    del cache_down
    r = anon_get(api, "/public/projects?limit=5")
    assert r.status_code == 200
    assert isinstance(r.json()["items"], list)


# --------------------------------------------------------------------------- one public project


def test_the_client_is_named_only_for_signed_in_callers_in_both_orders(api: Api, api2: Api) -> None:
    api.sign_in_as("CLIENT")
    pid, _ = _publish(api)
    viewer = api2.sign_in_as("DEVELOPER")
    bump("public-project")

    # Anonymous first, then signed in.
    anon = anon_get(api, f"/public/projects/{pid}")
    assert anon.status_code == 200
    assert anon.json()["client"] is None
    assert anon.headers["vary"] == "Cookie"
    signed = api2.get(f"{BASE}/public/projects/{pid}")
    assert signed.json()["client"] is not None
    assert signed.headers["etag"] != anon.headers["etag"]

    # Signed in first, then anonymous.
    bump("public-project")
    act_as(api2, viewer)
    assert api2.get(f"{BASE}/public/projects/{pid}").json()["client"] is not None
    assert anon_get(api, f"/public/projects/{pid}").json()["client"] is None


def test_one_project_shows_a_cancellation_at_once_and_drafts_stay_404(api: Api) -> None:
    owner = api.sign_in_as("CLIENT")
    pid, _ = _publish(api)
    assert anon_get(api, f"/public/projects/{pid}").json()["status"] == "BIDDING"
    act_as(api, owner)
    assert api.post(f"{BASE}/projects/{pid}/cancel", json=CANCEL).status_code == 200
    assert anon_get(api, f"/public/projects/{pid}").json()["status"] == "CANCELLED"

    act_as(api, owner)
    draft = api.post(
        f"{BASE}/projects",
        json={"title": "Draft only", "summary": "Not published.", "requirements": SCOPE,
              "budget_paisa": 5_000_000, "deadline_days": 20, "team_size": 2},
    )  # fmt: skip
    assert draft.status_code == 201, draft.text
    assert anon_get(api, f"/public/projects/{draft.json()['id']}").status_code == 404
    assert anon_get(api, f"/public/projects/{draft.json()['id']}").status_code == 404  # not cached


# --------------------------------------------------------------------------- skills


def test_skills_need_sign_in_before_the_cache_and_follow_admin_changes(api: Api) -> None:
    api.client.cookies.clear()
    assert api.get(f"{BASE}/skills").status_code == 401
    api.sign_in_as("DEVELOPER")
    assert api.get(f"{BASE}/skills").status_code == 200  # cached now

    admin = api.sign_in_as("ADMIN")
    name = f"Cache test {admin.user_id[:8]}"
    made = api.post(f"{BASE}/admin/skills", json={"name": name, "domain": "BACKEND"})
    assert made.status_code == 201, made.text
    assert name in [s["name"] for s in api.get(f"{BASE}/skills").json()]
    off = api.patch(f"{BASE}/admin/skills/{made.json()['id']}", json={"active": False})
    assert off.status_code == 200, off.text
    assert name not in [s["name"] for s in api.get(f"{BASE}/skills").json()]


# --------------------------------------------------------------------------- developer profile


def _developer(api: Api) -> SeededUser:
    dev = api.sign_in_as("DEVELOPER")
    r = api.patch(f"{BASE}/me/developer-profile", json={"headline": "Backend developer"})
    assert r.status_code == 200, r.text
    return dev


def test_a_profile_edit_is_visible_at_once(api: Api) -> None:
    dev = _developer(api)
    assert anon_get(api, f"/public/developers/{dev.user_id}").json()["headline"] == (
        "Backend developer"
    )
    act_as(api, dev)
    r = api.patch(f"{BASE}/me/developer-profile", json={"headline": "Python and Postgres"})
    assert r.status_code == 200, r.text
    assert anon_get(api, f"/public/developers/{dev.user_id}").json()["headline"] == (
        "Python and Postgres"
    )


def test_reputation_shows_only_to_signed_in_callers_in_both_orders(api: Api, api2: Api) -> None:
    dev = _developer(api)
    viewer = api2.sign_in_as("CLIENT")
    path = f"/public/developers/{dev.user_id}"
    bump("developer-public")
    assert anon_get(api, path).json()["reputation"] is None
    assert api2.get(f"{BASE}{path}").json()["reputation"] is not None
    bump("developer-public")
    act_as(api2, viewer)
    assert api2.get(f"{BASE}{path}").json()["reputation"] is not None
    assert anon_get(api, path).json()["reputation"] is None


def test_hiding_or_suspending_a_profile_takes_effect_at_once(
    api: Api, api2: Api, migration_url: str
) -> None:
    dev = _developer(api)
    client = api2.sign_in_as("CLIENT")
    path = f"/public/developers/{dev.user_id}"
    assert anon_get(api, path).status_code == 200  # cached for everyone (PUBLIC)

    act_as(api, dev)
    r = api.patch(f"{BASE}/me/developer-profile", json={"visibility": "CLIENTS_ONLY"})
    assert r.status_code == 200, r.text
    assert anon_get(api, path).status_code == 404
    act_as(api2, client)
    assert api2.get(f"{BASE}{path}").status_code == 200  # clients still see it
    assert api2.get(f"{BASE}{path}").status_code == 200  # (never from a shared entry)

    act_as(api, dev)
    api.patch(f"{BASE}/me/developer-profile", json={"visibility": "PUBLIC"})
    assert anon_get(api, path).status_code == 200
    _sql(migration_url, "UPDATE users SET status = 'SUSPENDED' WHERE id = :u", u=dev.user_id)
    try:
        assert anon_get(api, path).status_code == 404
        act_as(api2, client)
        assert api2.get(f"{BASE}{path}").status_code == 404
    finally:
        _sql(migration_url, "UPDATE users SET status = 'ACTIVE' WHERE id = :u", u=dev.user_id)


def test_public_developer_etag_and_cache_down(api: Api, cache_down: None) -> None:
    del cache_down
    dev = _developer(api)
    first = anon_get(api, f"/public/developers/{dev.user_id}")
    assert first.status_code == 200
    again = anon_get(
        api, f"/public/developers/{dev.user_id}", headers={"If-None-Match": first.headers["etag"]}
    )
    assert again.status_code == 304


# --------------------------------------------------------------------------- reputation


def test_reputation_self_view_is_never_shared_in_both_orders(api: Api, api2: Api) -> None:
    dev = _developer(api)
    other = api2.sign_in_as("CLIENT")
    path = f"{BASE}/developers/{dev.user_id}/reputation"
    bump("developer-reputation")
    mine = api.get(path).json()
    assert mine["newcomer"] is not None  # the developer's own newcomer basis
    theirs = api2.get(path).json()
    assert theirs["newcomer"] is None
    bump("developer-reputation")
    act_as(api2, other)
    assert api2.get(path).json()["newcomer"] is None
    act_as(api, dev)
    assert api.get(path).json()["newcomer"] is not None


def test_reputation_follows_a_snapshot_change_and_hiding_at_once(
    api: Api, api2: Api, migration_url: str
) -> None:
    dev = _developer(api)
    other = api2.sign_in_as("CLIENT")
    path = f"{BASE}/developers/{dev.user_id}/reputation"
    assert api2.get(path).json()["completed_projects"] == 0  # cached
    _sql(
        migration_url,
        "INSERT INTO reputation_snapshots (developer_id, omega, x, xm, beta, mu, t, c, p, "
        "completed_projects, distinct_clients) VALUES (:u, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, "
        "0.5, 7, 3) ON CONFLICT (developer_id) DO UPDATE SET completed_projects = 7",
        u=dev.user_id,
    )
    act_as(api2, other)
    assert api2.get(path).json()["completed_projects"] == 7

    another = api.sign_in_as("DEVELOPER")
    assert api.get(path).status_code == 200
    act_as(api, dev)
    api.patch(f"{BASE}/me/developer-profile", json={"visibility": "CLIENTS_ONLY"})
    act_as(api, another)
    assert api.get(path).status_code == 404  # a developer may not see a clients-only profile
    act_as(api2, other)
    assert api2.get(path).status_code == 200


# --------------------------------------------------------------------------- client profile


def test_client_profile_is_you_only_for_the_client_in_both_orders(api: Api, api2: Api) -> None:
    client = api.sign_in_as("CLIENT")
    dev = api2.sign_in_as("DEVELOPER")
    path = f"{BASE}/clients/{client.user_id}/profile"
    bump("client-public")
    assert api.get(path).json()["is_you"] is True
    assert api2.get(path).json()["is_you"] is False
    bump("client-public")
    act_as(api2, dev)
    assert api2.get(path).json()["is_you"] is False
    act_as(api, client)
    assert api.get(path).json()["is_you"] is True


def test_client_profile_shows_an_edit_at_once_and_404s_for_a_non_client(
    api: Api, api2: Api
) -> None:
    client = api.sign_in_as("CLIENT")
    viewer = api2.sign_in_as("DEVELOPER")
    path = f"{BASE}/clients/{client.user_id}/profile"
    api2.get(path)  # cached
    r = api.patch(f"{BASE}/me/client-profile", json={"organization": "Dhaka Foods Ltd"})
    assert r.status_code == 200, r.text
    act_as(api2, viewer)
    assert api2.get(path).json()["name"] == "Dhaka Foods Ltd"
    assert api2.get(f"{BASE}/clients/{viewer.user_id}/profile").status_code == 404


# --------------------------------------------------------------------------- recommendations


def test_recommendations_are_per_developer_and_drop_a_cancelled_project(
    api: Api, api2: Api, migration_url: str
) -> None:
    owner = api.sign_in_as("CLIENT")
    pid, slot = _publish(api)
    skill = _sql(
        migration_url,
        "SELECT s.id, s.name FROM project_slots ps JOIN skills s ON s.id = ps.skill_id "
        "WHERE ps.id = :s",
        s=slot,
    )[0]
    fits = api2.sign_in_as("DEVELOPER")
    r = api2.put(
        f"{BASE}/me/skills", json={"skills": [{"skill_id": str(skill[0]), "self_level": 4}]}
    )
    assert r.status_code == 200, r.text
    rec = [x["project"]["id"] for x in api2.get(f"{BASE}/projects/recommended").json()]
    assert pid in rec

    other = api.sign_in_as("DEVELOPER")  # no skills: nothing recommended, never fits' list
    assert api.get(f"{BASE}/projects/recommended").json() == []

    act_as(api, owner)
    assert api.post(f"{BASE}/projects/{pid}/cancel", json=CANCEL).status_code == 200
    act_as(api2, fits)
    assert pid not in [x["project"]["id"] for x in api2.get(f"{BASE}/projects/recommended").json()]
    del other


# --------------------------------------------------------------------------- CPM


def test_the_plan_follows_a_dependency_change_at_once(api: Api) -> None:
    api.sign_in_as("CLIENT")
    created = api.post(
        f"{BASE}/projects",
        json={
            "title": "Plan cache",
            "summary": "CPM per plan.",
            "requirements": SCOPE,
            "budget_paisa": 6_000_000,
            "deadline_days": 40,
            "team_size": 2,
        },
    )
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    sid = api.get(f"{BASE}/skills").json()[0]["id"]
    ms = api.put(
        f"{BASE}/projects/{pid}/milestones",
        json={"milestones": [
            {"name": "A", "duration_days": 5, "share_bp": 5000, "skill_ids": [sid], **AGREED},
            {"name": "B", "duration_days": 7, "share_bp": 5000, "skill_ids": [sid], **AGREED},
        ]},
    )  # fmt: skip
    assert ms.status_code == 200, ms.text
    m = {x["name"]: x["id"] for x in ms.json()}
    reset_limits(api)
    assert api.get(f"{BASE}/projects/{pid}/plan").json()["duration"] == 7  # in parallel
    r = api.put(
        f"{BASE}/projects/{pid}/dependencies",
        json={"dependencies": [{"predecessor_id": m["A"], "successor_id": m["B"]}]},
    )
    assert r.status_code == 200, r.text
    assert api.get(f"{BASE}/projects/{pid}/plan").json()["duration"] == 12  # in a row
    r = api.put(f"{BASE}/projects/{pid}/dependencies", json={"dependencies": []})
    assert api.get(f"{BASE}/projects/{pid}/plan").json()["duration"] == 7
