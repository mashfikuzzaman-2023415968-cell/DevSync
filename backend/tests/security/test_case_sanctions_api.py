"""Sanctions inside a dispute (spec §25.6.3 stage 4–5, §25.7; D384, D386): a protective measure
while the case is open, sanctions in the decision, and what an appeal of the decision does to them.

api is the client, api2 the lead, api3 an admin. Modules driven: `app/services/case_sanctions.py`,
`app/services/dispute_decisions.py`, `app/services/appeals.py`."""

from __future__ import annotations

from typing import Any

import pytest

from tests.api.test_fair_work_scenarios import Case, opened, state
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.money_world import key
from tests.security.sanction_world import (
    GROUNDS,
    admin_in,
    issue,
    make_senior,
    mine,
    sanction,
    status_of,
)
from tests.security.test_dispute_cases_api import case_form, record, said, view
from tests.security.test_disputes_api import _step_up
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live, submit  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]


def _case(api: Api, api2: Api, api3: Api, live: dict[str, Any]) -> Case:  # noqa: F811
    """A case its investigator has taken, with a fresh step-up."""
    mid = live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    case = Case(api, api2, api3, opened(api, case_form(live["pid"], mid)))
    _step_up(api3, case.investigate())
    return case


def _decide(case: Case, lead: str, *sanctions: dict[str, Any]) -> Any:
    outcome = {"kind": "REFUND"}
    shown = case.admin.post(f"{case.at}/decision/preview", json={"outcome": outcome}).json()
    return case.admin.post(
        f"{case.at}/decision", headers=key(),
        json=record(lead, outcome=outcome, preview_hash=shown["preview_hash"],
                    sanctions=list(sanctions)),
    )  # fmt: skip


def _appealed(case: Case, by: Api, url: str) -> str:
    """The decision's appeal, claimed by a senior admin signed in on the admin's client."""
    r = by.post(f"{BASE}/disputes/{case.did}/appeals",
                json={"parts": ["SANCTION"], "grounds": GROUNDS})  # fmt: skip
    assert r.status_code == 201, r.text
    aid = by.get(f"{BASE}/disputes/{case.did}/appeals").json()["items"][0]["id"]
    admin_in(case.admin, url, senior=True)
    at = f"{BASE}/admin/appeals/{aid}"
    assert case.admin.post(f"{at}/claim", json={"no_conflict": True}).status_code == 200
    return at


def test_a_suspended_party_still_answers_appeals_and_wins(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    lead = live["lead"]
    case = _case(api, api2, api3, live)
    # Not for someone the finding isn't about, not by an ordinary admin as a ban.
    client = _sql(migration_url, "SELECT client_id FROM projects WHERE id = :p", p=live["pid"])
    stranger = {**sanction("FORMAL_WARNING"), "user_id": str(client[0][0])}
    assert _decide(case, lead.user_id, stranger).status_code == 422
    ban = {**sanction("BAN"), "user_id": lead.user_id}
    refused = _decide(case, lead.user_id, ban)
    assert (refused.status_code, _code(refused)) == (403, "ROLE_NOT_ALLOWED")
    assert view(api, case.did)["status"] == "UNDER_REVIEW"  # nothing was written

    measure = {**sanction("SUSPENSION", days=10), "user_id": lead.user_id}
    r = _decide(case, lead.user_id, measure)
    assert r.status_code == 200, r.text
    assert status_of(migration_url, lead.user_id) == "SUSPENDED"
    assert api2.get(f"{BASE}/me").status_code == 401

    # Signed in again, the person reads the decision and appeals it; the other side doesn't see
    # the sanction, and it can't be appealed a second time on its own.
    assert api2.login(lead).json()["restricted"] is True
    own = view(api2, case.did)["process"]["decisions"][0]["sanctions"]
    assert [s["kind"] for s in own] == ["SUSPENSION"]
    assert view(api, case.did)["process"]["decisions"][0]["sanctions"] == []
    assert "SUSPENSION" not in api.get(f"{BASE}/disputes/{case.did}").text
    item = mine(api2)["items"][0]
    assert (item["appeal_with_case"], item["can_appeal"]) == (True, False)
    alone = api2.post(f"{BASE}/me/sanctions/{item['id']}/appeal", json={"grounds": GROUNDS})
    assert (alone.status_code, _code(alone)) == (409, "INVALID_STATE")

    at = _appealed(case, api2, migration_url)
    r = case.admin.post(f"{at}/decision", headers=key(), json=record(
        lead.user_id, result="MODIFIED", overturn_sanctions=[item["id"]],
        sanctions=[{**sanction("FORMAL_WARNING"), "user_id": lead.user_id}],
    ))  # fmt: skip
    assert r.status_code == 200, r.text
    assert status_of(migration_url, lead.user_id) == "ACTIVE"
    api2.login(lead)
    after = {s["kind"]: s["status"] for s in mine(api2)["items"]}
    assert after == {"SUSPENSION": "OVERTURNED", "FORMAL_WARNING": "ACTIVE"}
    # The case is over: neither the page nor the notice offers another appeal.
    assert not any(s["appeal_with_case"] or s["can_appeal"] for s in mine(api2)["items"])
    told = "SELECT body FROM notifications WHERE user_id = :u AND type = 'SANCTION_ISSUED'"
    bodies = [b for (b,) in _sql(migration_url, told, u=lead.user_id)]
    assert sum("appeal it with the decision" in b for b in bodies) == 1  # the first decision's
    assert sum("can't be appealed again" in b for b in bodies) == 1  # the appeal's own
    assert state(migration_url, live["design"]["milestone_id"])[1] == "REFUNDED"  # outcome kept


@pytest.mark.parametrize("result", ["CONFIRMED", "REVERSED"])
def test_a_ban_in_a_decision_waits_for_the_appeal(  # noqa: PLR0917 - fixtures
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
    result: str,
) -> None:  # fmt: skip
    lead = live["lead"]
    case = _case(api, api2, api3, live)
    assert case.investigator is not None
    make_senior(migration_url, case.investigator)
    r = _decide(case, lead.user_id, {**sanction("BAN"), "user_id": lead.user_id})
    assert r.status_code == 200, r.text
    api2.login(lead)
    assert mine(api2)["final"] is False
    kept = "SELECT count(*) FROM banned_identities WHERE sanction_id = :s"
    ban = mine(api2)["items"][0]["id"]
    at = _appealed(case, api2, migration_url)
    form = record(lead.user_id, result=result)
    if result == "REVERSED":
        outcome = {"kind": "RELEASE_FULL"}
        shown = case.admin.post(f"{at}/decision/preview", json={"outcome": outcome}).json()
        form.update(outcome=outcome, preview_hash=shown["preview_hash"])
    r = case.admin.post(f"{at}/decision", headers=key(), json=form)
    assert r.status_code == 200, r.text
    confirmed = result == "CONFIRMED"
    assert status_of(migration_url, lead.user_id) == ("SUSPENDED" if confirmed else "ACTIVE")
    if not confirmed:
        api2.login(lead)
    assert mine(api2)["final"] is confirmed
    assert _sql(migration_url, kept, s=ban)[0][0] == (2 if confirmed else 0)


def test_a_protective_measure_is_the_investigators_and_ends_with_the_decision(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    lead = live["lead"]
    case = _case(api, api2, api3, live)
    url = f"{BASE}/admin/users/{lead.user_id}/sanctions"
    body = {**sanction("RESTRICTION", scopes=["MESSAGING"]), "dispute_id": case.did}
    for kind in ("FORMAL_WARNING", "BAN"):  # only what protects
        assert case.admin.post(url, json={**sanction(kind), "dispute_id": case.did}
                               ).status_code == 422  # fmt: skip
    outsider = api.seed("DEVELOPER")
    r = case.admin.post(f"{BASE}/admin/users/{outsider.user_id}/sanctions", json=body)
    assert (r.status_code, list(r.json()["error"]["fields"])) == (422, ["dispute_id"])
    r = case.admin.post(url, json=body)
    assert r.status_code == 201, r.text
    item = mine(api2)["items"][0]
    assert (item["protective"], item["can_appeal"]) == (True, True)
    assert said(api2, case.did).status_code in (201, 409)  # never the restriction's answer
    shown = case.admin.get(case.at).json()["process"]
    assert [(s["protective"], s["kind"]) for s in shown["sanctions"]] == [(True, "RESTRICTION")]
    assert shown["can_ban"] is False

    r = _decide(case, lead.user_id)
    assert r.status_code == 200, r.text
    assert mine(api2)["items"][0]["status"] == "LIFTED"


def test_a_suspended_person_adds_files_only_for_their_open_case(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    lead, mid = live["lead"], live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    admin_in(api3, migration_url)
    issue(api3, lead.user_id, "SUSPENSION")
    api2.login(lead)
    files = {"file": ("proof.txt", b"The five screens and their dates.", "text/plain")}
    url = f"{BASE}/projects/{live['pid']}/files"
    refused = api2.post(url, files=files)
    assert (refused.status_code, _code(refused)) == (403, "ACCOUNT_SUSPENDED")
    did = opened(api, case_form(live["pid"], mid))
    added = api2.post(url, files=files)
    assert added.status_code == 201, added.text
    said_ = said(api2, did, kind="NEGOTIATION", file_ids=[added.json()["id"]])
    assert said_.status_code == 201, said_.text
    assert api2.get(url).status_code == 403  # the project's other files stay closed
