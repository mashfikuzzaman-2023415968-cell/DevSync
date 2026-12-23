"""Reports (spec §25.8, §25.3.5; D388): `app/api/v1/reports.py`, `app/api/v1/admin_reports.py`,
`app/services/reports.py`.

On a completed project (api the client, api2 the lead, api3 the other member) the client reports
the lead's review of them. The reported person never learns who reported: a marker in the report
is searched for in everything the lead can read afterwards."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.money_world import key
from tests.security.sanction_world import REASON, admin_in, issue, sanction
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_reputation_update_api import completed  # noqa: F401 - fixture
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.test_team_api import confirmed  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]
MARKER = "report-marker-55120"
TEXT = f"The comment names a private matter and should not be public ({MARKER})."
NOTE = "Checked the review against the content rules."


def _report(api: Api, kind: str, target: str, category: str = "REVIEW_CONTENT") -> Any:
    body = {"target_type": kind, "target_id": target, "category": category, "description": TEXT}
    return api.post(f"{BASE}/reports", json=body)


def _queue(admin: Api) -> list[Any]:
    """Every page of the open queue: other tests' reports may wait in the same database."""
    items: list[Any] = []
    params: dict[str, str] = {}
    while True:
        page = admin.get(f"{BASE}/admin/reports", params=params).json()
        items += page["items"]
        if not page["next_cursor"]:
            return items
        params = {"cursor": page["next_cursor"]}


def _review_of(url: str, pid: str, dev: str) -> str:
    return str(_sql(url, "SELECT id FROM reviews WHERE project_id = :p AND reviewer_id = :d "
                         "AND kind = 'DEV_TO_CLIENT'", p=pid, d=dev)[0][0])  # fmt: skip


def _notes(url: str, user_id: str, kind: str) -> list[Any]:
    return _sql(url, "SELECT body FROM notifications WHERE user_id = :u AND type = :t",
                u=user_id, t=kind)  # fmt: skip


def test_a_review_comment_is_reported_and_hidden_without_naming_anyone(
    api: Api, api2: Api, api3: Api, completed: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    client, lead = completed["client"], completed["lead"]
    rid = _review_of(migration_url, completed["pid"], lead.user_id)
    assert _report(api2, "REVIEW", rid).status_code == 422  # one's own
    assert _report(api, "REVIEW", str(uuid.uuid4())).status_code == 404
    # Malformed bodies, sent by another developer: every attempt counts towards the 5 reports a
    # day (tested in test_rate_limits.py), and the client still has reports to make below.
    api3.sign_in_as("DEVELOPER")
    for bad in ({"description": "Too short"}, {"category": "SPAM"}, {"target_type": "FILE"},
                {"reporter_id": lead.user_id}, {"file_ids": [str(uuid.uuid4())] * 6}):  # fmt: skip
        body = {"target_type": "REVIEW", "target_id": rid, "category": "OTHER",
                "description": TEXT, **bad}  # fmt: skip
        assert api3.post(f"{BASE}/reports", json=body).status_code == 422, bad
    stranger = {"target_type": "REVIEW", "target_id": rid, "category": "OTHER",
                "description": TEXT, "file_ids": [str(uuid.uuid4())]}  # fmt: skip
    assert api.post(f"{BASE}/reports", json=stranger).status_code == 422  # not the reporter's file
    made = _report(api, "REVIEW", rid)
    assert made.status_code == 201, made.text
    mine = made.json()
    assert (mine["status"], mine["target_label"]) == ("RECEIVED", "A review")
    assert MARKER not in made.text  # the description isn't echoed
    assert len(_notes(migration_url, client.user_id, "REPORT_RECEIVED")) == 1

    # The admin reads it with the reporter's name; opening it starts the review.
    admin = admin_in(api3, migration_url)
    assert mine["id"] in {i["id"] for i in _queue(api3)}
    seen = api3.get(f"{BASE}/admin/reports/{mine['id']}").json()
    assert (seen["status"], seen["reporter_id"], seen["target"]["can_hide"]) == (
        "UNDER_REVIEW", client.user_id, True)  # fmt: skip
    assert seen["description"] == TEXT
    hide = {"report_id": mine["id"], "reason_category": "PRIVATE_INFORMATION", "reason": REASON}
    wrong = api3.post(f"{BASE}/admin/review-responses/{rid}/hide", json=hide)
    assert wrong.status_code == 422  # the report names a review, not a response
    done = api3.post(f"{BASE}/admin/reviews/{rid}/hide-comment", json=hide, headers=key())
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["action"]) == ("ACTIONED", "HIDE_CONTENT")
    again = api3.post(f"{BASE}/admin/reports/{mine['id']}/action",
                      json={"action": "NONE", "note": NOTE})  # fmt: skip
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    row = _sql(migration_url, "SELECT comment_hidden, comment_hidden_reason, comment_hidden_by, "
                              "overall FROM reviews WHERE id = :r", r=rid)[0]  # fmt: skip
    assert row[:3] == (True, "Private information about someone", uuid.UUID(admin.user_id))
    assert row[3] is not None  # the stars stay

    # The reporter learns the outcome in general terms.
    assert api.get(f"{BASE}/me/reports").json()["items"][0]["status"] == "ACTIONED"
    [told] = _notes(migration_url, client.user_id, "REPORT_OUTCOME")
    assert "took action" in told[0]
    assert "review" not in told[0].lower().replace("reviewed", "")

    # The lead reads the review, their notices and their data, and finds no trace of who reported.
    api3.client.cookies.clear()
    api3.login(lead)
    reviews = api3.get(f"{BASE}/clients/{client.user_id}/reviews").json()["items"]
    [shown] = [r for r in reviews if r["id"] == rid]
    assert (shown["comment"], shown["hidden_reason"]) == (None, "Private information about someone")
    assert api3.get(f"{BASE}/me/reports").json()["items"] == []
    for url in ("/notifications", f"/clients/{client.user_id}/reviews", "/me", "/me/sanctions"):
        text = api3.get(f"{BASE}{url}").text
        assert MARKER not in text, url
        assert mine["id"] not in text, url
    assert _sql(migration_url, "SELECT count(*) FROM notifications WHERE user_id = :u AND "
                               "type LIKE 'REPORT%'", u=lead.user_id)[0][0] == 0  # fmt: skip
    assert api3.get(f"{BASE}/admin/reports/{mine['id']}").status_code == 404


def test_threats_come_first_raise_an_alert_and_pass_a_restriction(
    api: Api, api2: Api, api3: Api, completed: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    client, lead = completed["client"], completed["lead"]
    plain = _report(api, "USER", lead.user_id, "OTHER")
    threat = _report(api, "USER", lead.user_id, "HARASSMENT_OR_THREAT")
    assert (plain.status_code, threat.status_code) == (201, 201), threat.text
    alert = (
        "SELECT severity::text FROM platform_alerts WHERE type = 'report.threat' AND entity_id = :r"
    )
    alerts = _sql(migration_url, alert, r=threat.json()["id"])
    assert alerts == [("HIGH",)]
    admin_in(api3, migration_url)
    queue = _queue(api3)
    ids = [i["id"] for i in queue]
    assert ids.index(threat.json()["id"]) < ids.index(plain.json()["id"])  # though made later
    urgent = [i["urgent"] for i in queue]
    assert urgent[0] is True
    assert urgent == sorted(urgent, reverse=True)  # no other report comes before a threat
    issue(api3, client.user_id, "RESTRICTION", scopes=["OPENING_CASES"], days=3)
    held = _report(api, "USER", lead.user_id, "OTHER")
    assert (held.status_code, _code(held)) == (403, "RESTRICTED")
    assert _report(api, "USER", lead.user_id, "HARASSMENT_OR_THREAT").status_code == 201


def test_a_report_ends_in_a_sanction_a_case_or_nothing(
    api: Api, api2: Api, api3: Api, completed: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    client, lead, pid = completed["client"], completed["lead"], completed["pid"]
    ids = [_report(api, "USER", lead.user_id, "OTHER").json()["id"] for _ in range(3)]
    admin = admin_in(api3, migration_url)

    def act(rid: str, **body: Any) -> Any:
        return api3.post(f"{BASE}/admin/reports/{rid}/action", json={"note": NOTE, **body})

    assert act(ids[0], action="SANCTION").status_code == 422  # without the sanction
    assert act(ids[0], action="NONE", hide_rule="ABUSE").status_code == 422
    assert act(ids[0], action="HIDE_CONTENT", hide_rule="ABUSE").status_code == 422  # a person
    r = act(ids[0], action="SANCTION", sanction=sanction("FORMAL_WARNING"))
    assert r.status_code == 200, r.text
    source = _sql(migration_url, "SELECT source, source_id FROM user_sanctions WHERE user_id = :u",
                  u=lead.user_id)  # fmt: skip
    assert source == [("REPORT", uuid.UUID(ids[0]))]

    about = "An admin reviewed a report about conduct in this project and opens this case."
    assert act(ids[1], action="MISCONDUCT_CASE", description=about).status_code == 422  # no project
    other = str(uuid.uuid4())
    assert act(ids[1], action="MISCONDUCT_CASE", description=about, project_id=other
               ).status_code == 422  # fmt: skip
    r = act(ids[1], action="MISCONDUCT_CASE", description=about, project_id=pid)
    assert r.status_code == 200, r.text
    case = r.json()["misconduct_case_id"]
    row = _sql(migration_url, "SELECT category::text, origin, opened_by, respondent_id "
                              "FROM disputes WHERE id = :d", d=case)[0]  # fmt: skip
    assert row == ("MISCONDUCT", "ADMIN", uuid.UUID(admin.user_id), uuid.UUID(lead.user_id))
    theirs = api2.get(f"{BASE}/disputes/{case}")
    assert theirs.status_code == 200, theirs.text
    assert MARKER not in theirs.text
    assert client.user_id not in str(theirs.json()["process"])

    assert act(ids[2], action="NONE").status_code == 200
    statuses = {i["id"]: i["status"] for i in api.get(f"{BASE}/me/reports").json()["items"]}
    assert [statuses[i] for i in ids] == ["ACTIONED", "ACTIONED", "NO_ACTION"]
    told = _notes(migration_url, client.user_id, "REPORT_OUTCOME")
    assert sum("no breach" in t[0] for t in told) == 1


def test_an_admin_never_handles_a_report_they_made_or_one_about_them(
    api: Api, api2: Api, api3: Api, completed: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    admin = admin_in(api3, migration_url)
    lead = completed["lead"]
    mine = _report(api3, "USER", lead.user_id, "OTHER")
    assert mine.status_code == 201, mine.text
    seen = api3.get(f"{BASE}/admin/reports/{mine.json()['id']}").json()
    assert (seen["status"], seen["can_act"]) == ("RECEIVED", False)
    r = api3.post(f"{BASE}/admin/reports/{mine.json()['id']}/action",
                  json={"action": "NONE", "note": NOTE})  # fmt: skip
    assert (r.status_code, _code(r)) == (403, "CONFLICT_OF_INTEREST")
    about = _report(api, "USER", admin.user_id, "OTHER").json()["id"]
    assert about not in {i["id"] for i in _queue(api3)}
    assert api3.get(f"{BASE}/admin/reports/{about}").status_code == 404
    page = api3.get(f"{BASE}/admin/reports", params={"cursor": "nonsense"})
    assert page.status_code == 400


def test_workspace_items_are_reported_only_by_people_who_can_read_them(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    thread = api2.post(f"{BASE}/projects/{live['pid']}/threads",
                       json={"title": "Release checklist", "body": "Draft below"})  # fmt: skip
    assert thread.status_code == 201, thread.text
    post = _sql(migration_url, "SELECT id FROM discussion_posts WHERE thread_id = :t",
                t=thread.json()["id"])[0][0]  # fmt: skip
    api3.client.cookies.clear()
    api3.sign_in_as("DEVELOPER")
    assert _report(api3, "DISCUSSION_POST", str(post), "OTHER").status_code == 404
    assert _report(api, "DISCUSSION_POST", str(post), "OTHER").status_code == 201


def test_whoever_reported_it_never_takes_the_case_made_from_their_report(
    api: Api, api2: Api, api3: Api, completed: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    """An admin may report someone; the misconduct case another admin opens from that report is
    never theirs to investigate or decide (REPORTED_IT, §25.8)."""
    admin_in(api2, migration_url)
    mine = _report(api2, "USER", completed["lead"].user_id, "OTHER")
    assert mine.status_code == 201, mine.text
    admin_in(api3, migration_url)
    about = "An admin reviewed a report about conduct in this project and opens this case."
    r = api3.post(f"{BASE}/admin/reports/{mine.json()['id']}/action", json={
        "note": NOTE, "action": "MISCONDUCT_CASE", "description": about,
        "project_id": completed["pid"]})  # fmt: skip
    assert r.status_code == 200, r.text
    case = r.json()["misconduct_case_id"]
    taken = api2.post(f"{BASE}/admin/disputes/{case}/claim", json={"no_conflict": True})
    assert (taken.status_code, _code(taken)) == (403, "CONFLICT_OF_INTEREST"), taken.text
    assert taken.json()["error"]["fields"]["conflict"] == "REPORTED_IT"
