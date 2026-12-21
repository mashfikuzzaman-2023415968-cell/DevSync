"""Restricted mode and restrictions, route by route (spec §25.7.4; D386, D403).

Every route comes from the OpenAPI document, so a new one is closed to a suspended person until
it is listed. Modules driven: `app/core/restricted.py`, `app/core/auth_middleware.py`,
`app/api/deps.py`.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest

from app.core.fair_work_types import SanctionScope
from app.core.restricted import ALLOWED, ALLOWED_FINAL, SCOPE_OF, is_allowed, scope_of
from tests.helpers import Api
from tests.security.formation_world import BASE, _sql
from tests.security.sanction_world import admin_in, issue
from tests.security.test_authz_matrix import (
    _LAST,
    ADMIN,
    BODIES,
    CLIENT,
    DEV,
    MATRIX,
    PATH_PARAM,
    _code,
    _openapi_routes,
)

pytestmark = [pytest.mark.security, pytest.mark.api]
CLOSED = "ACCOUNT_SUSPENDED"
# Reading a stream doesn't end by itself; signing out ends the session the other checks use.
STREAMS = {("GET", f"{BASE}/notifications/stream"), ("GET", f"{BASE}/jobs/{{job_id}}/events")}
GONE_AFTER = _LAST | {("POST", f"{BASE}/me/delete"), ("POST", f"{BASE}/auth/login"),
                      ("POST", f"{BASE}/auth/login/totp")}  # fmt: skip


def _url(path: str) -> str:
    return PATH_PARAM.sub(lambda _m: str(uuid.uuid4()), path.replace("{seq}", "1"))


def _calls(api: Api, routes: list[tuple[str, str]]) -> dict[tuple[str, str], tuple[int, Any]]:
    out = {}
    for i, (method, path) in enumerate(routes):
        if i % 20 == 0:
            api.client.get(f"{BASE}/__test__/ratelimits/reset")
        r = api.request(method, _url(path), json=BODIES.get((method, path)))
        out[method, path] = (r.status_code, _code(r) if r.status_code >= 400 else None)
    return out


def test_the_lists_name_real_routes_only() -> None:
    routes = _openapi_routes()
    assert set(ALLOWED) - set(routes) == set()
    assert set(SCOPE_OF) - set(routes) == set()
    assert set(SCOPE_OF.values()) == set(SanctionScope)
    assert not {p for _m, p in ALLOWED if "/admin" in p}
    # A restriction never closes something a suspended person may still do.
    assert set(SCOPE_OF) & ALLOWED == set()
    # Export, deletion, the policies and their own case are never behind either.
    for route in (("POST", f"{BASE}/me/export"), ("POST", f"{BASE}/me/delete"),
                  ("GET", f"{BASE}/policies"), ("GET", f"{BASE}/me/sanctions"),
                  ("POST", f"{BASE}/disputes/{{dispute_id}}/statements"),
                  ("POST", f"{BASE}/disputes/{{dispute_id}}/appeals")):  # fmt: skip
        assert route in ALLOWED_FINAL, route


def test_paths_match_whole_and_only_for_their_method() -> None:
    case = f"{BASE}/disputes/{uuid.uuid4()}"
    assert is_allowed("GET", case, final=True)
    assert is_allowed("HEAD", case, final=True)
    assert not is_allowed("DELETE", case, final=False)
    for path in (f"{case}/", f"{case}/x", f"{case}/statements/../../projects", f"/x{case}",
                 f"{BASE}/me/", f"{BASE}/mex", f"{BASE}/ME", f"{BASE}/new-route"):  # fmt: skip
        assert not is_allowed("GET", path, final=False), path
    assert is_allowed("GET", f"{BASE}/notifications", final=False)
    assert not is_allowed("GET", f"{BASE}/notifications", final=True)
    assert scope_of("post", f"{BASE}/disputes") is SanctionScope.OPENING_CASES
    assert scope_of("GET", f"{BASE}/disputes") is None


@pytest.mark.parametrize("role", [CLIENT, DEV, ADMIN])
def test_every_route_for_a_suspended_person(
    api: Api, api2: Api, migration_url: str, role: str
) -> None:
    """Only the listed ones open; the rest answer 403 before anything else runs."""
    target = api.seed({CLIENT: "CLIENT", DEV: "DEVELOPER", ADMIN: "ADMIN"}[role])
    admin_in(api2, migration_url)
    issue(api2, target.user_id, "SUSPENSION")
    assert api.login(target).json()["restricted"] is True
    routes = [r for r in sorted(_openapi_routes()) if r not in STREAMS | GONE_AFTER]
    wrong = [
        f"{m} {p} -> {status} {code}"
        for (m, p), (status, code) in _calls(api, routes).items()
        if (code == CLOSED) != ((m, p) not in ALLOWED)
        or ((m, p) in ALLOWED and code in ("UNAUTHENTICATED", "SESSION_EXPIRED"))
    ]
    assert not wrong, wrong
    assert api.get(f"{BASE}/me").status_code == 200  # the session survived it all


def test_after_a_final_ban_only_the_way_out_is_left(
    api: Api, api2: Api, migration_url: str
) -> None:
    target = api.seed("DEVELOPER")
    admin_in(api2, migration_url, senior=True)
    ban = issue(api2, target.user_id, "BAN")
    _sql(migration_url, "UPDATE user_sanctions SET status = 'FINAL', final_at = now() WHERE id = "
                        ":s", s=ban["id"])  # fmt: skip
    assert api.login(target).json()["restricted"] is True
    routes = [r for r in sorted(ALLOWED) if r not in STREAMS | GONE_AFTER]
    got = _calls(api, routes)
    wrong = [f"{r} -> {v}" for r, v in got.items() if (v[1] == CLOSED) != (r not in ALLOWED_FINAL)]
    assert not wrong, wrong
    assert api.get(f"{BASE}/me").json()["status"] == "SUSPENDED"
    r = api.post(f"{BASE}/me/delete", json={"password": target.password, "confirm": "DELETE"})
    assert r.status_code < 300, r.text


@pytest.mark.parametrize("scope", list(SanctionScope))
def test_a_restriction_closes_its_routes_and_no_other(
    api: Api, api2: Api, migration_url: str, scope: SanctionScope
) -> None:
    """For each role that may call a scoped route, only this scope's answer `RESTRICTED`."""
    admin_in(api2, migration_url)
    for role, name in ((CLIENT, "CLIENT"), (DEV, "DEVELOPER")):
        api.client.cookies.clear()
        target = api.sign_in_as(name)
        issue(api2, target.user_id, "RESTRICTION", scopes=[scope.value], days=5)
        routes = [r for r in sorted(SCOPE_OF) if role in MATRIX[r][0]]
        for route, (status, code) in _calls(api, routes).items():
            assert (code == "RESTRICTED") == (SCOPE_OF[route] is scope), (route, status, code)


def test_an_ended_restriction_no_longer_holds_even_before_the_job_runs(
    api: Api, api2: Api, migration_url: str
) -> None:
    target = api.sign_in_as("CLIENT")
    admin_in(api2, migration_url)
    row = issue(api2, target.user_id, "RESTRICTION", scopes=["OPENING_CASES"], days=1)
    route = ("POST", f"{BASE}/disputes")
    assert _calls(api, [route])[route][1] == "RESTRICTED"
    _sql(migration_url, "ALTER TABLE user_sanctions DISABLE TRIGGER USER")
    _sql(migration_url, "UPDATE user_sanctions SET starts_at = now() - :d, ends_at = now() "
                        "WHERE id = :s", s=row["id"], d=timedelta(days=1))  # fmt: skip
    _sql(migration_url, "ALTER TABLE user_sanctions ENABLE TRIGGER USER")
    assert _calls(api, [route])[route][1] != "RESTRICTED"
