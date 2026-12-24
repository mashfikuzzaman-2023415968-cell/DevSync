"""Revisions, plan changes and the payment timeline over HTTP (§25.5.3, §25.5.4, §25.5.6; D371,
D372, D390, D396, D397, D423).

Covered: a change request names this milestone's criteria; after the included revisions the next
one is refused and both sides were told; the last milestone needs its components; a plan change
goes from either side to the other, one at a time, five a day, and never by a third member or
outsider; an extension adds days and items with new ids and version 2, accepted by both; a
withdrawn, rejected or expired request changes nothing and expires once; a change order adds a
milestone with its own price, leaves the other amounts alone, is funded, paid in full whatever the
rating, and the ledger still balances; the timeline shows the client everything, the lead the
milestones without what a policy took back, and a member only their own money.

Modules driven: `app/services/plan_changes.py`, `app/services/payment_timeline.py`,
`app/services/submissions.py`, `app/services/escrow.py`, `app/services/payouts.py`,
`app/jobs/dispute_jobs.py`, `app/api/v1/agreements.py`.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest

from app.core.clock import get_clock
from app.schemas.payment_timeline import PaymentTimeline
from app.services import ledger_verify, plan_changes
from tests.agreements import UNMET
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.money_world import deposit, key
from tests.security.test_agreements_api import agreement, notes
from tests.security.test_funding_api import by_name, fund, payments, ready  # noqa: F401
from tests.security.test_submissions_api import (
    approve,
    assert_reconciles,
    live,  # noqa: F401 - fixture
    other_member,
    submit,
)
from tests.security.workspace_world import act_as

pytestmark = [pytest.mark.security, pytest.mark.api]


def _changes(api: Api, sub_id: str, **extra: Any) -> Any:
    body = {"reason": "BUGS", "comment": "The totals are wrong.", "unmet_criteria": UNMET, **extra}
    return api.post(f"{BASE}/submissions/{sub_id}/request-changes", json=body)


def _propose(api: Api, pid: str, **body: Any) -> Any:
    return api.post(
        f"{BASE}/projects/{pid}/plan-changes",
        json={"description": "The payment provider needs an extra review.", **body},
    )


def _answer(api: Api, change_id: str, verb: str, **headers: str) -> Any:
    body = None if verb == "withdraw" else {}
    return api.post(
        f"{BASE}/plan-changes/{change_id}/{verb}",
        json=body,
        headers={"Idempotency-Key": str(uuid.uuid4()), **headers},
    )


def _timeline(api: Api, pid: str) -> list[dict[str, Any]]:
    r = api.get(f"{BASE}/projects/{pid}/payments/timeline")
    assert r.status_code == 200, r.text
    PaymentTimeline.model_validate(r.json())  # every kind is one the interface knows
    return list(r.json()["items"])


def test_revisions_name_criteria_and_end_at_the_limit(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - fixture
    migration_url: str,
) -> None:
    mid, pid = live["design"]["milestone_id"], live["pid"]
    sub = submit(api2, mid).json()
    for wrong in ([], [{**UNMET[0], "criterion_id": "c7"}], [*UNMET, *UNMET],
                  [{**UNMET[0], "explanation": "Too short"}]):  # fmt: skip
        assert _changes(api, sub["id"], unmet_criteria=wrong).status_code == 422, wrong
    view = by_name(payments(api, pid))["Design"]
    assert view["can_request_changes"]
    assert view["revisions_included"] == 2
    for _round in range(2):
        r = _changes(api, sub["id"])
        assert r.status_code == 200, r.text
        assert r.json()["unmet_criteria"] == UNMET
        sub = submit(api2, mid).json()
    assert notes(migration_url, live["lead"].user_id, "REVISION_LIMIT_REACHED", pid) == 1
    refused = _changes(api, sub["id"])
    assert (refused.status_code, _code(refused)) == (409, "REVISION_LIMIT_REACHED")
    assert not by_name(payments(api, pid))["Design"]["can_request_changes"]
    # Approving stays possible, and the last milestone needs its components.
    assert fund(api, live["build"]["milestone_id"], 4_800_000).status_code in (200, 402, 409)
    assert approve(api, sub["id"], 5).status_code == 200
    if by_name(payments(api, pid))["Build"]["escrow_status"] != "FUNDED":
        deposit(api, 5_000_000)
        assert fund(api, live["build"]["milestone_id"], 4_800_000).status_code == 200
    last = submit(api2, live["build"]["milestone_id"], third_party_components=None)
    assert last.status_code == 422
    assert "third_party_components" in last.json()["error"]["fields"]
    assert submit(api2, live["build"]["milestone_id"]).status_code == 201


def _others_only_read(
    api2: Api,
    world: dict[str, Any],
    url: str,
    extend: dict[str, Any],
    change_id: str,
) -> None:
    pid = world["pid"]
    listing = f"{BASE}/projects/{pid}/plan-changes"
    # Another member reads but doesn't decide; an outsider sees nothing.
    act_as(api2, other_member(world, url))
    assert api2.get(listing).json()["can_propose"] is False
    assert _propose(api2, pid, **extend).status_code == 403
    outsider = next(u for u, b in world["bidders"] if b not in world["run"]["team_bids"])
    act_as(api2, outsider)
    assert api2.get(listing).status_code == 404
    assert _propose(api2, pid, **extend).status_code == 404
    assert _answer(api2, change_id, "approve").status_code == 404
    assert api2.get(f"{BASE}/projects/{pid}/payments/timeline").status_code == 404


def test_an_extension_needs_the_other_side(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - fixture
    migration_url: str,
) -> None:
    pid, build = live["pid"], live["build"]["milestone_id"]
    extend = {"kind": "EXTEND_MILESTONE", "milestone_id": build, "extra_days": 4,
              "added_criteria": ["The provider's review is passed."]}  # fmt: skip
    for wrong in (
        {**extend, "extra_paisa": 100}, {**extend, "extra_days": 61}, {**extend, "status": "X"},
        {**extend, "milestone_id": str(uuid.uuid4())},
        {"kind": "EXTEND_MILESTONE", "milestone_id": build},
        {"kind": "CHANGE_ORDER", "milestone_id": build, "extra_paisa": 100},
    ):  # fmt: skip
        assert _propose(api2, pid, **wrong).status_code == 422, wrong
    before = agreement(api, pid)["terms"]
    first = _propose(api2, pid, **extend)
    assert first.status_code == 201, first.text
    change = first.json()
    assert change["added_criteria"][0]["id"] == "c2"
    assert change["can_withdraw"]
    assert not change["can_answer"]
    assert _propose(api, pid, **extend).status_code == 409  # one waits at a time
    assert _answer(api2, change["id"], "approve").status_code == 403  # not your own
    assert _answer(api, change["id"], "withdraw").status_code == 403
    assert _answer(api2, change["id"], "withdraw").status_code == 200
    assert agreement(api, pid)["version"] == 1

    change = _propose(api2, pid, **extend).json()
    assert _answer(api, change["id"], "reject").json()["status"] == "REJECTED"
    assert agreement(api, pid)["terms"] == before

    # Nobody answers: it expires once, on time and not before.
    change = _propose(api2, pid, **extend).json()
    now = get_clock().now()
    assert _job(plan_changes.expire_due(now + timedelta(days=2))) == 0
    assert _job(plan_changes.expire_due(now + timedelta(days=8))) == 1
    assert _job(plan_changes.expire_due(now + timedelta(days=8))) == 0
    assert notes(migration_url, live["lead"].user_id, "PLAN_CHANGE_EXPIRED", pid) == 1
    assert _answer(api, change["id"], "approve").status_code == 409

    change = _propose(api2, pid, **extend).json()
    headers = key()
    done = _answer(api, change["id"], "approve", **headers)
    assert done.status_code == 200, done.text
    assert _answer(api, change["id"], "approve", **headers).json() == done.json()  # a retry
    assert _answer(api, change["id"], "approve").status_code == 409
    after = agreement(api, pid)
    assert (after["version"], after["status"]) == (2, "ACCEPTED")
    assert len(after["accepted_by"]) == 2
    assert after["terms"]["deadline_days"] == before["deadline_days"] + 4
    milestone = next(m for m in after["terms"]["milestones"] if m["id"] == build)
    assert milestone["duration_days"] == 14
    assert [c["id"] for c in milestone["acceptance_criteria"]] == ["c1", "c2"]
    assert milestone["gross_paisa"] == 4_800_000  # time and scope only

    # A criterion the milestone already has can't be added again.
    again = _propose(api, pid, **extend)
    assert (again.status_code, "added_criteria" in again.json()["error"]["fields"]) == (422, True)
    extend["added_criteria"] = ["A refund reaches the customer."]

    # The fifth of the day still goes; the sixth doesn't.
    fifth = _propose(api, pid, **extend).json()
    assert _answer(api, fifth["id"], "withdraw").status_code == 200
    sixth = _propose(api, pid, **extend)
    assert (sixth.status_code, _code(sixth)) == (409, "LIMIT_REACHED")

    _others_only_read(api2, live, migration_url, extend, fifth["id"])


def test_a_change_order_is_its_own_price(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - fixture
    migration_url: str,
) -> None:
    pid, design = live["pid"], live["design"]["milestone_id"]
    order = {
        "kind": "CHANGE_ORDER", "milestone_id": design, "name": "Loyalty points",
        "duration_days": 3, "extra_paisa": 1_500_000,
        "added_deliverables": ["A loyalty page"], "added_criteria": ["Points add up per order."],
    }  # fmt: skip
    change = _propose(api, pid, **order).json()
    assert _answer(api2, change["id"], "approve").status_code == 200
    view = by_name(payments(api, pid))
    assert {n: view[n]["gross_paisa"] for n in ("Design", "Build", "Loyalty points")} == {
        "Design": 7_200_000, "Build": 4_800_000, "Loyalty points": 1_500_000,
    }  # fmt: skip
    assert view["Loyalty points"]["change_order"]
    assert api.get(f"{BASE}/projects/{pid}").json()["budget_paisa"] == 13_500_000

    # Design first: low rated, so a policy gives money back; then the order, also low rated.
    sub = submit(api2, design).json()
    assert approve(api, sub["id"], 2).status_code == 200
    deposit(api, 6_300_000)
    extra = view["Loyalty points"]["milestone_id"]
    funded = fund(api, extra, 1_500_000)
    assert funded.status_code == 200, funded.text
    sub = submit(api2, extra).json()
    paid = approve(api, sub["id"], 1)
    assert paid.status_code == 200, paid.text
    assert paid.json()["refund_paisa"] == 0
    assert {p["case"] for p in paid.json()["payouts"]} == {"BASE"}
    assert sum(p["paid_paisa"] for p in paid.json()["payouts"]) == 1_425_000  # less the 5 % fee
    assert_reconciles(migration_url, extra)
    checked = _job(ledger_verify.verify(get_clock().now()))
    assert checked.ok, checked.mismatches

    # The timeline: everything for the client, with the transaction of every movement.
    client = _timeline(api, pid)
    assert [e["at"] for e in client] == sorted(e["at"] for e in client)
    terms = api.get(f"{BASE}/projects/{pid}/agreement/versions/1").json()["terms"]
    agreed = [e["milestone_name"] for e in client if e.get("agreement_version") == 1]
    assert agreed == [m["name"] for m in terms["milestones"]]  # in the plan's order
    kinds = [e["kind"] for e in client if e["milestone_name"] == "Loyalty points"]
    assert kinds == ["AGREED", "FUNDED", "SUBMITTED", "APPROVED", "RELEASED"]
    refunds = [e for e in client if e["kind"] == "REFUNDED"]
    assert [e["milestone_name"] for e in refunds] == ["Design"]
    moved = [e for e in client if e["kind"] in ("FUNDED", "RELEASED", "REFUNDED", "BONUS_FUNDED")]
    assert all(e["transaction_ref"] and e["amount_paisa"] > 0 for e in moved)
    ids = {str(r[0]) for r in _sql(migration_url, "SELECT id FROM ledger_transactions")}
    assert {e["transaction_ref"] for e in moved} <= ids

    lead = _timeline(api2, pid)
    assert "REFUNDED" not in {e["kind"] for e in lead}  # a policy's effect stays private (D220)
    assert "PAID_TO_YOU" in {e["kind"] for e in lead}
    act_as(api2, other_member(live, migration_url))
    assert {e["kind"] for e in _timeline(api2, pid)} == {"PAID_TO_YOU"}
