"""`reputation.update_project` end to end (spec §9.1, §9.14, §11, §17 Phase 11; D227–D232,
D257; FR-REP-2, FR-REP-3).

A project is taken through the real services to COMPLETED (funding, two approvals rated 5 and 4
stars, all six reviews); then the job runs. Covered: each member gets one PLATFORM history row
(project id, the milestone ratings and the client's overall as internal slots, Γ values in
[0, 1]); the stored records and snapshots equal what the pure functions compute from the
database (the consistency check, `app/services/reputation_check.py`); every revealed review is
weighed; the client's reputation is stored; each developer is told once; running it again adds no
log row, changes no snapshot and tells nobody (§17 "running twice doesn't double-count"); the
history page shows the project by name with reasons; a project that isn't COMPLETED is a 404.

Modules driven: `app/services/reputation_update.py`, `app/services/integrity.py`,
`app/services/reputation_check.py`, `app/jobs/reputation_jobs.py`,
`app/services/client_reputation.py`.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest

from app.db.context import DbContext
from app.db.session import open_session
from app.services import reputation_check
from tests.helpers import Api
from tests.security.formation_world import BASE, _job, _sql
from tests.security.review_world import (
    post_review,
    project_status,
    review_body,
    to_review_window,
)
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.test_team_api import confirmed  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]


@pytest.fixture
def completed(api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str  # noqa: F811
              ) -> dict[str, Any]:  # fmt: skip
    w = to_review_window(api, api2, api3, live, migration_url, ratings=(5, 4))
    pid = w["pid"]
    client, lead, other = w["client"].user_id, w["lead"].user_id, w["other"].user_id
    for who, kind, target, stars in (
        (api, "CLIENT_TO_DEV", lead, 5), (api, "CLIENT_TO_DEV", other, 3),
        (api2, "DEV_TO_DEV", other, 4), (api2, "DEV_TO_CLIENT", client, 5),
        (api3, "DEV_TO_DEV", lead, 5), (api3, "DEV_TO_CLIENT", client, 4),
    ):  # fmt: skip
        r = post_review(who, pid, review_body(kind, target, stars, comment="Thanks."))
        assert r.status_code == 201, r.text
    return w


def run_update(api: Api, pid: str) -> dict[str, Any]:
    r = api.post(f"{BASE}/__test__/projects/{pid}/reputation-update", json={})
    assert r.status_code == 200, r.text
    return dict(r.json())


async def _check(project_id: str) -> reputation_check.CheckResult:
    async with open_session(DbContext.system(), job=True) as db:
        return await reputation_check.check(db, uuid.UUID(project_id))


def test_FR_REP_2_the_update_builds_platform_history_from_real_evidence(  # noqa: N802
    api: Api, api2: Api, completed: dict[str, Any], migration_url: str
) -> None:
    pid = completed["pid"]
    lead = completed["lead"].user_id
    first = run_update(api, pid)
    assert first["developers"] == 2
    assert first["log_rows_added"] > 0
    assert sorted(first["changed"]) == sorted([lead, completed["other"].user_id])
    rows = _sql(migration_url, "SELECT developer_id::text, source::text, internal_slots, "
                               "gamma_comm, gamma_team, project_label, inputs_revision "
                               "FROM reputation_history WHERE project_id = :p", p=pid)  # fmt: skip
    assert len(rows) == 2
    by_dev = {r[0]: r for r in rows}
    assert by_dev[lead][1] == "PLATFORM"
    assert by_dev[lead][6] == 1
    # Milestone ratings 5★ and 4★ in approval order, then the client's 5★ overall (D227).
    assert [Decimal(v) for v in by_dev[lead][2]] == [Decimal(1), Decimal("0.75"), Decimal(1)]
    for _dev, _src, _slots, g_comm, g_team, label, _rev in rows:
        assert Decimal(0) <= Decimal(g_comm) <= 1
        assert Decimal(0) <= Decimal(g_team) <= 1
        assert label
    weights = _sql(migration_url, "SELECT weight FROM reviews WHERE project_id = :p", p=pid)
    assert all(Decimal(0) <= Decimal(w[0]) <= 1 for w in weights)
    client = _sql(migration_url, "SELECT completed_projects, avg_rating FROM client_reputation "
                                 "WHERE client_id = :c", c=completed["client"].user_id)  # fmt: skip
    assert client[0][0] == 1
    assert Decimal("0.75") <= Decimal(client[0][1]) <= 1  # 5★ and 4★, trust-weighted
    # Screen 11's client rating (D231, D240): stars smoothed for display, any signed-in user.
    rating = api2.get(f"{BASE}/clients/{completed['client'].user_id}/reputation")
    assert rating.status_code == 200, rating.text
    shown = rating.json()
    assert shown["new_client"] is False
    assert shown["completed_projects"] == 1
    assert 1 <= Decimal(shown["rating_display"]) <= 5
    assert set(shown) == {"client_id", "new_client", "rating_display", "completed_projects",
                          "on_time_approval_rate", "dispute_rate"}  # fmt: skip
    # A developer isn't a client: 404.
    assert api2.get(f"{BASE}/clients/{lead}/reputation").status_code == 404
    # §17: the stored values equal the pure functions' for the same inputs.
    result = _job(_check(pid))
    assert result.mismatches == []
    assert result.rows == 2
    # The history page names the project and says why.
    history = api2.get(f"{BASE}/me/reputation/history").json()["items"]
    mine = next(i for i in history if i["project_label"] == by_dev[lead][5])
    assert mine["simulated"] is False
    assert mine["project_id"] == pid
    # §13.5 #16's contribution history: the lead's own figures only.
    contribution = mine["contribution"]
    assert [m["rating"] for m in contribution["milestones"]] == [5, 4]
    paid = _sql(
        migration_url,
        "SELECT coalesce(sum(paid_paisa), 0) FROM payouts WHERE project_id = :p "
        "AND developer_id = :d",
        p=pid,
        d=lead,
    )[0][0]
    assert contribution["paid_paisa"] == paid
    assert mine["changes"]
    assert all(c["reason"] for c in mine["changes"])


def test_FR_REP_3_running_twice_doesnt_double_count(  # noqa: N802
    api: Api, completed: dict[str, Any], migration_url: str
) -> None:
    pid = completed["pid"]
    run_update(api, pid)

    def counts() -> tuple[int, int, Any]:
        logs = _sql(migration_url, "SELECT count(*) FROM reputation_log WHERE project_id = :p",
                    p=pid)[0][0]  # fmt: skip
        told = _sql(migration_url, "SELECT count(*) FROM notifications n JOIN team_members m "
                                   "ON m.developer_id = n.user_id JOIN teams t ON t.id = m.team_id "
                                   "WHERE t.project_id = :p AND n.type = 'REPUTATION_UPDATED'",
                    p=pid)[0][0]  # fmt: skip
        snaps = _sql(migration_url, "SELECT s.developer_id, s.omega, s.x, s.xm, s.beta, s.mu, s.t, "
                                    "s.p FROM reputation_snapshots s JOIN reputation_history h ON "
                                    "h.developer_id = s.developer_id WHERE h.project_id = :p "
                                    "ORDER BY 1", p=pid)  # fmt: skip
        return logs, told, snaps

    before = counts()
    again = run_update(api, pid)
    assert again["log_rows_added"] == 0
    assert again["changed"] == []
    assert counts() == before
    revisions = _sql(migration_url, "SELECT DISTINCT inputs_revision FROM reputation_history "
                                    "WHERE project_id = :p", p=pid)  # fmt: skip
    assert revisions == [(1,)]


def test_the_update_needs_a_completed_project(api: Api, live: dict[str, Any]) -> None:  # noqa: F811
    r = api.post(f"{BASE}/__test__/projects/{live['pid']}/reputation-update", json={})
    assert r.status_code == 404


def test_a_completed_project_without_its_date_is_skipped_not_a_crash(
    api: Api,
    live: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    """Fail closed: a COMPLETED row with no `completed_at` (the app never writes one) updates
    nobody instead of raising OverflowError from a year-1 fallback (D264)."""
    pid = live["pid"]
    _sql(migration_url, "UPDATE projects SET status = 'COMPLETED', completed_at = NULL "
                        "WHERE id = :p", p=pid)  # fmt: skip
    # Members done too, so the old code reached its year-1 window and overflowed.
    _sql(migration_url, "UPDATE team_members SET status = 'COMPLETED' WHERE team_id = "
                        "(SELECT id FROM teams WHERE project_id = :p)", p=pid)  # fmt: skip
    r = api.post(f"{BASE}/__test__/projects/{pid}/reputation-update", json={})
    assert r.status_code == 404, r.text
    rows = _sql(migration_url, "SELECT count(*) FROM reputation_history WHERE project_id = :p",
                p=pid)  # fmt: skip
    assert rows == [(0,)]


def test_the_review_window_route_funds_submits_and_approves_every_milestone(
    api: Api,
    live: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    """The E2E's shortcut: the second milestone is still unfunded, so the route deposits and
    funds it through the services before submitting and approving (D239)."""
    assert live["build"]["escrow_status"] == "UNFUNDED"
    r = api.post(f"{BASE}/__test__/projects/{live['pid']}/review-window", json={"rating": 4})
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "REVIEW_WINDOW"}
    assert project_status(migration_url, live["pid"]) == "REVIEW_WINDOW"
    ratings = _sql(
        migration_url,
        "SELECT rating FROM milestone_ratings WHERE project_id = :p",
        p=live["pid"],
    )
    assert sorted(r for (r,) in ratings) == [4, 4]


def test_the_review_window_route_refuses_an_unknown_project(api: Api) -> None:
    r = api.post(f"{BASE}/__test__/projects/{uuid.uuid4()}/review-window", json={"rating": 5})
    assert r.status_code == 404


def test_the_review_window_route_refuses_a_rating_outside_1_to_5(
    api: Api,
    live: dict[str, Any],  # noqa: F811
) -> None:
    # One project for every rating: a 422 changes nothing, so a fresh one per case only cost time.
    url = f"{BASE}/__test__/projects/{live['pid']}/review-window"
    codes = {
        rating: api.post(url, json={"rating": rating}).status_code for rating in (0, 6, -1, None)
    }
    assert codes == {0: 422, 6: 422, -1: 422, None: 422}, codes
