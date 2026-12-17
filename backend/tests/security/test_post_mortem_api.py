"""The post-mortem over HTTP (spec §10.2, §13.5 screen 41; D130, D181, D220, D233; FR-REP-3).

Covered: 409 INVALID_STATE before completion; 404 for outsiders; the client's budget reconciles
(funded = fees + paid to members + refunded, from the ledger); a member's response is the member
shape with only their own payments and nothing about a teammate's money (the D130 scan: no
`budget`, `reward`, `V_i`, `price`, `paid_to_members`); every completed member's reputation
change is listed with plain reasons; the review counts are there. The +2-day delay and its cause
come from forecast snapshots: `tests/unit/test_post_mortem_delays.py` and the Phase 11 E2E.

Modules driven: `app/services/post_mortem.py`, `app/schemas/post_mortem.py`,
`app/services/client_analytics.py`, `app/schemas/client_analytics.py`.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_reputation_update_api import completed, run_update  # noqa: F401
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.test_team_api import confirmed  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]
FORBIDDEN_FOR_MEMBERS = ("budget", "reward", "v_i", "price", "paid_to_members", "c_reward",
                         "funded_paisa", "refunded")  # fmt: skip


def test_the_post_mortem_waits_for_completion(api: Api, live: dict[str, Any]) -> None:  # noqa: F811
    r = api.get(f"{BASE}/projects/{live['pid']}/post-mortem")
    assert r.status_code == 409
    assert "completes" in r.json()["error"]["message"]


def test_FR_REP_3_post_mortem_for_the_client_and_for_a_member(  # noqa: N802
    api: Api,
    api2: Api,
    api3: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid = completed["pid"]
    run_update(api, pid)
    r = api.get(f"{BASE}/projects/{pid}/post-mortem")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["role"] == "CLIENT"
    b = body["budget"]
    assert b["funded_paisa"] == b["fees_paisa"] + b["paid_to_members_paisa"] + b["refunded_paisa"]
    assert b["paid_to_members_paisa"] > 0
    assert (body["reviews_submitted"], body["reviews_expected"]) == (6, 6)
    assert len(body["milestones"]) == 2
    assert all(m["actual_finish"] for m in body["milestones"])
    assert len(body["reputation"]) == 2
    assert all(c["reason"] for member in body["reputation"] for c in member["changes"])
    assert any(member["changes"] for member in body["reputation"])
    # A member: own payments only; no budget, no teammate's money (D130 scan).
    m = api2.get(f"{BASE}/projects/{pid}/post-mortem")
    assert m.status_code == 200, m.text
    member = m.json()
    assert member["role"] == "MEMBER"
    mine = _sql(migration_url, "SELECT coalesce(sum(paid_paisa), 0) FROM payouts WHERE "
                               "project_id = :p AND developer_id = :d", p=pid,
                d=completed["lead"].user_id)[0][0]  # fmt: skip
    assert member["my_paid_paisa"] == mine
    text = json.dumps(member).lower()
    for word in FORBIDDEN_FOR_MEMBERS:
        assert word not in text, word
    # Both members see every member's reputation change (snapshots are public).
    assert len(member["reputation"]) == 2
    # Outsiders: 404.
    api3.sign_in_as("DEVELOPER")
    assert api3.get(f"{BASE}/projects/{pid}/post-mortem").status_code == 404


def test_planned_dates_come_from_the_plan_when_no_forecast_was_stored(
    api: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    """A project finished before monitoring's first run has no forecast snapshot: the planned
    bars still come from the milestones' own schedule (CPM), not from nothing."""
    pid = completed["pid"]
    _sql(migration_url, "DELETE FROM forecast_snapshots WHERE project_id = :p", p=pid)
    body = api.get(f"{BASE}/projects/{pid}/post-mortem").json()
    start = body["duration"]["start_date"]
    rows = sorted(body["milestones"], key=lambda m: m["planned_start"])
    assert all(m["planned_start"] and m["planned_finish"] for m in rows)
    assert rows[0]["planned_start"] == start
    for m in rows:
        assert m["planned_finish"] > m["planned_start"]
    durations = _sql(migration_url, "SELECT duration_days FROM milestones WHERE project_id = :p "
                                    "ORDER BY position", p=pid)  # fmt: skip
    span = (date.fromisoformat(rows[0]["planned_finish"]) - date.fromisoformat(start)).days
    assert span in {d for (d,) in durations}


def test_client_analytics_counts_the_clients_own_projects(
    api: Api,
    api2: Api,
    completed: dict[str, Any],  # noqa: F811
) -> None:
    """Screen 28 (§13.5, `GET /me/client-analytics`): started and completed projects, on-time
    rate, spend against budget, revisions and the ratings given; developers can't read it."""
    r = api.get(f"{BASE}/me/client-analytics")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["started_projects"] == 1
    assert body["completed_projects"] == 1
    (row,) = body["projects"]
    assert row["project_id"] == completed["pid"]
    assert (row["milestones"], row["milestones_finished"]) == (2, 2)
    assert row["average_rating"] == "4.50"  # milestones rated 5 and 4
    assert row["spent_paisa"] > 0
    assert body["spent_paisa"] == row["spent_paisa"]
    assert body["my_rating"]["new_client"] is True  # no reputation update has run yet
    assert api2.get(f"{BASE}/me/client-analytics").status_code == 403
