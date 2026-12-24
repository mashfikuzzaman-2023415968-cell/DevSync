"""The policy gate (spec §25.4.5; D415, D422): every write route is in exactly one table, every
gated one refuses a person who hasn't accepted, and every free one still works for them.

Routes come from the OpenAPI document and roles from the authorization matrix, so a new route
can't be forgotten. Modules driven: `app/core/policy_gate.py`, `app/api/deps.py`,
`app/services/policies.py`.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.policy_gate import FREE, GATED, SAFE_METHODS, is_gated
from tests.helpers import POLICY_VERSIONS, Api
from tests.security.formation_world import BASE
from tests.security.policy_world import ACCEPT
from tests.security.test_authz_matrix import (
    _LAST,
    ADMIN,
    BODIES,
    CLIENT,
    DEV,
    EVERYONE,
    MATRIX,
    PATH_PARAM,
    _code,
    _openapi_routes,
)

pytestmark = [pytest.mark.security, pytest.mark.api]
ROLES = {CLIENT: "CLIENT", DEV: "DEVELOPER", ADMIN: "ADMIN"}
REFUSED = "POLICY_ACCEPTANCE_REQUIRED"


def test_every_write_route_is_gated_or_free() -> None:
    writes = {(m, p) for m, p in _openapi_routes() if m not in SAFE_METHODS}
    assert writes - GATED - FREE == set(), "add the route to one table in core/policy_gate.py"
    assert (GATED | FREE) - writes == set(), "the table names a route that is gone"


def test_an_unlisted_write_is_gated_and_reading_never_is() -> None:
    assert is_gated("POST", f"{BASE}/something/new")
    assert is_gated("delete", f"{BASE}/something/new")
    assert not is_gated("GET", f"{BASE}/projects")
    assert not is_gated("POST", f"{BASE}/me/export")


def test_every_admin_write_is_gated() -> None:
    assert {p for _, p in FREE if "/admin" in p} == set()


@pytest.mark.parametrize("role", list(ROLES))
def test_without_an_acceptance(api: Api, role: str) -> None:
    """Every gated write is refused by the gate itself, and no free write or GET ever is."""
    api.sign_in_as(ROLES[role], accept_policies=False)
    failures = []
    reads = [k for k in MATRIX if k[0] == "GET"]
    routes = [k for k in [*sorted(GATED), *sorted(FREE - _LAST), *reads] if role in MATRIX[k][0]]
    assert len(routes) > 60
    for i, (method, path) in enumerate(routes):
        if i % 20 == 0:  # one address sends every request: keep under the per-IP limits
            api.get("/api/v1/__test__/ratelimits/reset")
        if (method, path) == ("POST", f"{BASE}/me/policy-acceptances"):
            continue  # it would open the gate: checked below
        url = PATH_PARAM.sub(lambda _m: str(uuid.uuid4()), path.replace("{seq}", "1"))
        r = api.request(method, url, json=BODIES.get((method, path)))
        code = _code(r) if r.status_code >= 400 else None
        signed_in = MATRIX[method, path][0] == EVERYONE or (
            code not in ("UNAUTHENTICATED", "SESSION_EXPIRED")
        )
        if (code == REFUSED) != ((method, path) in GATED) or not signed_in:
            failures.append(f"{method} {path} -> {r.status_code} {code}")
    assert not failures, failures

    r = api.post(f"{BASE}/me/policy-acceptances", json={"versions": POLICY_VERSIONS, **ACCEPT})
    assert r.status_code == 200
    for method, path in [k for k in sorted(GATED) if role in MATRIX[k][0]][:15]:
        url = PATH_PARAM.sub(lambda _m: str(uuid.uuid4()), path)
        r = api.request(method, url, json=BODIES.get((method, path)))
        assert r.status_code < 400 or _code(r) != REFUSED, (method, path)
