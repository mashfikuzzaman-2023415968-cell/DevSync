"""Developers' client filters (spec §25.3.7, D378): `app/services/marketplace.py`'s
`ClientFilter` and `app/services/search_preferences.py`. They narrow one developer's list; every
client's project still takes bids."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _sql
from tests.security.test_marketplace_details import _project
from tests.security.workspace_world import reset_limits

pytestmark = [pytest.mark.security, pytest.mark.api]


@pytest.fixture
def market(api: Api, migration_url: str) -> dict[str, str]:
    """Four clients with one project each: strong, weak, with an open dispute, and new."""
    token = f"filter{uuid.uuid4().hex[:10]}"
    rows = {"strong": (4.5, 6, 0), "weak": (2.5, 2, 0), "disputed": (4.5, 6, 1), "new": None}
    for name, values in rows.items():
        api.client.cookies.clear()
        reset_limits(api)
        user = api.sign_in_as("CLIENT")
        _project(api, title=f"{name} {token}")
        if values is not None:
            _sql(migration_url, "INSERT INTO client_reputation (id, client_id, display_stars, "
                 "completed_projects, open_payment_disputes) VALUES (:i, :c, :s, :n, :d)",
                 i=str(uuid.uuid4()), c=user.user_id, s=values[0], n=values[1],
                 d=values[2])  # fmt: skip
    api.client.cookies.clear()
    reset_limits(api)
    api.sign_in_as("DEVELOPER")
    return {"q": token}


def found(api: Api, market: dict[str, str], **params: Any) -> set[str]:
    r = api.get(f"{BASE}/projects/search", params={**market, **params})
    assert r.status_code == 200, r.text
    return {i["title"].split()[0] for i in r.json()["items"]}


def test_filters_narrow_and_new_clients_stay_by_default(api: Api, market: dict[str, str]) -> None:
    everyone = {"strong", "weak", "disputed", "new"}
    assert found(api, market) == everyone
    assert found(api, market, client_min_rating="4.5") == {"strong", "disputed", "new"}
    assert found(api, market, client_min_rating="5") == {"new"}
    assert found(api, market, client_min_projects=3) == {"strong", "disputed", "new"}
    assert found(api, market, client_min_projects=0) == everyone
    assert found(api, market, client_no_open_disputes=True) == {"strong", "weak", "new"}
    assert found(api, market, include_new_clients=False) == {"strong", "weak", "disputed"}
    assert found(api, market, client_min_rating="3", client_no_open_disputes=True,
                 include_new_clients=False) == {"strong"}  # fmt: skip


def test_cards_show_the_stars_the_filter_uses(api: Api, market: dict[str, str]) -> None:
    items = api.get(f"{BASE}/projects/search", params=market).json()["items"]
    trust = {i["title"].split()[0]: i["client_trust"] for i in items}
    assert float(trust["strong"]["stars"]) == 4.5
    assert (trust["new"]["new_client"], trust["new"]["stars"]) == (True, None)
    assert "open_payment_disputes" not in trust["disputed"]  # the profile explains it, not a card
    api.client.cookies.clear()  # guests learn nothing about the client
    public = api.get(f"{BASE}/public/projects", params=market).json()["items"]
    assert len(public) == 4
    assert all(i["client_trust"] is None for i in public)


@pytest.mark.parametrize(
    "params",
    [{"client_min_rating": "0.5"}, {"client_min_rating": "5.5"}, {"client_min_rating": "4.2"},
     {"client_min_rating": "NaN"}, {"client_min_projects": -1}, {"client_min_projects": 51},
     {"include_new_clients": "maybe"}],
)  # fmt: skip
def test_filters_are_validated(api: Api, params: dict[str, Any]) -> None:
    api.sign_in_as("DEVELOPER")
    assert api.get(f"{BASE}/projects/search", params=params).status_code == 422


def test_preferences_are_saved_per_developer(api: Api, api2: Api) -> None:
    url = f"{BASE}/me/search-preferences"
    api.sign_in_as("DEVELOPER")
    default = {"client_min_rating": None, "client_min_projects": None,
               "client_no_open_disputes": False, "include_new_clients": True}  # fmt: skip
    assert api.get(url).json() == default
    mine = {"client_min_rating": 4.0, "client_no_open_disputes": True}
    assert api.put(url, json=mine).status_code == 200
    saved = api.get(url).json()
    assert float(saved["client_min_rating"]) == 4.0
    assert saved["client_no_open_disputes"] is True
    for bad in ({"client_min_rating": 4.2}, {"client_min_projects": 51}, {"user_id": "x"}):
        assert api.put(url, json=bad).status_code == 422
    api2.sign_in_as("DEVELOPER")
    assert api2.get(url).json() == default
