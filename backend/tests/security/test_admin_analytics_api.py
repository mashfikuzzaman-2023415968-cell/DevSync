"""Fairness analytics through the admin API (spec §13.5 screen 52, §19 E3; D280).

Covered: 404 for everyone else; a range is whole days, start first, at most a year (422
otherwise); the figures are consistent (newcomer places within places, shares and Gini in
[0, 1], the places histogram covers every candidate); "Run simulation" creates the job and the
run, the worker's function stores E3's result on that run (DevSync and top-rated, both staffed),
and the list shows it.

Modules driven: `app/services/admin_analytics.py`, `app/api/v1/admin_analytics.py`,
`app/jobs/data_jobs.py`.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core import task_queue
from app.jobs import data_jobs
from tests.helpers import Api
from tests.security.formation_world import BASE

pytestmark = [pytest.mark.security, pytest.mark.api]


def test_fairness_figures_add_up_and_a_simulation_is_stored(
    api: Api, api2: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.sign_in_as("DEVELOPER")
    today = date.today()
    q = {"from": (today - timedelta(days=90)).isoformat(), "to": today.isoformat()}
    assert api.get(f"{BASE}/admin/analytics/fairness", params=q).status_code == 404

    api2.sign_in_as("ADMIN")
    r = api2.get(f"{BASE}/admin/analytics/fairness", params=q)
    assert r.status_code == 200, r.text
    f = r.json()
    s = f["snapshot"]
    assert s["days"] == 91
    assert 0 <= s["newcomer_places"] <= s["places"]
    for share in (s["newcomer_share"], s["gini"], f["baseline_newcomer_share"]):
        assert share is None or 0 <= share <= 1
    assert sum(b["count"] for b in f["selections"]) == s["candidates"]
    assert [b["label"] for b in f["selections"]] == ["No place", "1 place", "2 places",
                                                    "3 or more"]  # fmt: skip
    for bad in ({"from": q["to"], "to": q["from"]},
                {"from": (today - timedelta(days=400)).isoformat(), "to": q["to"]},
                {"from": "2026-02-30", "to": q["to"]}, {"from": q["from"]}):  # fmt: skip
        assert api2.get(f"{BASE}/admin/analytics/fairness", params=bad).status_code == 422

    queued: list[tuple[str, tuple[str, ...]]] = []
    monkeypatch.setattr(task_queue, "enqueue", lambda n, *a: queued.append((n, a)) or "j")
    for bad in ({"jobs": 49}, {"jobs": 501}, {"jobs": 300, "seed": -1}, {"jobs": "many"}):
        assert api2.post(f"{BASE}/admin/analytics/simulate", json=bad).status_code == 422
    started = api2.post(f"{BASE}/admin/analytics/simulate", json={"jobs": 50, "seed": 7})
    assert started.status_code == 202, started.text
    [(name, (job_id, run_id))] = queued
    assert (name, run_id) == ("analytics.simulate", started.json()["id"])
    data_jobs.simulate_job(job_id, run_id)
    runs = api2.get(f"{BASE}/admin/analytics/simulations").json()["items"]
    [mine] = [x for x in runs if x["id"] == run_id]
    result = mine["result"]
    assert result["jobs"] == 50
    assert result["devsync"]["jobs_staffed"] > 0
    assert result["top_rated"]["jobs_staffed"] > 0
    assert result["devsync"]["newcomer_share"] >= result["top_rated"]["newcomer_share"]
