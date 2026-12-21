"""Submission, review and the release over HTTP (spec §8 Milestone, §9.12, §10.2 Milestones;
D185, D187, D188; FR-DEL-2, FR-DEL-3, FR-PAY-3, FR-PAY-4).

Covered: the lead submits a funded milestone (round, 7-day countdown, unfinished tasks counted,
evidence from this project only); members, clients and outsiders can't; an unfunded milestone
can't be submitted (ESCROW_NOT_FUNDED) and a second pending round can't exist; the client
requests changes (one more revision, the countdown stops) and the lead resubmits; the client
approves with a rating: the release pays every member by the policy, the escrow empties, the
milestone is PAID with `actual_finish` = the submission's date, a funded successor activates
(approval came last); the Idempotency-Key replays and a fresh key is INVALID_STATE; a low
rating pays less and refunds the rest to the client (the fee stays); rewards come out of the
bonus pool; the last paid milestone moves the project to REVIEW_WINDOW and returns the pool;
ratings are strict; the history is for participants only. Every paisa reconciles.

Modules driven: `app/services/submissions.py`, `app/services/payouts.py`,
`app/services/splits.py`, `app/api/v1/submissions.py`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from tests.agreements import NO_COMPONENTS, UNMET
from tests.helpers import Api, SeededUser
from tests.security.formation_world import BASE, _code, _sql
from tests.security.money_world import deposit, key, start
from tests.security.test_funding_api import fund, payments, ready  # noqa: F401 - fixtures
from tests.security.test_team_api import as_dev, bidder_of, confirmed  # noqa: F401
from tests.security.workspace_world import audits

pytestmark = [pytest.mark.security, pytest.mark.api]


def lead_user(world: dict[str, Any], url: str) -> SeededUser:
    dev = str(
        _sql(url, "SELECT developer_id FROM team_members WHERE id = :m", m=world["lead_member"])[0][
            0
        ]
    )
    return next(u for u, _bid in world["bidders"] if u.user_id == dev)


def other_member(world: dict[str, Any], url: str) -> SeededUser:
    lead = lead_user(world, url)
    devs = [
        str(r[0])
        for r in _sql(
            url,
            "SELECT m.developer_id FROM team_members m JOIN teams t ON t.id = m.team_id "
            "WHERE t.project_id = :p AND m.status = 'ACTIVE'",
            p=world["pid"],
        )
    ]
    return next(u for u, _b in world["bidders"] if u.user_id in devs and u.user_id != lead.user_id)


@pytest.fixture
def live(api: Api, api2: Api, ready: dict[str, Any], migration_url: str) -> dict[str, Any]:  # noqa: F811
    """Started with the bonus pool; api is the client, api2 the lead."""
    r = start(api, ready["pid"], bonus_pool=True)
    assert r.status_code == 200, r.text
    view = payments(api, ready["pid"])
    ready["design"], ready["build"] = view["milestones"][0], view["milestones"][1]
    ready["lead"] = lead_user(ready, migration_url)
    as_dev(api2, ready["lead"])
    return ready


def submit(api: Api, milestone_id: str, **body: Any) -> Any:
    return api.post(
        f"{BASE}/milestones/{milestone_id}/submissions",
        json={
            "description": "Delivered as agreed.",
            "third_party_components": NO_COMPONENTS,
            **body,
        },
    )


def approve(
    api: Api, submission_id: str, rating: int, *, headers: dict[str, str] | None = None
) -> Any:
    return api.post(
        f"{BASE}/submissions/{submission_id}/approve",
        json={"rating": rating},
        headers=headers or key(),
    )


def assert_reconciles(url: str, milestone_id: str) -> None:
    """§9.12.1 invariant 3 for one milestone: G = fee + payouts + refunds + escrow remaining."""
    g, fee, a = _sql(url, "SELECT gross_paisa, fee_paisa, amount_paisa FROM escrows "
                          "WHERE milestone_id = :m", m=milestone_id)[0]  # fmt: skip
    paid = _sql(url, "SELECT coalesce(sum(paid_paisa), 0) FROM payouts WHERE milestone_id = :m",
                m=milestone_id)[0][0]  # fmt: skip
    refund = _sql(  # the client's entry in this milestone's RELEASE (penalty refund)
        url,
        "SELECT coalesce(sum(e.amount_paisa), 0) FROM ledger_entries e "
        "JOIN ledger_transactions t ON t.id = e.transaction_id "
        "JOIN accounts a ON a.id = e.account_id "
        "JOIN milestones m ON m.id = t.reference_id JOIN projects p ON p.id = m.project_id "
        "WHERE t.kind = 'RELEASE' AND t.reference_id = :m AND a.owner_id = p.client_id",
        m=milestone_id,
    )[0][0]
    left = _sql(
        url,
        "SELECT coalesce(b.balance_paisa, 0) FROM accounts a JOIN account_balances b "
        "ON b.account_id = a.id WHERE a.milestone_id = :m",
        m=milestone_id,
    )
    remaining = left[0][0] if left else 0
    assert g == fee + a
    assert g == fee + paid + refund + remaining


# --------------------------------------------------------------------------- submit


def test_FR_DEL_2_the_lead_submits_a_funded_milestone(  # noqa: N802
    api2: Api, live: dict[str, Any], migration_url: str
) -> None:
    design = live["design"]
    r = submit(api2, design["milestone_id"])
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["round"], body["decision"], body["auto"]) == (1, "PENDING", False)
    sent = datetime.fromisoformat(body["submitted_at"])
    assert datetime.fromisoformat(body["auto_approve_at"]) - sent == timedelta(days=7)
    assert body["unfinished_tasks"] == 0
    status = _sql(migration_url, "SELECT status::text FROM milestones WHERE id = :m",
                  m=design["milestone_id"])[0][0]  # fmt: skip
    assert status == "SUBMITTED"
    assert audits(migration_url, design["milestone_id"], "milestone.submit") == 1
    events = _sql(
        migration_url,
        "SELECT count(*) FROM activity_events WHERE entity_id = :m "
        "AND type = 'milestone.submitted'",
        m=design["milestone_id"],
    )
    assert events[0][0] == 1
    again = submit(api2, design["milestone_id"])
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")


def test_who_may_submit_and_what(
    api: Api, api2: Api, live: dict[str, Any], migration_url: str
) -> None:
    design, build = live["design"], live["build"]
    assert submit(api, design["milestone_id"]).status_code == 403  # the client
    no = submit(api2, build["milestone_id"])  # PLANNED
    assert (no.status_code, _code(no)) == (409, "INVALID_STATE")
    _sql(migration_url, "UPDATE milestones SET status = 'ACTIVE' WHERE id = :m",
         m=build["milestone_id"])  # fmt: skip
    unfunded = submit(api2, build["milestone_id"])
    assert (unfunded.status_code, _code(unfunded)) == (409, "ESCROW_NOT_FUNDED")
    assert submit(api2, design["milestone_id"], evidence_ids=[str(uuid.uuid4())]).status_code == 422
    same = str(uuid.uuid4())
    assert submit(api2, design["milestone_id"], evidence_ids=[same, same]).status_code == 422
    assert submit(api2, design["milestone_id"], description="").status_code == 422
    assert submit(api2, design["milestone_id"], round=2).status_code == 422  # mass assignment
    as_dev(api2, other_member(live, migration_url))
    assert submit(api2, design["milestone_id"]).status_code == 403  # a member, not the lead
    api2.client.cookies.clear()
    api2.sign_in_as("DEVELOPER")
    assert submit(api2, design["milestone_id"]).status_code == 404  # an outsider


# --------------------------------------------------------------------------- review


def test_FR_DEL_3_changes_requested_then_resubmitted_and_approved(  # noqa: N802
    api: Api, api2: Api, live: dict[str, Any], migration_url: str
) -> None:
    design = live["design"]
    first = submit(api2, design["milestone_id"]).json()
    r = api.post(
        f"{BASE}/submissions/{first['id']}/request-changes",
        json={"reason": "BUGS", "comment": "The totals don't add up.", "unmet_criteria": UNMET},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["decision"], r.json()["reason"]) == ("CHANGES", "BUGS")
    row = _sql(
        migration_url,
        "SELECT status::text, revision_count, auto_approve_at FROM milestones WHERE id = :m",
        m=design["milestone_id"],
    )[0]
    assert tuple(row) == ("CHANGES_REQUESTED", 1, None)
    assert approve(api, first["id"], 5).status_code == 409  # already decided
    second = submit(api2, design["milestone_id"]).json()
    assert second["round"] == 2
    ok = approve(api, second["id"], 5)
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert (body["milestone_status"], body["payment_stage"], body["held"]) == (
        "PAID",
        "PAID",
        False,
    )
    paid = sum(p["paid_paisa"] for p in body["payouts"])
    assert paid + body["refund_paisa"] == design["amount_paisa"]
    finish = _sql(migration_url, "SELECT actual_finish FROM milestones WHERE id = :m",
                  m=design["milestone_id"])[0][0]  # fmt: skip
    # D185: the date the round was submitted (Asia/Dhaka), not the approval's.
    submitted = datetime.fromisoformat(second["submitted_at"].replace("Z", "+00:00"))
    assert finish == submitted.astimezone(ZoneInfo("Asia/Dhaka")).date()
    escrow = _sql(migration_url, "SELECT status::text FROM escrows WHERE milestone_id = :m",
                  m=design["milestone_id"])[0][0]  # fmt: skip
    assert escrow in ("RELEASED", "PARTIALLY_RELEASED")
    assert_reconciles(migration_url, design["milestone_id"])
    assert audits(migration_url, design["milestone_id"], "payout.release") == 1


def test_approval_replays_and_a_fresh_key_is_refused(
    api: Api, api2: Api, live: dict[str, Any], migration_url: str
) -> None:
    sub = submit(api2, live["design"]["milestone_id"]).json()
    headers = key()
    first = approve(api, sub["id"], 4, headers=headers)
    again = approve(api, sub["id"], 4, headers=headers)
    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json() == first.json()
    other = api.post(f"{BASE}/submissions/{sub['id']}/approve", json={"rating": 3}, headers=headers)
    assert (other.status_code, _code(other)) == (409, "IDEMPOTENCY_CONFLICT")
    fresh = approve(api, sub["id"], 4)
    assert (fresh.status_code, _code(fresh)) == (409, "INVALID_STATE")
    releases = _sql(
        migration_url,
        "SELECT count(*) FROM ledger_transactions WHERE kind = 'RELEASE' AND reference_id = :m",
        m=live["design"]["milestone_id"],
    )
    assert releases[0][0] == 1


def test_a_low_rating_pays_less_and_refunds_the_client(
    api: Api, api2: Api, live: dict[str, Any], migration_url: str
) -> None:
    design = live["design"]
    first = submit(api2, design["milestone_id"]).json()
    api.post(f"{BASE}/submissions/{first['id']}/request-changes",
             json={"reason": "INCOMPLETE", "comment": "Half the screens are missing.",
                   "unmet_criteria": UNMET})  # fmt: skip
    second = submit(api2, design["milestone_id"]).json()
    wallet_before = api.get(f"{BASE}/wallet").json()["balance_paisa"]
    r = approve(api, second["id"], 2)
    assert r.status_code == 200, r.text
    body = r.json()
    assert {p["case"] for p in body["payouts"]} == {"PENALTY"}
    assert body["refund_paisa"] > 0
    assert all(p["paid_paisa"] < p["base_paisa"] or p["base_paisa"] == 0 for p in body["payouts"])
    assert api.get(f"{BASE}/wallet").json()["balance_paisa"] == wallet_before + body["refund_paisa"]
    status = _sql(migration_url, "SELECT status::text FROM escrows WHERE milestone_id = :m",
                  m=design["milestone_id"])[0][0]  # fmt: skip
    assert status == "PARTIALLY_RELEASED"
    assert_reconciles(migration_url, design["milestone_id"])


def test_FR_PAY_4_the_last_milestone_ends_the_project_and_returns_the_pool(  # noqa: N802
    api: Api, api2: Api, live: dict[str, Any], migration_url: str
) -> None:
    design, build = live["design"], live["build"]
    deposit(api, build["gross_paisa"])
    assert fund(api, build["milestone_id"], build["gross_paisa"]).status_code == 200
    r = approve(api, submit(api2, design["milestone_id"]).json()["id"], 5)
    assert r.status_code == 200, r.text
    # Build was funded first; Design's approval came last: Build activates now (D184).
    assert _sql(migration_url, "SELECT status::text FROM milestones WHERE id = :m",
                m=build["milestone_id"])[0][0] == "ACTIVE"  # fmt: skip
    pool_mid = payments(api, live["pid"])["bonus_pool"]
    rewards = sum(p["reward_paisa"] for p in r.json()["payouts"])
    assert (
        pool_mid["rewards_paisa"]
        == rewards
        == pool_mid["funded_paisa"] - pool_mid["remaining_paisa"]
    )
    before = api.get(f"{BASE}/wallet").json()["balance_paisa"]
    last = approve(api, submit(api2, build["milestone_id"]).json()["id"], 5)
    assert last.status_code == 200, last.text
    assert last.json()["project_status"] == "REVIEW_WINDOW"
    pool = payments(api, live["pid"])["bonus_pool"]
    assert pool["remaining_paisa"] == 0
    assert pool["returned_paisa"] == pool["funded_paisa"] - pool["rewards_paisa"]
    after = api.get(f"{BASE}/wallet").json()["balance_paisa"]
    assert after == before + pool["returned_paisa"] + last.json()["refund_paisa"]
    assert audits(migration_url, live["pid"], "project.review_window") == 1
    for m in (design, build):
        assert_reconciles(migration_url, m["milestone_id"])


def test_ratings_are_strict(api: Api, api2: Api, live: dict[str, Any]) -> None:
    # One submission for every rating: a refused approval leaves it SUBMITTED (checked below).
    sub = submit(api2, live["design"]["milestone_id"]).json()
    wrong = []
    for rating in (0, 6, 4.0, "5", True, None):
        r = api.post(
            f"{BASE}/submissions/{sub['id']}/approve", json={"rating": rating}, headers=key()
        )
        if r.status_code != 422:
            wrong.append((rating, r.status_code, r.text))
    assert not wrong, wrong
    ok = api.post(f"{BASE}/submissions/{sub['id']}/approve", json={"rating": 5}, headers=key())
    assert ok.status_code == 200, ok.text


def test_review_refusals(api: Api, api2: Api, live: dict[str, Any]) -> None:
    sub = submit(api2, live["design"]["milestone_id"]).json()
    assert approve(api2, sub["id"], 5).status_code == 403  # the lead can't approve
    changes = api.post(f"{BASE}/submissions/{sub['id']}/request-changes",
                       json={"reason": "OTHER", "comment": "",
                             "unmet_criteria": UNMET})  # fmt: skip
    assert changes.status_code == 422
    assert approve(api, str(uuid.uuid4()), 5).status_code == 404
    api2.client.cookies.clear()
    api2.sign_in_as("CLIENT")
    assert approve(api2, sub["id"], 5).status_code == 404  # another client
    api2.client.cookies.clear()
    api2.sign_in_as("ADMIN")
    assert approve(api2, sub["id"], 5).status_code == 403  # admins never write money


def test_the_history_is_for_participants(api: Api, api2: Api, live: dict[str, Any]) -> None:
    mid = live["design"]["milestone_id"]
    submit(api2, mid)
    assert len(api.get(f"{BASE}/milestones/{mid}/submissions").json()) == 1
    assert len(api2.get(f"{BASE}/milestones/{mid}/submissions").json()) == 1
    api2.client.cookies.clear()
    api2.sign_in_as("DEVELOPER")
    assert api2.get(f"{BASE}/milestones/{mid}/submissions").status_code == 404
