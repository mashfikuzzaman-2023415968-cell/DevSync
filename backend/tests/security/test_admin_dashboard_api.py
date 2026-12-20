"""The admin dashboard through the API (spec §13.5 screen 43; D280): hidden from everyone else
(404); its numbers are consistent (the worker distribution adds up to the active developers, the
newcomer places never exceed the places, Gini and the share lie in [0, 1]); a new developer is
counted at once, as a newcomer; nothing in it names a person.

Modules driven: `app/api/v1/admin_dashboard.py`, `app/services/admin_dashboard.py`.
"""

from __future__ import annotations

import json

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE

pytestmark = [pytest.mark.security, pytest.mark.api]


def test_the_dashboard_counts_add_up_and_follow_a_new_developer(api: Api, api2: Api) -> None:
    api.sign_in_as("CLIENT")
    assert api.get(f"{BASE}/admin/dashboard").status_code == 404

    api2.sign_in_as("ADMIN")
    first = api2.get(f"{BASE}/admin/dashboard")
    assert first.status_code == 200, first.text
    d = first.json()
    assert d["workers"]["newcomers"] + d["workers"]["experienced"] == d["counts"]["developers"]
    f = d["fairness"]
    assert f["days"] == 90
    assert 0 <= f["newcomer_places"] <= f["places"]
    for share in (f["newcomer_share"], f["gini"]):
        assert share is None or 0 <= share <= 1
    assert len(d["alerts"]) <= 5
    assert "@" not in json.dumps(d)  # aggregates only: no email, no name of a person

    api.seed("DEVELOPER")
    after = api2.get(f"{BASE}/admin/dashboard").json()
    assert after["counts"]["developers"] == d["counts"]["developers"] + 1
    assert after["workers"]["newcomers"] == d["workers"]["newcomers"] + 1
    assert api2.get(f"{BASE}/admin/dashboard", params={"x": "1"}).status_code in (200, 400)
