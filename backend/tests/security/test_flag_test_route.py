"""`POST /__test__/integrity/flags` (Phase 12's E2E; D264 item 1, D272): it raises an open flag
the way the scan does, R1 on exactly two users or R3 on a circle of 2–5 (each rates the next);
a repeat returns the same open flag; anything else is 422; and the admin queue lists it."""

from __future__ import annotations

from typing import Any

from tests.helpers import Api
from tests.security.formation_world import BASE

ROUTE = f"{BASE}/__test__/integrity/flags"


def test_the_flag_route_raises_one_open_flag_as_the_scan_would(api: Api, api2: Api) -> None:
    a, b, c = (api.seed("DEVELOPER").user_id for _ in range(3))
    for bad in (
        {"rule": "R1", "user_ids": [a, b, c]},
        {"rule": "R1", "user_ids": [a, a]},
        {"rule": "R3", "user_ids": [a]},
        {"rule": "R2", "user_ids": [a, b]},
        {"rule": "R3", "user_ids": [a, b, c], "extra": 1},
    ):
        assert api.post(ROUTE, json=bad).status_code == 422, bad
    first = api.post(ROUTE, json={"rule": "R3", "user_ids": [a, b, c]})
    assert first.status_code == 201, first.text
    again = api.post(ROUTE, json={"rule": "R3", "user_ids": [c, a, b]})
    assert again.json() == {"id": first.json()["id"], "created": False}

    api2.sign_in_as("ADMIN")
    flag: dict[str, Any] = api2.get(f"{BASE}/admin/flags/{first.json()['id']}").json()
    assert (flag["flag"]["rule"], flag["flag"]["status"]) == ("R3", "OPEN")
    assert flag["details"]["size"] == 3
    assert sorted(map(tuple, flag["details"]["edges"])) == sorted([(a, b), (b, c), (c, a)])
    r1 = api.post(ROUTE, json={"rule": "R1", "user_ids": [a, b]})
    assert (r1.status_code, r1.json()["created"]) == (201, True)
