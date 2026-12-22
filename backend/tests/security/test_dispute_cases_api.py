"""A case through its five stages over HTTP (spec §25.6.3–25.6.7, §25.10, §25.11).

api is the client, api2 the lead (then a teammate, then a stranger), api3 an admin. One long test
follows a Deliverable case from direct resolution to a decided appeal, so what each person reads at
each stage is checked where it matters: the other member's pay, private notes, the investigator's
name and the money that waits. The rules themselves are covered case by case in
`tests/integration/test_dispute_process.py`.

Modules driven: `app/api/v1/admin_dispute_cases.py`, `app/services/dispute_statements.py`,
`app/services/dispute_views.py`, `app/schemas/dispute_views.py`, `app/services/dispute_engine.py`
(the settlement and the held outcome)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.schemas.dispute_process import CHECKS
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.money_world import key
from tests.security.test_disputes_api import _step_up
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live, other_member, submit  # noqa: F401
from tests.security.test_team_api import as_dev

pytestmark = [pytest.mark.security, pytest.mark.api]
TEXT = "Two of the agreed screens are missing from what was handed in for this milestone."
SECRET = "private-note-marker-7431"
WHY = "The agreement lists five screens and the submission holds three of them, so two are missing."


def case_form(pid: str, mid: str, **changes: Any) -> dict[str, Any]:
    return {
        "category": "MILESTONE_QUALITY", "project_id": pid, "milestone_id": mid,
        "description": TEXT, "events": [{"date": "2026-01-05", "text": "The work arrived"}],
        "requested_outcome": "REQUEST_REVISION", **changes,
    }  # fmt: skip


def record(subject: str, **changes: Any) -> dict[str, Any]:
    return {
        "template_key": "work_fails_requirements",
        "summary": "Two of the five agreed screens are missing.",
        "evidence_considered": [{"kind": "SNAPSHOT", "ref": "SUBMISSIONS"}],
        "policy_sections": ["9.5"], "checklist": dict.fromkeys(CHECKS, True),
        "findings": "The submission holds three of the five agreed screens.",
        "finding_against": "DEVELOPER", "finding_subjects": [subject], "explanation": WHY,
        **changes,
    }  # fmt: skip


def said(api: Api, did: str, **body: Any) -> Any:
    return api.post(f"{BASE}/disputes/{did}/statements",
                    json={"body": "My side, with the facts.", **body})  # fmt: skip


def view(api: Api, did: str) -> dict[str, Any]:
    r = api.get(f"{BASE}/disputes/{did}")
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def test_a_case_from_direct_talks_to_a_decided_appeal(  # noqa: PLR0915
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    pid, mid = live["pid"], live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    opened = api.post(f"{BASE}/disputes", json=case_form(pid, mid))
    assert opened.status_code == 201, opened.text
    did = opened.json()["id"]
    mine = view(api, did)
    assert (mine["status"], mine["view"], mine["can_withdraw"]) == ("NEGOTIATION", "PARTY", True)
    assert mine["process"]["can_escalate"] is True

    # Direct talks: a message, an offer the other side declines, then the formal case.
    assert said(api2, did, kind="STATEMENT").status_code == 409  # not that stage's words
    assert said(api2, did, kind="NEGOTIATION", terms=["m1.c1"]).status_code == 201
    assert said(api2, did, terms=["m1.c999"]).status_code == 422
    terms = {"outcome": {"kind": "PARTIAL", "release_bp": 5000}}
    shown = api.post(f"{BASE}/disputes/{did}/offers/preview", json=terms).json()
    assert all(p["user_id"] is None for p in shown["postings"] if p["account"] == "MEMBER")
    stale = api.post(f"{BASE}/disputes/{did}/offers", json={**terms, "preview_hash": "0" * 64})
    assert (stale.status_code, _code(stale)) == (409, "PREVIEW_STALE")
    made = api.post(f"{BASE}/disputes/{did}/offers",
                    json={**terms, "preview_hash": shown["preview_hash"]})  # fmt: skip
    assert made.status_code == 201, made.text
    offer = view(api2, did)["process"]["offers"][0]
    assert (offer["mine"], offer["outcome"]["release_bp"]) == (False, 5000)
    assert api2.post(f"{BASE}/offers/{offer['id']}/decline", headers=key()).status_code == 200
    k = key()
    assert api2.post(f"{BASE}/disputes/{did}/escalate", headers=k).json()["status"] == "EVIDENCE"
    assert api2.post(f"{BASE}/disputes/{did}/escalate", headers=k).status_code == 200  # a repeat
    again = api2.post(f"{BASE}/disputes/{did}/escalate", headers=key())
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    assert said(api, did).json()["kind"] == "STATEMENT"
    assert said(api2, did).status_code == 201
    assert view(api, did)["status"] == "UNDER_REVIEW"  # everyone has answered

    # The investigation.
    admin = api3.sign_in_as("ADMIN")
    case = f"{BASE}/admin/disputes/{did}"
    waiting = api3.get(f"{BASE}/admin/disputes", params={"show": "UNASSIGNED"}).json()
    assert did in {i["id"] for i in waiting["items"]} or waiting["next_cursor"]
    assert api3.post(f"{case}/claim", json={"no_conflict": False}).status_code == 422
    taken = api3.post(f"{case}/claim", json={"no_conflict": True})
    assert taken.status_code == 200, taken.text
    detail = taken.json()
    assert (detail["can_decide"], detail["process"]["assigned_to_me"]) == (True, True)
    lead = next(p for p in detail["process"]["people"] if not p["is_client"])["user_id"]
    ask = {"addressed_to": lead, "question": "Where are the two screens the list names last?"}
    assert api3.post(f"{case}/info-requests", json=ask).status_code == 201
    assert view(api, did)["process"]["questions"] == []  # addressed to the lead only
    question = view(api2, did)["process"]["questions"][0]
    stolen = said(api, did, kind="INFO_ANSWER", info_request_id=question["id"])
    assert stolen.status_code == 404
    assert said(api2, did, kind="INFO_ANSWER", info_request_id=question["id"]).status_code == 201
    assert api3.post(f"{case}/notes", json={"body": SECRET}).status_code == 201
    assert api3.get(f"{case}/notes").json()["items"][0]["body"] == SECRET
    templates = api3.get(f"{BASE}/admin/decision-templates").json()["items"]
    assert len(templates) == 12
    assert set(templates[0]) == {"key", "situation", "finding", "decision", "reason"}

    # The decision: a step-up, the preview's hash and all nine checks; the money waits.
    outcome = {"outcome": {"kind": "REFUND"}}
    seen = api3.post(f"{case}/decision/preview", json=outcome).json()
    form = record(lead, **outcome, preview_hash=seen["preview_hash"])
    unproved = api3.post(f"{case}/decision", json=form, headers=key())
    assert (unproved.status_code, _code(unproved)) == (403, "STEP_UP_REQUIRED")
    _step_up(api3, admin)
    unchecked = {**form, "checklist": {**form["checklist"], "messages": False}}
    assert api3.post(f"{case}/decision", json=unchecked, headers=key()).status_code == 422
    for extra in ("decided_by", "sha256", "status", "held_outcome"):
        bad = api3.post(f"{case}/decision", json={**form, extra: "x"}, headers=key())
        assert bad.status_code == 422, extra
    same = key()
    decided = api3.post(f"{case}/decision", json=form, headers=same)
    assert decided.status_code == 200, decided.text
    assert api3.post(f"{case}/decision", json=form, headers=same).status_code == 200  # a repeat
    escrow = "SELECT status::text FROM escrows WHERE milestone_id = :m"
    assert _sql(migration_url, escrow, m=mid)[0][0] == "FROZEN"

    for who in (api, api2):
        text = who.get(f"{BASE}/disputes/{did}").text
        assert SECRET not in text
        assert str(admin.user_id) not in text
    party = view(api2, did)
    decision = party["process"]["decisions"][0]
    assert (party["status"], party["outcome"]["waiting"]) == ("APPEAL_WINDOW", True)
    assert (decision["decided_by"], decision["finding_against"]) == (None, "DEVELOPER")
    assert party["process"]["can_appeal"] is True

    # A teammate sees the stage, and nothing of the decision while it can be appealed.
    as_dev(api2, other_member(live, migration_url))
    watcher = view(api2, did)
    assert (watcher["view"], watcher["process"], watcher["outcome"]) == ("OBSERVER", None, None)
    assert api2.get(f"{BASE}/disputes/{did}/offers").status_code == 404
    as_dev(api2, live["lead"])

    # The appeal: a senior admin who had no part in it, never the admin who decided.
    appeal = {"parts": ["OUTCOME"], "grounds": WHY}
    assert api2.post(f"{BASE}/disputes/{did}/appeals", json=appeal).status_code == 201
    twice = api2.post(f"{BASE}/disputes/{did}/appeals", json=appeal)
    assert (twice.status_code, _code(twice)) == (409, "INVALID_STATE")
    aid = api2.get(f"{BASE}/disputes/{did}/appeals").json()["items"][0]["id"]
    _sql(migration_url, "UPDATE users SET admin_senior = true WHERE id = :u RETURNING id",
         u=admin.user_id)  # fmt: skip
    own = api3.post(f"{BASE}/admin/appeals/{aid}/claim", json={"no_conflict": True})
    assert (own.status_code, _code(own)) == (403, "CONFLICT_OF_INTEREST")
    api3.client.cookies.clear()
    senior = api3.sign_in_as("ADMIN")
    refused = api3.post(f"{BASE}/admin/appeals/{aid}/claim", json={"no_conflict": True})
    assert refused.json()["error"]["fields"] == {"conflict": "NOT_SENIOR"}
    _sql(migration_url, "UPDATE users SET admin_senior = true WHERE id = :u RETURNING id",
         u=senior.user_id)  # fmt: skip
    queue = api3.get(f"{BASE}/admin/appeals").json()
    assert aid in {i["id"] for i in queue["items"]} or queue["next_cursor"]
    claimed = api3.post(f"{BASE}/admin/appeals/{aid}/claim", json={"no_conflict": True})
    assert claimed.status_code == 200, claimed.text
    _step_up(api3, senior)
    confirm = record(lead, result="CONFIRMED")
    ended = api3.post(f"{BASE}/admin/appeals/{aid}/decision", json=confirm, headers=key())
    assert (ended.status_code, ended.json()["status"]) == (200, "RESOLVED"), ended.text
    assert _sql(migration_url, escrow, m=mid)[0][0] == "REFUNDED"
    closed = api3.post(f"{case}/close", json={"note": "Everything was carried out."})
    assert closed.json()["status"] == "CLOSED"
    assert said(api, did).status_code == 409


def test_a_stranger_finds_nothing(api: Api, api2: Api, live: dict[str, Any]) -> None:  # noqa: F811
    pid, mid = live["pid"], live["design"]["milestone_id"]
    form = case_form(pid, mid, category="SCOPE", requested_outcome="REVISED_SCOPE")
    did = api.post(f"{BASE}/disputes", json=form).json()["id"]
    api2.client.cookies.clear()
    api2.sign_in_as("DEVELOPER")
    assert api2.post(f"{BASE}/disputes", json=form).status_code == 404
    for path in ("", "/offers", "/appeals"):
        assert api2.get(f"{BASE}/disputes/{did}{path}").status_code == 404, path
    for path in ("escalate", "accept-decision"):
        assert api2.post(f"{BASE}/disputes/{did}/{path}", headers=key()).status_code == 404, path
    assert api2.get(f"{BASE}/admin/disputes/overview").status_code == 404


def test_a_conduct_case_shows_observers_no_names(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    """An allegation is not a finding, and teammates are not its audience."""
    pid = live["pid"]
    lead, member = (str(r[0]) for r in _sql(
        migration_url,
        "SELECT tm.developer_id FROM team_members tm JOIN teams t ON t.id = tm.team_id "
        "WHERE t.project_id = :p AND tm.status = 'ACTIVE' ORDER BY tm.is_lead DESC LIMIT 2", p=pid,
    ))  # fmt: skip
    form = case_form(pid, live["design"]["milestone_id"], category="MISCONDUCT",
                     requested_outcome="MEASURE", respondent_id=member, serious=True)  # fmt: skip
    r = api2.post(f"{BASE}/disputes", json=form)  # the lead, about a teammate
    assert (r.status_code, r.json()["status"]) == (201, "EVIDENCE"), (r.text, lead)
    seen = view(api, r.json()["id"])  # the client watches
    assert (seen["view"], seen["opener"], seen["respondent"], seen["claim"]) == (
        "OBSERVER", "A participant", "A participant", None)  # fmt: skip


def test_the_dashboard_counts_what_waits(
    api: Api, api3: Api, live: dict[str, Any],  # noqa: F811
) -> None:  # fmt: skip
    api3.sign_in_as("ADMIN")
    before = api3.get(f"{BASE}/admin/disputes/overview").json()
    form = case_form(live["pid"], live["design"]["milestone_id"], category="COMMUNICATION",
                     requested_outcome="DIRECTIONS",
                     respondent_id=live["lead"].user_id)  # fmt: skip
    did = api.post(f"{BASE}/disputes", json=form).json()["id"]
    after = api3.get(f"{BASE}/admin/disputes/overview").json()
    for name, more in (("total", 1), ("open", 1), ("pending_responses", 1), ("overdue", 0)):
        assert after[name] - before[name] == more, name
    late = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    moved = api3.post(f"{BASE}/__test__/disputes/{did}/stage-deadline", json={"deadline": late})
    assert moved.status_code == 204
    assert api3.get(f"{BASE}/admin/disputes/overview").json()["overdue"] == before["overdue"] + 1
    listed = api3.get(f"{BASE}/admin/disputes", params={"show": "OVERDUE"}).json()
    assert did in {i["id"] for i in listed["items"]} or listed["next_cursor"]
    assert api3.get(f"{BASE}/admin/disputes", params={"show": "NOISE"}).status_code == 422
    assert api3.get(f"{BASE}/admin/disputes/{uuid.uuid4()}").status_code == 404
