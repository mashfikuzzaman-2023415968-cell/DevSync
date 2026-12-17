"""Reviews over HTTP (spec §8 Project/Review, §9.17, §10.2 Reviews, §14.11, §17 Phase 11;
D224–D227, D241, D247, D250; FR-REV-1, FR-REV-2).

Covered: the last paid milestone opens the window (7 days, the expected pairs, participants
told, milestone ratings recorded); only the reviewer on an expected pair writes, once
(REVIEW_EXISTS), with the pair's kind; a pair off the list is a 404; strict scores (0, 6,
floats, strings, booleans, a missing category, another kind's category) and mass assignment
(`weight`, `flags`, `status`, `visibility`, `reviewer_id`, `trust`) are 422s; reviews stay hidden
from everyone but their reviewer until the last expected review, which reveals them all and
completes the project, its team and members and releases their reservations at once; a revenge
review after the reveal is impossible; a closed window refuses a review one second late and
`lifecycle.expire` completes the project with what was submitted; reading before the window is
a 409; outsiders get 404s.

Modules driven: `app/services/reviews.py`, `app/api/v1/reviews.py`, the hooks in
`app/services/payouts.py` and `app/services/submissions.py`.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.review_world import post_review, project_status, review_body, to_review_window
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.test_team_api import confirmed  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]


@pytest.fixture
def window(api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str  # noqa: F811
           ) -> dict[str, Any]:  # fmt: skip
    return to_review_window(api, api2, api3, live, migration_url, ratings=(5, 4))


def ids(w: dict[str, Any]) -> tuple[str, str, str]:
    return w["client"].user_id, w["lead"].user_id, w["other"].user_id


def pending(api: Api, pid: str) -> dict[str, Any]:
    r = api.get(f"{BASE}/projects/{pid}/reviews/pending")
    assert r.status_code == 200, r.text
    return dict(r.json())


def reviews(api: Api, pid: str) -> dict[str, Any]:
    r = api.get(f"{BASE}/projects/{pid}/reviews")
    assert r.status_code == 200, r.text
    return dict(r.json())


# --------------------------------------------------------------------------- the window


def test_FR_REV_1_the_last_paid_milestone_opens_the_review_window(  # noqa: N802
    api: Api, api2: Api, window: dict[str, Any], migration_url: str
) -> None:
    pid = window["pid"]
    client, lead, other = ids(window)
    status = pending(api, pid)
    assert (status["project_status"], status["revealed"]) == ("REVIEW_WINDOW", False)
    assert (status["submitted_count"], status["expected_count"]) == (0, 6)
    opens = datetime.fromisoformat(status["opens_at"])
    assert datetime.fromisoformat(status["closes_at"]) - opens == timedelta(days=7)
    assert sorted(p["reviewee"]["id"] for p in status["pending"]) == sorted([lead, other])
    assert all(p["kind"] == "CLIENT_TO_DEV" for p in status["pending"])
    assert all(p["can_review"] for p in status["pending"])
    assert status["pending"][0]["categories"] == ["communication", "quality", "timeliness"]
    # The lead owes the client and the teammate.
    mine = pending(api2, pid)
    assert sorted(p["kind"] for p in mine["pending"]) == ["DEV_TO_CLIENT", "DEV_TO_DEV"]
    told = _sql(migration_url, "SELECT count(DISTINCT user_id) FROM notifications "
                               "WHERE type = 'REVIEW_WINDOW_OPENED' AND link_path = :l",
                l=f"/w/{pid}/reviews")[0][0]  # fmt: skip
    assert told == 3
    ratings = _sql(migration_url, "SELECT rating FROM milestone_ratings WHERE project_id = :p "
                                  "ORDER BY at, id", p=pid)  # fmt: skip
    assert [r[0] for r in ratings] == [5, 4]
    del client


def test_reading_reviews_before_the_window_is_a_conflict(
    api: Api,
    live: dict[str, Any],  # noqa: F811
) -> None:
    r = api.get(f"{BASE}/projects/{live['pid']}/reviews/pending")
    assert r.status_code == 409
    assert _code(r) == "INVALID_STATE"


# --------------------------------------------------------------------------- writing


def test_FR_REV_1_one_review_per_pair_with_its_kind(  # noqa: N802
    api: Api, api2: Api, window: dict[str, Any]
) -> None:
    pid = window["pid"]
    client, lead, other = ids(window)
    r = post_review(api, pid, review_body("CLIENT_TO_DEV", lead, 5, comment="Great work."))
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["visibility"], body["status"], body["mine"]) == ("HIDDEN", "ACTIVE", True)
    assert body["weight"] is None
    assert body["can_contest"] is False
    again = post_review(api, pid, review_body("CLIENT_TO_DEV", lead, 1))
    assert again.status_code == 409
    assert _code(again) == "REVIEW_EXISTS"
    # The pair's kind, not another one.
    wrong = post_review(api2, pid, review_body("CLIENT_TO_DEV", other))
    assert wrong.status_code == 422
    # Not on the list: nobody reviews themselves; the client reviews no client.
    for who, target in ((api2, lead), (api, client)):
        r = post_review(who, pid, review_body("DEV_TO_DEV", target))
        assert r.status_code == 404, r.text


# One review window for every case: each body is refused with a 422, which changes nothing, so
# rebuilding the project per case (~8 s each) only cost gate time (D264).
BAD_REVIEW_CHANGES: list[dict[str, Any]] = [
    {"overall": 0},
    {"overall": 6},
    {"overall": 4.0},
    {"overall": "4"},
    {"overall": True},
    {"scores": {"communication": 4, "quality": 4}},
    {"scores": {"communication": 4, "quality": 4, "timeliness": 4, "help": 4}},
    {"scores": {"collaboration": 4, "reliability": 4, "help": 4}},
    {"scores": {"communication": 0, "quality": 4, "timeliness": 4}},
    {"scores": {"communication": 4.5, "quality": 4, "timeliness": 4}},
    {"comment": "x" * 2001},
    {"weight": 1},
    {"flags": []},
    {"status": "ACTIVE"},
    {"visibility": "VISIBLE"},
    {"reviewer_id": "6b5a4f3e-2d1c-4b0a-9f8e-7d6c5b4a3f2e"},
    {"trust": 1},
    {"kind": "SOMETHING"},
]


def test_strict_review_bodies_and_mass_assignment(api: Api, window: dict[str, Any]) -> None:
    _client, lead, _other = ids(window)
    wrong = []
    for change in BAD_REVIEW_CHANGES:
        body = {**review_body("CLIENT_TO_DEV", lead), **change}
        r = post_review(api, window["pid"], body)
        if r.status_code != 422:
            wrong.append((change, r.status_code, r.text))
    assert not wrong, wrong
    # Nothing was stored by the refused bodies: the pair can still be reviewed.
    assert post_review(api, window["pid"], review_body("CLIENT_TO_DEV", lead)).status_code == 201


# --------------------------------------------------------------------------- blind and reveal


def test_FR_REV_2_blind_until_the_last_review_then_all_at_once(  # noqa: N802
    api: Api, api2: Api, api3: Api, window: dict[str, Any], migration_url: str
) -> None:
    pid = window["pid"]
    client, lead, other = ids(window)
    assert (
        post_review(
            api, pid, review_body("CLIENT_TO_DEV", lead, 2, comment="Late twice.")
        ).status_code
        == 201
    )
    # The reviewee, the teammate: nothing yet; the reviewer sees their own only.
    assert reviews(api2, pid) == {"revealed": False, "items": []}
    assert reviews(api3, pid)["items"] == []
    mine = reviews(api, pid)["items"]
    assert [(i["reviewee"]["id"], i["visibility"]) for i in mine] == [(lead, "HIDDEN")]
    assert pending(api2, pid)["submitted_count"] == 1
    for who, kind, target in (
        (api, "CLIENT_TO_DEV", other),
        (api2, "DEV_TO_DEV", other), (api2, "DEV_TO_CLIENT", client),
        (api3, "DEV_TO_DEV", lead),
    ):  # fmt: skip
        r = post_review(who, pid, review_body(kind, target))
        assert r.status_code == 201, r.text
        assert project_status(migration_url, pid) == "REVIEW_WINDOW"
        assert reviews(api2, pid)["revealed"] is False
    last = post_review(api3, pid, review_body("DEV_TO_CLIENT", client, 5))
    assert last.status_code == 201, last.text
    # One transaction: revealed, completed, members completed, reservations released.
    assert project_status(migration_url, pid) == "COMPLETED"
    seen = reviews(api2, pid)
    assert seen["revealed"] is True
    assert len(seen["items"]) == 6
    assert {i["visibility"] for i in seen["items"]} == {"VISIBLE"}
    about_lead = [i for i in seen["items"] if i["reviewee"]["id"] == lead]
    assert {i["about_me"] for i in about_lead} == {True}
    assert any(i["comment"] == "Late twice." for i in about_lead)
    members = _sql(migration_url, "SELECT m.status::text FROM team_members m JOIN teams t "
                                  "ON t.id = m.team_id WHERE t.project_id = :p "
                                  "AND m.status IN ('ACTIVE', 'COMPLETED')", p=pid)  # fmt: skip
    assert {m[0] for m in members} == {"COMPLETED"}
    team = _sql(migration_url, "SELECT status::text FROM teams WHERE project_id = :p "
                               "AND status <> 'CANCELLED'", p=pid)  # fmt: skip
    assert team[0][0] == "COMPLETED"
    held = _sql(migration_url, "SELECT count(*) FROM availability_reservations "
                               "WHERE project_id = :p AND status = 'CONFIRMED'", p=pid)  # fmt: skip
    assert held[0][0] == 0
    revealed = _sql(migration_url, "SELECT count(DISTINCT user_id) FROM notifications "
                                   "WHERE type = 'REVIEWS_REVEALED' AND link_path = :l",
                    l=f"/w/{pid}/reviews")[0][0]  # fmt: skip
    assert revealed == 3
    completes = _sql(migration_url, "SELECT count(*) FROM audit_log WHERE entity_id = :p "
                                    "AND action = 'project.complete'", p=pid)  # fmt: skip
    assert completes[0][0] == 1
    # The manual check of §17, automated: no revenge review once the other side is visible.
    revenge = post_review(api2, pid, review_body("DEV_TO_CLIENT", client, 1))
    assert revenge.status_code == 409
    assert _code(revenge) == "INVALID_STATE"


def test_a_closed_window_refuses_reviews_and_expiry_completes_the_project(
    api: Api, api2: Api, window: dict[str, Any], migration_url: str
) -> None:
    pid = window["pid"]
    client, lead, _other = ids(window)
    assert post_review(api, pid, review_body("CLIENT_TO_DEV", lead, 4)).status_code == 201
    # The window closed a second ago (test setup only; nothing in the product moves it).
    _sql(migration_url, "UPDATE projects SET review_window_closes_at = now() - interval '1 second'"
                        " WHERE id = :p", p=pid)  # fmt: skip
    late = post_review(api2, pid, review_body("DEV_TO_CLIENT", client, 1))
    assert late.status_code == 409
    assert _code(late) == "INVALID_STATE"
    assert project_status(migration_url, pid) == "REVIEW_WINDOW"
    r = api.post(f"{BASE}/__test__/lifecycle/expire", json={})
    assert r.status_code == 200, r.text
    assert r.json()["projects_completed"] >= 1, r.text
    assert project_status(migration_url, pid) == "COMPLETED"
    seen = reviews(api2, pid)
    assert seen["revealed"] is True
    assert [i["reviewee"]["id"] for i in seen["items"]] == [lead]
    # Idempotent: a second run completes nothing more for this project.
    again = api.post(f"{BASE}/__test__/lifecycle/expire", json={})
    assert again.status_code == 200
    completes = _sql(migration_url, "SELECT count(*) FROM audit_log WHERE entity_id = :p "
                                    "AND action = 'project.complete'", p=pid)  # fmt: skip
    assert completes[0][0] == 1


def test_outsiders_get_404(api2: Api, api3: Api, window: dict[str, Any]) -> None:
    pid = window["pid"]
    _client, lead, _other = ids(window)
    for role in ("DEVELOPER", "CLIENT"):  # a developer without the project, another client
        api3.sign_in_as(role)
        for path in (f"/projects/{pid}/reviews/pending", f"/projects/{pid}/reviews"):
            assert api3.get(f"{BASE}{path}").status_code == 404, (role, path)
        kind = "DEV_TO_DEV" if role == "DEVELOPER" else "CLIENT_TO_DEV"
        assert post_review(api3, pid, review_body(kind, lead)).status_code == 404
    assert api2.get(f"{BASE}/projects/{pid}/reviews/pending").status_code == 200
