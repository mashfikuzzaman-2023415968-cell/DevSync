"""Projects and the CPM planner over HTTP (spec §17 Phase 4, §14.13 row 4, §16.4).

Covers the happy path plus boundaries and failures: draft-only editing, optimistic concurrency,
the publish guards (payment, slots, 100% shares, schedule-risk acknowledgement), dependency-cycle
rejection, the §18.2 golden CPM via preview, IDOR (a foreign project is 404), mass assignment and
sealed lifecycle transitions.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import create_engine, text

from tests.agreements import AGREED, SCOPE
from tests.helpers import Api

pytestmark = [pytest.mark.security, pytest.mark.api]


def _pm(key: str, name: str, dur: int, share: int, *preds: str) -> dict[str, Any]:
    return {
        "key": key,
        "name": name,
        "duration_days": dur,
        "share_bp": share,
        "predecessor_keys": list(preds),
    }


# The §18.2 "Online ordering system" plan, by client key (predecessors by key).
ORDERING = [
    _pm("req", "Requirements", 4, 1000),
    _pm("db", "Database", 5, 1500, "req"),
    _pm("api", "Backend API", 8, 3000, "db"),
    _pm("fe", "Frontend", 9, 2500, "req"),
    _pm("int", "Integration", 3, 1000, "api", "fe"),
    _pm("test", "Testing", 4, 1000, "int"),
]


def _skill_id(api: Api) -> str:
    skills = api.get("/api/v1/skills").json()
    assert skills, "seeded skills expected"
    return skills[0].get("skill_id") or skills[0]["id"]


def _create_draft(api: Api, **over: Any) -> dict[str, Any]:
    body = {
        "title": "Online ordering system",
        "summary": "Order and track restaurant orders.",
        "requirements": SCOPE,
        "budget_paisa": 12_000_000,
        "deadline_days": 30,
        "team_size": 2,
    }
    body.update(over)
    r = api.post("/api/v1/projects", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _add_two_milestones(api: Api, pid: str, sid: str) -> list[dict[str, Any]]:
    r = api.put(
        f"/api/v1/projects/{pid}/milestones",
        json={
            "milestones": [
                {
                    "name": "Design",
                    "duration_days": 5,
                    "share_bp": 6000,
                    "skill_ids": [sid],
                    **AGREED,
                },
                {
                    "name": "Build",
                    "duration_days": 10,
                    "share_bp": 4000,
                    "skill_ids": [sid],
                    **AGREED,
                },
            ]
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


# --------------------------------------------------------------------------- draft CRUD


def test_create_get_and_list_draft(api: Api) -> None:
    api.sign_in_as("CLIENT")
    created = _create_draft(api)
    assert created["status"] == "DRAFT"
    assert created["version"] == 1
    got = api.get(f"/api/v1/projects/{created['id']}")
    assert got.status_code == 200
    assert got.json()["title"] == "Online ordering system"
    listed = api.get("/api/v1/projects")
    assert listed.status_code == 200
    assert any(p["id"] == created["id"] for p in listed.json()["items"])


def test_create_rejects_unknown_fields(api: Api) -> None:
    api.sign_in_as("CLIENT")
    r = api.post(
        "/api/v1/projects",
        json={
            "title": "Valid title here",
            "budget_paisa": 1000,
            "deadline_days": 10,
            "team_size": 2,
            "status": "BIDDING",  # mass-assignment attempt
            "client_id": "11111111-1111-4111-8111-111111111111",
        },
    )
    assert r.status_code == 422, r.text


def test_create_validates_bounds(api: Api) -> None:
    api.sign_in_as("CLIENT")
    r = api.post(
        "/api/v1/projects",
        json={"title": "no", "budget_paisa": -1, "deadline_days": 0, "team_size": 1},
    )
    assert r.status_code == 422


def test_update_bumps_version_and_detects_conflict(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    ok = api.patch(f"/api/v1/projects/{pid}", json={"summary": "new"}, headers={"If-Match": "1"})
    assert ok.status_code == 200
    assert ok.json()["version"] == 2
    stale = api.patch(
        f"/api/v1/projects/{pid}", json={"summary": "again"}, headers={"If-Match": "1"}
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"


def test_delete_draft(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    assert api.delete(f"/api/v1/projects/{pid}").status_code == 204
    assert api.get(f"/api/v1/projects/{pid}").status_code == 404


# --------------------------------------------------------------------------- slots & milestones


def test_slots_auto_sum_team_size_and_bounds(api: Api) -> None:
    api.sign_in_as("CLIENT")
    sid = _skill_id(api)
    pid = _create_draft(api)["id"]
    ok = api.put(
        f"/api/v1/projects/{pid}/slots",
        json={"slots": [{"skill_id": sid, "label": "Dev", "count": 4}]},
    )
    assert ok.status_code == 200
    assert api.get(f"/api/v1/projects/{pid}").json()["team_size"] == 4
    too_many = api.put(
        f"/api/v1/projects/{pid}/slots",
        json={"slots": [{"skill_id": sid, "count": 11}]},
    )
    assert too_many.status_code == 422
    too_few = api.put(
        f"/api/v1/projects/{pid}/slots", json={"slots": [{"skill_id": sid, "count": 1}]}
    )
    assert too_few.status_code == 422


def test_slots_reject_unknown_skill(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    r = api.put(
        f"/api/v1/projects/{pid}/slots",
        json={"slots": [{"skill_id": "00000000-0000-4000-8000-000000000000", "count": 2}]},
    )
    assert r.status_code == 422


def test_milestones_round_trip(api: Api) -> None:
    api.sign_in_as("CLIENT")
    sid = _skill_id(api)
    pid = _create_draft(api)["id"]
    milestones = _add_two_milestones(api, pid, sid)
    assert len(milestones) == 2
    assert milestones[0]["skill_ids"] == [sid]
    assert [m["position"] for m in milestones] == [0, 1]


def test_dependency_cycle_rejected(api: Api) -> None:
    api.sign_in_as("CLIENT")
    sid = _skill_id(api)
    pid = _create_draft(api)["id"]
    m = _add_two_milestones(api, pid, sid)
    r = api.put(
        f"/api/v1/projects/{pid}/dependencies",
        json={
            "dependencies": [
                {"predecessor_id": m[0]["id"], "successor_id": m[1]["id"]},
                {"predecessor_id": m[1]["id"], "successor_id": m[0]["id"]},
            ]
        },
    )
    assert r.status_code == 422
    assert "cycle" in r.json()["error"]["fields"].get("dependencies", "").lower()


def test_dependency_rejects_foreign_milestone(api: Api) -> None:
    api.sign_in_as("CLIENT")
    sid = _skill_id(api)
    pid = _create_draft(api)["id"]
    m = _add_two_milestones(api, pid, sid)
    r = api.put(
        f"/api/v1/projects/{pid}/dependencies",
        json={
            "dependencies": [
                {
                    "predecessor_id": m[0]["id"],
                    "successor_id": "00000000-0000-4000-8000-000000000000",
                }
            ]
        },
    )
    assert r.status_code == 422


# --------------------------------------------------------------------------- CPM preview (§18.2)


def test_preview_matches_spec_18_2(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    r = api.post(f"/api/v1/projects/{pid}/plan/preview", json={"milestones": ORDERING})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["feasible"] is True
    assert data["duration"] == 24
    assert data["total_share_bp"] == 10000
    assert data["warnings"] == []
    assert ["Requirements", "Database", "Backend API", "Integration", "Testing"] in data[
        "critical_paths"
    ]


def test_preview_warns_on_bad_shares_and_cycle(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    bad_shares = [{**m, "share_bp": 1000} for m in ORDERING]  # total 6000
    warn = api.post(f"/api/v1/projects/{pid}/plan/preview", json={"milestones": bad_shares}).json()
    assert any("100%" in w for w in warn["warnings"])
    cyclic = [
        {"key": "a", "duration_days": 2, "share_bp": 5000, "predecessor_keys": ["b"]},
        {"key": "b", "duration_days": 2, "share_bp": 5000, "predecessor_keys": ["a"]},
    ]
    out = api.post(f"/api/v1/projects/{pid}/plan/preview", json={"milestones": cyclic}).json()
    assert out["feasible"] is False
    assert out["cycle"]


def test_preview_reports_platform_fee_and_shares(api: Api) -> None:
    """The wizard's Budget step shows the platform fee from the active settings (§6.2,
    `pay.platform_fee_bp`), and the plan panel shows each milestone's budget share."""
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    out = api.post(f"/api/v1/projects/{pid}/plan/preview", json={"milestones": ORDERING}).json()
    assert out["platform_fee_bp"] == 500  # the seeded default: 5%
    assert out["bonus_pool_bp"] == 1000  # the suggested pool: 10%
    shares = {n["key"]: n["share_bp"] for n in out["nodes"]}
    assert shares == {m["key"]: m["share_bp"] for m in ORDERING}
    # A cycle has no schedule but still reports the fee, so the wizard never loses it.
    cyclic = [
        {"key": "a", "duration_days": 2, "share_bp": 5000, "predecessor_keys": ["b"]},
        {"key": "b", "duration_days": 2, "share_bp": 5000, "predecessor_keys": ["a"]},
    ]
    out = api.post(f"/api/v1/projects/{pid}/plan/preview", json={"milestones": cyclic}).json()
    assert out["platform_fee_bp"] == 500


def test_preview_fee_follows_the_settings(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """The fee is read from the settings, never hard-coded."""
    from app.schemas.platform_settings import PlatformSettingsValues  # noqa: PLC0415
    from app.services import projects as svc  # noqa: PLC0415

    values = PlatformSettingsValues()
    values = values.model_copy(
        update={
            "pay": values.pay.model_copy(update={"platform_fee_bp": 750, "bonus_pool_bp": 1500})
        }
    )

    async def fake_settings(_db: object) -> PlatformSettingsValues:
        return values

    monkeypatch.setattr(svc, "active_settings", fake_settings)
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    out = api.post(f"/api/v1/projects/{pid}/plan/preview", json={"milestones": ORDERING}).json()
    assert out["platform_fee_bp"] == 750
    assert out["bonus_pool_bp"] == 1500


def test_preview_refuses_other_clients_project(api: Api) -> None:
    """The fee rides on the owner's preview only; another client's project stays a 404."""
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    api.sign_in_as("CLIENT")
    r = api.post(f"/api/v1/projects/{pid}/plan/preview", json={"milestones": ORDERING})
    assert r.status_code == 404
    assert "platform_fee_bp" not in r.text


def test_preview_warns_when_over_deadline(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api, deadline_days=5)["id"]
    out = api.post(f"/api/v1/projects/{pid}/plan/preview", json={"milestones": ORDERING}).json()
    assert any("deadline" in w for w in out["warnings"])


# --------------------------------------------------------------------------- publish & lifecycle


def _ready_to_publish(api: Api) -> str:
    """Build a complete, valid plan and verify payment; returns the project id."""
    sid = _skill_id(api)
    pid = _create_draft(api)["id"]
    api.put(f"/api/v1/projects/{pid}/slots", json={"slots": [{"skill_id": sid, "count": 2}]})
    api.put(
        f"/api/v1/projects/{pid}/milestones",
        json={
            "milestones": [
                {
                    "name": "Design",
                    "duration_days": 5,
                    "share_bp": 6000,
                    "skill_ids": [sid],
                    **AGREED,
                },
                {
                    "name": "Build",
                    "duration_days": 10,
                    "share_bp": 4000,
                    "skill_ids": [sid],
                    **AGREED,
                },
            ]
        },
    )
    return pid


def test_publish_requires_payment_then_succeeds(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _ready_to_publish(api)
    blocked = api.post(f"/api/v1/projects/{pid}/publish", json={})
    assert blocked.status_code == 422
    assert "payment_method" in blocked.json()["error"]["fields"]
    assert api.get("/api/v1/me").json()["payment_verified"] is False
    assert api.post("/api/v1/me/payment-method/verify").status_code == 204
    assert api.get("/api/v1/me").json()["payment_verified"] is True  # the wizard reads this
    ok = api.post(f"/api/v1/projects/{pid}/publish", json={})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["status"] == "BIDDING"
    assert body["current_baseline_id"] is not None


def test_publish_rejects_incomplete_shares(api: Api) -> None:
    api.sign_in_as("CLIENT")
    api.post("/api/v1/me/payment-method/verify")
    sid = _skill_id(api)
    pid = _create_draft(api)["id"]
    api.put(f"/api/v1/projects/{pid}/slots", json={"slots": [{"skill_id": sid, "count": 2}]})
    api.put(
        f"/api/v1/projects/{pid}/milestones",
        json={
            "milestones": [
                {"name": "Only", "duration_days": 3, "share_bp": 5000, "skill_ids": [sid], **AGREED}
            ]
        },
    )
    r = api.post(f"/api/v1/projects/{pid}/publish", json={})
    assert r.status_code == 422
    assert "milestones" in r.json()["error"]["fields"]


def test_publish_without_slots_rejected(api: Api) -> None:
    api.sign_in_as("CLIENT")
    api.post("/api/v1/me/payment-method/verify")
    sid = _skill_id(api)
    pid = _create_draft(api)["id"]
    api.put(
        f"/api/v1/projects/{pid}/milestones",
        json={
            "milestones": [
                {"name": "One", "duration_days": 3, "share_bp": 10000, "skill_ids": [sid], **AGREED}
            ]
        },
    )
    r = api.post(f"/api/v1/projects/{pid}/publish", json={})
    assert r.status_code == 422
    assert "slots" in r.json()["error"]["fields"]


def test_publish_over_deadline_needs_acknowledgement(api: Api) -> None:
    api.sign_in_as("CLIENT")
    api.post("/api/v1/me/payment-method/verify")
    sid = _skill_id(api)
    pid = _create_draft(api, deadline_days=5)["id"]
    api.put(f"/api/v1/projects/{pid}/slots", json={"slots": [{"skill_id": sid, "count": 2}]})
    api.put(
        f"/api/v1/projects/{pid}/milestones",
        json={
            "milestones": [
                {
                    "name": "Design",
                    "duration_days": 5,
                    "share_bp": 6000,
                    "skill_ids": [sid],
                    **AGREED,
                },
                {
                    "name": "Build",
                    "duration_days": 10,
                    "share_bp": 4000,
                    "skill_ids": [sid],
                    **AGREED,
                },
            ]
        },
    )
    blocked = api.post(f"/api/v1/projects/{pid}/publish", json={"acknowledge_schedule_risk": False})
    assert blocked.status_code == 422
    ok = api.post(f"/api/v1/projects/{pid}/publish", json={"acknowledge_schedule_risk": True})
    assert ok.status_code == 200
    assert ok.json()["status"] == "BIDDING"


def test_editing_after_publish_is_rejected(api: Api) -> None:
    api.sign_in_as("CLIENT")
    api.post("/api/v1/me/payment-method/verify")
    sid = _skill_id(api)
    pid = _ready_to_publish(api)
    assert api.post(f"/api/v1/projects/{pid}/publish", json={}).status_code == 200
    patched = api.patch(f"/api/v1/projects/{pid}", json={"summary": "x"})
    assert patched.status_code == 409
    assert patched.json()["error"]["code"] == "INVALID_STATE"
    slots = api.put(
        f"/api/v1/projects/{pid}/slots", json={"slots": [{"skill_id": sid, "count": 2}]}
    )
    assert slots.status_code == 409


def test_extend_bidding_capped(api: Api) -> None:
    api.sign_in_as("CLIENT")
    api.post("/api/v1/me/payment-method/verify")
    pid = _ready_to_publish(api)
    assert api.post(f"/api/v1/projects/{pid}/publish", json={}).status_code == 200
    assert api.post(f"/api/v1/projects/{pid}/extend-bidding").status_code == 200
    assert api.post(f"/api/v1/projects/{pid}/extend-bidding").status_code == 200
    third = api.post(f"/api/v1/projects/{pid}/extend-bidding")
    assert third.status_code == 409


def test_cancel_draft_then_cannot_cancel_again(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    ok = api.post(f"/api/v1/projects/{pid}/cancel", json={"reason": "Changed plans."})
    assert ok.status_code == 200
    assert ok.json()["status"] == "CANCELLED"
    again = api.post(f"/api/v1/projects/{pid}/cancel", json={"reason": "again"})
    assert again.status_code == 409


def test_payment_verify_is_idempotent(api: Api) -> None:
    api.sign_in_as("CLIENT")
    assert api.post("/api/v1/me/payment-method/verify").status_code == 204
    assert api.post("/api/v1/me/payment-method/verify").status_code == 204


def test_get_plan_returns_schedule(api: Api) -> None:
    api.sign_in_as("CLIENT")
    sid = _skill_id(api)
    pid = _create_draft(api)["id"]
    m = _add_two_milestones(api, pid, sid)
    api.put(
        f"/api/v1/projects/{pid}/dependencies",
        json={"dependencies": [{"predecessor_id": m[0]["id"], "successor_id": m[1]["id"]}]},
    )
    r = api.get(f"/api/v1/projects/{pid}/plan")
    assert r.status_code == 200
    assert r.json()["duration"] == 15  # 5 + 10 in series
    # The dependency graph on the plan page draws these edges; keys match the node keys.
    edges = r.json()["edges"]
    assert edges == [{"predecessor": m[0]["id"], "successor": m[1]["id"]}]
    assert {e["predecessor"] for e in edges} <= {n["key"] for n in r.json()["nodes"]}
    # Each node carries its budget share for the milestone panel.
    shares = {n["key"]: n["share_bp"] for n in r.json()["nodes"]}
    assert shares == {m[0]["id"]: 6000, m[1]["id"]: 4000}


# --------------------------------------------------------------------------- IDOR / sealing


def test_foreign_client_cannot_see_or_edit_project(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    api.sign_in_as("CLIENT")  # a different client on the same client
    assert api.get(f"/api/v1/projects/{pid}").status_code == 404
    assert api.patch(f"/api/v1/projects/{pid}", json={"summary": "x"}).status_code == 404
    assert api.post(f"/api/v1/projects/{pid}/cancel", json={"reason": "x"}).status_code == 404


def test_developer_cannot_use_project_endpoints(api: Api) -> None:
    api.sign_in_as("DEVELOPER")
    body = {"title": "abcde", "budget_paisa": 1, "deadline_days": 1, "team_size": 2}
    assert api.post("/api/v1/projects", json=body).status_code == 403
    assert api.get("/api/v1/projects").status_code == 403


# --------------------------------------------------------------------------- resuming a draft (D55)


def test_get_draft_returns_everything_saved_so_far(api: Api) -> None:
    api.sign_in_as("CLIENT")
    sid = _skill_id(api)
    pid = _create_draft(api, start_date="2026-11-02")["id"]
    empty = api.get(f"/api/v1/projects/{pid}/draft")
    assert empty.status_code == 200, empty.text
    assert empty.json()["slots"] == []
    assert empty.json()["milestones"] == []
    assert empty.json()["dependencies"] == []

    api.put(
        f"/api/v1/projects/{pid}/slots",
        json={"slots": [{"skill_id": sid, "count": 3, "label": "Full-stack"}]},
    )
    design, build = _add_two_milestones(api, pid, sid)
    deps = {"dependencies": [{"predecessor_id": design["id"], "successor_id": build["id"]}]}
    assert api.put(f"/api/v1/projects/{pid}/dependencies", json=deps).status_code == 200

    body = api.get(f"/api/v1/projects/{pid}/draft").json()
    assert body["project"]["id"] == pid
    assert body["project"]["status"] == "DRAFT"
    assert body["project"]["start_date"] == "2026-11-02"
    assert body["project"]["team_size"] == 3
    assert [(s["skill_id"], s["count"], s["label"]) for s in body["slots"]] == [
        (sid, 3, "Full-stack")
    ]
    assert [
        (m["name"], m["duration_days"], m["share_bp"], m["position"]) for m in body["milestones"]
    ] == [
        ("Design", 5, 6000, 0),
        ("Build", 10, 4000, 1),
    ]
    assert all(m["skill_ids"] == [sid] for m in body["milestones"])
    assert [(d["predecessor_id"], d["successor_id"]) for d in body["dependencies"]] == [
        (design["id"], build["id"])
    ]


def test_get_draft_is_owner_only(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    api.sign_in_as("CLIENT")  # another client
    assert api.get(f"/api/v1/projects/{pid}/draft").status_code == 404
    api.sign_in_as("DEVELOPER")
    assert api.get(f"/api/v1/projects/{pid}/draft").status_code == 403


def test_get_draft_unknown_or_malformed_id(api: Api) -> None:
    api.sign_in_as("CLIENT")
    missing = api.get("/api/v1/projects/00000000-0000-4000-8000-000000000000/draft")
    assert missing.status_code == 404
    assert api.get("/api/v1/projects/not-a-uuid/draft").status_code == 422


def test_get_draft_refuses_published_and_cancelled_projects(api: Api) -> None:
    api.sign_in_as("CLIENT")
    api.post("/api/v1/me/payment-method/verify")
    pid = _ready_to_publish(api)
    assert api.post(f"/api/v1/projects/{pid}/publish", json={}).status_code == 200
    published = api.get(f"/api/v1/projects/{pid}/draft")
    assert published.status_code == 409
    assert published.json()["error"]["code"] == "INVALID_STATE"

    other = _create_draft(api)["id"]
    assert (
        api.post(
            f"/api/v1/projects/{other}/cancel", json={"reason": "No longer needed"}
        ).status_code
        == 200
    )
    assert api.get(f"/api/v1/projects/{other}/draft").status_code == 409


def test_get_draft_requires_sign_in(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    api.client.cookies.clear()
    assert api.get(f"/api/v1/projects/{pid}/draft").status_code == 401


# --------------------------------------------------------------------------- publish guards (audit)


def test_a_bidding_close_time_in_the_past_is_refused(api: Api) -> None:
    api.sign_in_as("CLIENT")
    past = "2020-01-01T00:00:00Z"
    created = api.post(
        "/api/v1/projects",
        json={
            "title": "Online ordering system",
            "budget_paisa": 12_000_000,
            "deadline_days": 30,
            "team_size": 2,
            "bidding_deadline": past,
        },
    )
    assert created.status_code == 422
    assert "bidding_deadline" in created.json()["error"]["fields"]
    draft = _create_draft(api)
    r = api.patch(f"/api/v1/projects/{draft['id']}", json={"bidding_deadline": past})
    assert r.status_code == 422
    assert "bidding_deadline" in r.json()["error"]["fields"]


def test_publish_refuses_a_close_time_that_has_passed_since_saving(
    api: Api, migration_url: str
) -> None:
    api.sign_in_as("CLIENT")
    api.post("/api/v1/me/payment-method/verify")
    pid = _ready_to_publish(api)
    # Saved in the future, then the draft sat until the time passed.
    engine = create_engine(migration_url)
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE projects SET bidding_deadline = now() - interval '1 hour' WHERE id = :id"),
            {"id": pid},
        )
    engine.dispose()
    r = api.post(f"/api/v1/projects/{pid}/publish", json={})
    assert r.status_code == 422
    assert "bidding_deadline" in r.json()["error"]["fields"]


def test_publish_refuses_slots_that_do_not_total_the_team_size(api: Api) -> None:
    api.sign_in_as("CLIENT")
    api.post("/api/v1/me/payment-method/verify")
    pid = _ready_to_publish(api)  # slots total 2
    project = api.get(f"/api/v1/projects/{pid}").json()
    r = api.patch(
        f"/api/v1/projects/{pid}",
        json={"team_size": 5},
        headers={"If-Match": str(project["version"])},
    )
    assert r.status_code == 200, r.text
    published = api.post(f"/api/v1/projects/{pid}/publish", json={})
    assert published.status_code == 422  # used to be a 500 from the database trigger
    assert "slots" in published.json()["error"]["fields"]


def test_publish_refuses_a_project_without_a_budget(api: Api) -> None:
    api.sign_in_as("CLIENT")
    api.post("/api/v1/me/payment-method/verify")
    pid = _ready_to_publish(api)
    project = api.get(f"/api/v1/projects/{pid}").json()
    api.patch(
        f"/api/v1/projects/{pid}",
        json={"budget_paisa": 0},
        headers={"If-Match": str(project["version"])},
    )
    r = api.post(f"/api/v1/projects/{pid}/publish", json={})
    assert r.status_code == 422
    assert "budget_paisa" in r.json()["error"]["fields"]


def test_preview_of_a_malformed_plan_is_a_422_not_a_500(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    r = api.post(
        f"/api/v1/projects/{pid}/plan/preview",
        json={"milestones": [_pm("a", "One", 3, 5000), _pm("a", "Two", 3, 5000)]},
    )
    assert r.status_code == 422, r.text
    selfdep = api.post(
        f"/api/v1/projects/{pid}/plan/preview",
        json={"milestones": [_pm("a", "One", 3, 10_000, "a")]},
    )
    assert selfdep.status_code == 422


def test_null_for_a_required_project_field_is_a_422_not_a_500(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    for body in ({"title": None}, {"budget_paisa": None}, {"deadline_days": None}):
        r = api.patch(f"/api/v1/projects/{pid}", json=body)
        assert r.status_code == 422, (body, r.text)
    # Optional fields may still be cleared.
    assert api.patch(f"/api/v1/projects/{pid}", json={"start_date": None}).status_code == 200


def test_a_close_time_without_a_time_zone_is_a_422_not_a_500(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    r = api.patch(f"/api/v1/projects/{pid}", json={"bidding_deadline": "2030-12-01T10:00:00"})
    assert r.status_code == 422, r.text
    assert "bidding_deadline" in r.json()["error"]["fields"]


def test_a_99_9_percent_share_total_is_not_reported_as_100(api: Api) -> None:
    api.sign_in_as("CLIENT")
    pid = _create_draft(api)["id"]
    r = api.post(
        f"/api/v1/projects/{pid}/plan/preview",
        json={"milestones": [_pm("a", "One", 3, 4990), _pm("b", "Two", 3, 5000)]},
    )
    assert r.status_code == 200
    assert "Milestone shares total 99.9%, not 100%." in r.json()["warnings"]


def test_a_nul_character_in_project_text_is_a_422_never_a_500(api: Api) -> None:
    """Found by the gate's fuzzing: PostgreSQL cannot store NUL, and the insert used to be a 500."""
    api.sign_in_as("CLIENT")
    body = {"title": "Online ordering", "summary": "s", "budget_paisa": 0, "deadline_days": 1}
    for field, value in (("title", "0000\x00"), ("title", "Order\x00ing"), ("summary", "a\x00b")):
        r = api.post("/api/v1/projects", json={**body, "team_size": 2, field: value})
        assert r.status_code == 422, (field, r.text)
        assert field in r.json()["error"]["fields"]
        assert "NUL" in r.json()["error"]["fields"][field]


def test_wrong_json_types_in_a_project_are_a_422_not_coerced(api: Api) -> None:
    """Found by the gate's fuzzing: `false` was taken as a budget of 0, and `0` as a start date."""
    api.sign_in_as("CLIENT")
    body = {"title": "Online ordering", "budget_paisa": 1000, "deadline_days": 5, "team_size": 2}
    for field, value in (("budget_paisa", False), ("budget_paisa", True), ("start_date", 0)):
        r = api.post("/api/v1/projects", json={**body, field: value})
        assert r.status_code == 422, (field, value, r.text)
        assert field in r.json()["error"]["fields"]
