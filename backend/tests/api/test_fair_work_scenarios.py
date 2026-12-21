"""The ten scenarios of the policy's Part 15 over HTTP (spec §25.16), one test each: what the
platform does when a client won't pay, work is incomplete, extra work is asked for, a deadline is
missed, a client is silent, a developer disappears, an item isn't genuine, someone appeals, an
admin has a conflict, and someone accepts an old policy version.

api is the client, api2 the lead, api3 an admin; each test starts from one started project with its
first milestone funded. The rules behind each step have their own tests; these check that the
pieces lead to the result the policy promises, and that money moves only then."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from app.services import submissions
from tests.agreements import UNMET
from tests.helpers import Api, SeededUser
from tests.security.conftest import api3, world  # noqa: F401 - fixtures
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.money_world import key
from tests.security.policy_world import (
    ACCEPT,
    FAR,
    draft,
    later_versions,  # noqa: F401 - fixture
    publish,
    set_time,
    versions,
)
from tests.security.test_dispute_cases_api import case_form, record, said, view
from tests.security.test_disputes_api import _step_up
from tests.security.test_funding_api import by_name, payments, ready  # noqa: F401
from tests.security.test_submissions_api import approve, live, other_member, submit  # noqa: F401

pytestmark = [pytest.mark.api, pytest.mark.security]


class Case:
    """One dispute and the three people who take it through its stages."""

    def __init__(self, client: Api, lead: Api, admin: Api, did: str) -> None:
        self.client, self.lead, self.admin, self.did = client, lead, admin, did
        self.at = f"{BASE}/admin/disputes/{did}"
        self.investigator: SeededUser | None = None

    def investigate(self) -> SeededUser:
        """Both sides state their case, and an admin takes it."""
        if view(self.client, self.did)["status"] == "NEGOTIATION":
            r = self.client.post(f"{BASE}/disputes/{self.did}/escalate", headers=key())
            assert r.status_code == 200, r.text
        assert said(self.client, self.did).status_code == 201
        assert said(self.lead, self.did).status_code == 201
        assert view(self.client, self.did)["status"] == "UNDER_REVIEW"
        self.admin.client.cookies.clear()
        self.investigator = self.admin.sign_in_as("ADMIN")
        r = self.admin.post(f"{self.at}/claim", json={"no_conflict": True})
        assert r.status_code == 200, r.text
        return self.investigator

    def decide(self, outcome: dict[str, Any], **changes: Any) -> dict[str, Any]:
        admin = self.investigator or self.investigate()
        shown = self.admin.post(f"{self.at}/decision/preview", json={"outcome": outcome})
        assert shown.status_code == 200, shown.text
        _step_up(self.admin, admin)
        people = self.admin.get(self.at).json()["process"]["people"]
        lead = next(p["user_id"] for p in people if not p["is_client"])
        client = next((p["user_id"] for p in people if p["is_client"]), lead)
        against = changes.pop("against", "DEVELOPER")
        form = record(
            lead, outcome=outcome, preview_hash=shown.json()["preview_hash"],
            finding_against=against,
            finding_subjects={"DEVELOPER": [lead], "CLIENT": [client], "NONE": []}[against],
            template_key=None, **changes,
        )  # fmt: skip
        r = self.admin.post(f"{self.at}/decision", json=form, headers=key())
        assert r.status_code == 200, r.text
        return r.json()  # type: ignore[no-any-return]

    def accept(self) -> str:
        for side in (self.client, self.lead):
            r = side.post(f"{BASE}/disputes/{self.did}/accept-decision", headers=key())
            assert r.status_code == 200, r.text
        return str(view(self.client, self.did)["status"])


def opened(by: Api, form: dict[str, Any]) -> str:
    r = by.post(f"{BASE}/disputes", json=form)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def state(url: str, mid: str) -> tuple[str, str]:
    row = _sql(
        url,
        "SELECT m.status::text, e.status::text FROM milestones m "
        "JOIN escrows e ON e.milestone_id = m.id WHERE m.id = :m",
        m=mid,
    )[0]
    return str(row[0]), str(row[1])


def paid(url: str, mid: str) -> int:
    """What the milestone's escrow has paid to developers, from the ledger: an approval and a
    decision post there alike. A refund goes to the client and doesn't count."""
    return int(
        _sql(
            url,
            "SELECT coalesce(sum(e.amount_paisa), 0) FROM ledger_entries e "
            "JOIN accounts a ON a.id = e.account_id JOIN users u ON u.id = a.owner_id "
            "WHERE u.role = 'DEVELOPER' AND e.amount_paisa > 0 AND e.transaction_id IN ("
            "SELECT x.transaction_id FROM ledger_entries x JOIN accounts b ON b.id = x.account_id "
            "WHERE b.milestone_id = :m AND x.amount_paisa < 0)",
            m=mid,
        )[0][0]
    )


def test_1_a_client_cannot_keep_the_money_of_accepted_work(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    """Approving pays at once and can't be taken back; refusing to approve work that meets the
    agreement ends in the release an admin decides, with a finding against the client."""
    mid = live["design"]["milestone_id"]
    sub = submit(api2, mid).json()
    refused = {"reason": "INCOMPLETE", "comment": "Not what I hoped for.", "unmet_criteria": UNMET}
    assert api.post(f"{BASE}/submissions/{sub['id']}/request-changes",
                    json=refused).status_code == 200  # fmt: skip
    did = opened(api2, case_form(live["pid"], mid, category="PAYMENT",
                                 requested_outcome="RELEASE_FULL"))  # fmt: skip
    case = Case(api, api2, api3, did)
    case.decide({"kind": "RELEASE_FULL"}, against="CLIENT")
    assert (state(migration_url, mid)[1], paid(migration_url, mid)) == ("FROZEN", 0)
    assert case.accept() == "RESOLVED"
    assert state(migration_url, mid) == ("PAID", "RELEASED")
    assert paid(migration_url, mid) > 0
    # Paid work is final: the client can't open a case to get it back.
    late = api.post(f"{BASE}/disputes", json=case_form(live["pid"], mid))
    assert late.status_code == 409, late.text


def test_2_incomplete_work_is_revised_not_paid(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    mid = live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    case = Case(api, api2, api3, opened(api, case_form(live["pid"], mid)))
    case.decide({"kind": "REQUEST_REVISION", "extra_days": 3, "unmet_criteria": UNMET})
    # Directions that keep the work moving apply at once; no money moved either way.
    assert (state(migration_url, mid)[0], paid(migration_url, mid)) == ("ACTIVE", 0)
    again = submit(api2, mid)
    assert again.status_code == 201, again.text
    assert again.json()["round"] == 2
    kept = _sql(migration_url, "SELECT reason::text, jsonb_array_length(unmet_criteria) FROM "
                "milestone_submissions WHERE milestone_id = :m AND round = 1", m=mid)  # fmt: skip
    assert tuple(kept[0]) == ("INCOMPLETE", len(UNMET))  # the developer reads what is missing


def test_3_extra_features_need_an_agreed_price(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    pid, mid = live["pid"], live["design"]["milestone_id"]
    sub = submit(api2, mid).json()
    extra = [{"criterion_id": "c99", "explanation": "There is no loyalty page."}]
    wish = {"reason": "INCOMPLETE", "comment": "Please add loyalty.", "unmet_criteria": extra}
    refused = api.post(f"{BASE}/submissions/{sub['id']}/request-changes", json=wish)
    assert refused.status_code == 422, refused.text  # not something they agreed on
    case = Case(api, api2, api3, opened(api2, case_form(
        pid, mid, category="SCOPE", requested_outcome="REVISED_SCOPE")))  # fmt: skip
    case.decide({"kind": "REVISED_SCOPE"}, against="CLIENT")
    before = by_name(payments(api, pid))["Design"]["gross_paisa"]
    order = {
        "kind": "CHANGE_ORDER", "milestone_id": mid, "name": "Loyalty points", "duration_days": 3,
        "extra_paisa": 1_500_000, "added_deliverables": ["A loyalty page"],
        "added_criteria": ["Points add up per order."],
        "description": "The extra work the decision says needs its own price.",
    }  # fmt: skip
    change = api.post(f"{BASE}/projects/{pid}/plan-changes", json=order).json()
    r = api2.post(f"{BASE}/plan-changes/{change['id']}/approve", json={}, headers=key())
    assert r.status_code == 200, r.text
    after = by_name(payments(api, pid))
    assert after["Design"]["gross_paisa"] == before
    assert after["Loyalty points"]["gross_paisa"] == 1_500_000


def test_4_a_missed_deadline_gets_new_dates_both_can_read(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    pid, mid = live["pid"], live["design"]["milestone_id"]
    agreement = f"{BASE}/projects/{pid}/agreement"
    before = api.get(agreement).json()
    case = Case(api, api2, api3, opened(api, case_form(
        pid, mid, category="DEADLINE", requested_outcome="EXTENSION")))  # fmt: skip
    case.decide({"kind": "EXTENSION", "extra_days": 4}, against="NONE")
    now = api2.get(agreement).json()
    assert (now["version"], now["status"]) == (before["version"] + 1, "ACCEPTED")

    def days(a: dict[str, Any]) -> int:
        return int(next(m["duration_days"] for m in a["terms"]["milestones"] if m["id"] == mid))

    assert days(now) == days(before) + 4


def test_5_a_silent_client_does_not_hold_up_the_payment(
    api: Api, api2: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    mid = live["design"]["milestone_id"]
    sub = submit(api2, mid).json()
    due = datetime.fromisoformat(sub["auto_approve_at"])
    _job(submissions.auto_approve_due(due - timedelta(seconds=1)))
    assert (state(migration_url, mid)[0], paid(migration_url, mid)) == ("SUBMITTED", 0)
    _job(submissions.auto_approve_due(due))
    assert state(migration_url, mid) == ("PAID", "RELEASED")
    assert paid(migration_url, mid) > 0


def test_6_an_absent_developer_is_replaced_after_seven_days(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    pid, mid = live["pid"], live["design"]["milestone_id"]
    gone = other_member(live, migration_url)
    form = case_form(pid, mid, category="ABANDONMENT", requested_outcome="HANDOVER",
                     respondent_id=str(gone.user_id), milestone_id=None)  # fmt: skip
    early = api.post(f"{BASE}/disputes", json=form)
    assert (early.status_code, _code(early)) == (409, "NOT_INACTIVE"), early.text
    _sql(migration_url, "UPDATE team_members SET joined_at = joined_at - interval '8 days' "
                        "WHERE developer_id = :u", u=gone.user_id)  # fmt: skip
    did = opened(api, form)
    assert view(api, did)["status"] == "EVIDENCE"  # nobody negotiates with someone absent
    assert said(api, did).status_code == 201
    # The absent person says nothing: the stage ends on its date and the case goes on.
    past = (
        datetime.fromisoformat(view(api, did)["server_time"]) - timedelta(seconds=1)
    ).isoformat()
    moved = api.post(f"{BASE}/__test__/disputes/{did}/stage-deadline", json={"deadline": past})
    assert moved.status_code == 204, moved.text
    assert api.post(f"{BASE}/__test__/disputes/advance", json={}).status_code == 200
    assert view(api, did)["status"] == "UNDER_REVIEW"
    case = Case(api, api2, api3, did)
    case.investigator = api3.sign_in_as("ADMIN")
    assert api3.post(f"{case.at}/claim", json={"no_conflict": True}).status_code == 200
    side = next(s for s in api3.get(case.at).json()["statements"] if s["side"] != "RESPONDENT")
    case.decide(
        {"kind": "HANDOVER"},
        evidence_considered=[{"kind": "STATEMENT", "ref": side["id"]}],
    )
    left = _sql(migration_url, "SELECT m.status::text FROM team_members m JOIN teams t "
                "ON t.id = m.team_id WHERE t.project_id = :p AND m.developer_id = :u",
                p=pid, u=gone.user_id)  # fmt: skip
    assert left[0][0] == "REMOVED"
    assert paid(migration_url, mid) == 0  # leaving costs nobody else anything


def test_7_a_doubtful_item_gets_its_own_case(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    mid = live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    case = Case(api, api2, api3, opened(api, case_form(live["pid"], mid)))
    case.investigate()
    detail = api3.get(case.at).json()
    item = next(s for s in detail["statements"] if s["side"] == "RESPONDENT")
    lead = next(p["user_id"] for p in detail["process"]["people"] if not p["is_client"])
    r = api3.post(f"{case.at}/escalate-misconduct", json={
        "respondent_id": lead, "item": {"kind": "STATEMENT", "ref": item["id"]},
        "description": "The date in this statement can't be right: the file is a week younger.",
    })  # fmt: skip
    assert r.status_code in (200, 201), r.text
    linked = api3.get(case.at).json()["process"]["linked_cases"]
    assert len(linked) == 1
    theirs = view(api2, linked[0])  # the person reads what is alleged and can answer
    assert (theirs["category"], theirs["status"]) == ("MISCONDUCT", "EVIDENCE")
    assert theirs["process"]["decisions"] == []  # an allegation is not a finding
    own = api3.post(f"{BASE}/admin/disputes/{linked[0]}/claim", json={"no_conflict": True})
    assert (own.status_code, _code(own)) == (403, "CONFLICT_OF_INTEREST")
    assert view(api, case.did)["status"] == "UNDER_REVIEW"  # the first case isn't held up


def test_8_an_appeal_can_change_the_decision_before_money_moves(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    mid = live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    case = Case(api, api2, api3, opened(api, case_form(live["pid"], mid)))
    case.decide({"kind": "REFUND"})
    why = "Three of the five screens were delivered and nobody disputes them."
    grounds = {"parts": ["FINDINGS", "OUTCOME"], "grounds": why}
    r = api2.post(f"{BASE}/disputes/{case.did}/appeals", json=grounds)
    assert r.status_code == 201, r.text
    assert state(migration_url, mid)[1] == "FROZEN"
    aid = api2.get(f"{BASE}/disputes/{case.did}/appeals").json()["items"][0]["id"]
    api3.client.cookies.clear()
    senior = api3.sign_in_as("ADMIN")
    _sql(migration_url, "UPDATE users SET admin_senior = true WHERE id = :u RETURNING id",
         u=senior.user_id)  # fmt: skip
    at = f"{BASE}/admin/appeals/{aid}"
    assert api3.post(f"{at}/claim", json={"no_conflict": True}).status_code == 200
    outcome = {"kind": "PARTIAL", "release_bp": 6000}
    shown = api3.post(f"{at}/decision/preview", json={"outcome": outcome}).json()
    _step_up(api3, senior)
    form = record(str(live["lead"].user_id), result="MODIFIED", outcome=outcome,
                  preview_hash=shown["preview_hash"])  # fmt: skip
    ended = api3.post(f"{at}/decision", json=form, headers=key())
    assert (ended.status_code, ended.json()["status"]) == (200, "RESOLVED"), ended.text
    assert paid(migration_url, mid) == sum(
        p["amount_paisa"] for p in shown["postings"] if p["account"] == "MEMBER"
    )
    assert len(view(api2, case.did)["process"]["decisions"]) == 2  # the first one stays readable


def test_9_an_admin_with_a_conflict_cannot_judge(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    mid = live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    case = Case(api, api2, api3, opened(api, case_form(live["pid"], mid)))
    case.investigate()
    r = api3.post(f"{case.at}/recuse", json={"reason": "I know one of the parties personally."})
    assert r.status_code == 200, r.text
    again = api3.post(f"{case.at}/claim", json={"no_conflict": True})
    assert (again.status_code, _code(again)) == (403, "CONFLICT_OF_INTEREST")
    # Another admin takes it over and decides; then can't sit on the appeal against it.
    case.admin.client.cookies.clear()
    case.investigator = api3.sign_in_as("ADMIN")
    assert api3.post(f"{case.at}/claim", json={}).status_code == 422  # the statement is required
    assert api3.post(f"{case.at}/claim", json={"no_conflict": True}).status_code == 200
    case.decide({"kind": "REFUND"})
    unheard = "Nobody asked us about the two screens before this was decided."
    body = {"parts": ["PROCEDURE"], "grounds": unheard}
    assert api2.post(f"{BASE}/disputes/{case.did}/appeals", json=body).status_code == 201
    aid = api2.get(f"{BASE}/disputes/{case.did}/appeals").json()["items"][0]["id"]
    _sql(migration_url, "UPDATE users SET admin_senior = true WHERE id = :u RETURNING id",
         u=case.investigator.user_id)  # fmt: skip
    own = api3.post(f"{BASE}/admin/appeals/{aid}/claim", json={"no_conflict": True})
    assert (own.status_code, _code(own)) == (403, "CONFLICT_OF_INTEREST")


def test_10_an_old_policy_version_is_not_accepted(
    api: Api, api3: Api, later_versions: str,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The new version takes effect ten years ahead, on a frozen clock (§25.16)."""
    admin = api3.sign_in_as("ADMIN")
    _step_up(api3, admin)
    assert publish(api3, draft(api3)).status_code == 200
    person = api.sign_in_as("DEVELOPER")
    set_time(monkeypatch, FAR)
    assert api.login(person).status_code == 200
    accept = f"{BASE}/me/policy-acceptances"
    old = api.post(accept, json={"versions": versions(), **ACCEPT})
    assert (old.status_code, _code(old)) == (409, "POLICY_VERSION_OUTDATED"), old.text
    status = api.get(f"{BASE}/me/policy-status").json()
    assert status["satisfied"] is False
    assert {a["version"] for a in status["acceptances"]} == {1}  # nothing was recorded
    new = api.post(accept, json={"versions": versions(RIGHTS_POLICY=2), **ACCEPT})
    assert (new.status_code, new.json()["satisfied"]) == (200, True), new.text
