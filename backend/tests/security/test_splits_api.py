"""Contribution splits and the dispute hold over HTTP (spec §9.13, §8, §10.2 Splits and Disputes;
D187, D189, D201, D212; FR-PAY-5, FR-INV-5).

Covered: the split with its suggestion (equal shares without finished tasks) and the caller's
flags; the lead proposes (the lead's proposal is their agreement), a member agrees → AGREED and
the release pays by those shares; invalid shares (sum, members, types) are SPLIT_INVALID or 422;
only the lead proposes; re-proposals need the current If-Match and stop after 5; silence at the
deadline is agreement (±1 minute); a team change withdraws a proposed split; a member's
objection disputes the split and freezes the escrow, after which an approval releases nothing;
the client's quality dispute freezes the escrow and stops the review; other categories arrive in
Phase 12; disputes are seen by their parties and admins only; 5 a day.

Modules driven: `app/services/splits.py`, `app/services/disputes.py`, `app/api/v1/splits.py`,
`app/api/v1/disputes.py`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.services import splits as splits_svc
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import approve, live, other_member, submit  # noqa: F401
from tests.security.test_team_api import as_dev

pytestmark = [pytest.mark.security, pytest.mark.api]


def split(api: Api, milestone_id: str) -> dict[str, Any]:
    r = api.get(f"{BASE}/milestones/{milestone_id}/split")
    assert r.status_code == 200, r.text
    return dict(r.json())


def propose(api: Api, milestone_id: str, shares: dict[str, int], version: int | None = None) -> Any:
    headers = {"If-Match": str(version)} if version is not None else {}
    return api.post(
        f"{BASE}/milestones/{milestone_id}/split",
        json={"shares": [{"member_id": k, "share_bp": v} for k, v in shares.items()]},
        headers=headers,
    )


def ids(view: dict[str, Any]) -> tuple[str, str]:
    lead = next(m["member_id"] for m in view["members"] if m["is_lead"])
    other = next(m["member_id"] for m in view["members"] if not m["is_lead"])
    return lead, other


def test_FR_PAY_5_propose_agree_and_release_by_the_agreed_shares(  # noqa: N802
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    view = split(api2, mid)
    assert view["status"] is None
    assert {m["suggested_bp"] for m in view["members"]} == {5000}
    assert (view["can_propose"], view["can_agree"], view["can_object"]) == (True, False, False)
    lead, other = ids(view)
    r = propose(api2, mid, {lead: 7000, other: 3000})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["version"], body["proposals"]) == ("PROPOSED", 1, 1)
    assert {m["member_id"]: m["agreed"] for m in body["members"]} == {lead: True, other: False}
    deadline = datetime.fromisoformat(body["deadline_at"].replace("Z", "+00:00"))
    now = datetime.fromisoformat(body["server_time"].replace("Z", "+00:00"))
    assert deadline - now == timedelta(hours=72)
    as_dev(api2, other_member(live, migration_url))
    member_view = split(api2, mid)
    assert (member_view["can_agree"], member_view["can_object"]) == (True, True)
    stale = api2.post(f"{BASE}/splits/{body['split_id']}/agree", headers={"If-Match": "0"})
    assert (stale.status_code, _code(stale)) == (409, "VERSION_CONFLICT")
    assert api2.post(f"{BASE}/splits/{body['split_id']}/agree").status_code == 422  # no If-Match
    ok = api2.post(f"{BASE}/splits/{body['split_id']}/agree", headers={"If-Match": "1"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "AGREED"
    # The release pays by the agreed shares.
    as_dev(api2, live["lead"])
    sub = submit(api2, mid).json()
    paid = approve(api, sub["id"], 4).json()["payouts"]
    amount = live["design"]["amount_paisa"]
    base = {p["member_id"]: p["base_paisa"] for p in paid}
    assert base[other] == amount * 3000 // 10_000
    assert base[lead] == amount - base[other]  # the remainder goes to the lead
    used = _sql(
        migration_url,
        "SELECT status::text, used FROM contribution_splits WHERE id = :s",
        s=body["split_id"],
    )[0]
    assert tuple(used) == ("AGREED", True)


def test_split_members_are_listed_by_name(api2: Api, live: dict[str, Any]) -> None:  # noqa: F811
    """D222: people appear in a human order (name, then id), the same on every read, whatever
    their random ids; screens and screenshots depend on it."""
    view = split(api2, live["design"]["milestone_id"])
    keys = [(m["name"].casefold(), m["member_id"]) for m in view["members"]]
    assert len(keys) >= 2
    assert keys == sorted(keys)
    assert split(api2, live["design"]["milestone_id"])["members"] == view["members"]


def test_invalid_proposals(api: Api, api2: Api, live: dict[str, Any]) -> None:  # noqa: F811
    mid = live["design"]["milestone_id"]
    lead, other = ids(split(api2, mid))
    for shares in (
        {lead: 5000, other: 4999},
        {lead: 10_000},
        {lead: 5000, str(uuid.uuid4()): 5000},
    ):
        r = propose(api2, mid, shares)
        assert (r.status_code, _code(r)) == (422, "SPLIT_INVALID"), shares
    for bad in (
        {"member_id": lead, "share_bp": 50.5},
        {"member_id": lead, "share_bp": "5000"},
        {"member_id": lead, "share_bp": 5000, "status": "AGREED"},
    ):
        r = api2.post(f"{BASE}/milestones/{mid}/split", json={"shares": [bad]})
        assert r.status_code == 422, bad
    assert propose(api, mid, {lead: 5000, other: 5000}).status_code == 403  # the client
    first = propose(api2, mid, {lead: 5000, other: 5000})
    assert first.status_code == 200
    assert propose(api2, mid, {lead: 6000, other: 4000}).status_code == 422  # If-Match required
    stale = propose(api2, mid, {lead: 6000, other: 4000}, version=0)
    assert (stale.status_code, _code(stale)) == (409, "VERSION_CONFLICT")
    version = first.json()["version"]
    for i in range(4):  # proposals 2 to 5
        r = propose(api2, mid, {lead: 6000 + i, other: 4000 - i}, version=version)
        assert r.status_code == 200, r.text
        assert r.json()["members"][0]["agreed"] or r.json()["members"][1]["agreed"]
        version = r.json()["version"]
    sixth = propose(api2, mid, {lead: 5000, other: 5000}, version=version)
    assert (sixth.status_code, _code(sixth)) == (409, "LIMIT_REACHED")


async def _silence(at: datetime) -> int:
    return await splits_svc.agree_by_silence(at)


def test_silence_is_agreement_at_the_deadline(api2: Api, live: dict[str, Any]) -> None:  # noqa: F811
    mid = live["design"]["milestone_id"]
    lead, other = ids(split(api2, mid))
    body = propose(api2, mid, {lead: 6000, other: 4000}).json()
    deadline = datetime.fromisoformat(body["deadline_at"].replace("Z", "+00:00"))
    # The job is global (other tests' splits share the database): check this split only.
    _job(_silence(deadline - timedelta(minutes=1)))
    assert split(api2, mid)["status"] == "PROPOSED"
    assert _job(_silence(deadline + timedelta(minutes=1))) >= 1
    agreed = split(api2, mid)
    assert agreed["status"] == "AGREED"
    _job(_silence(deadline + timedelta(hours=1)))  # idempotent: nothing changes again
    assert split(api2, mid)["version"] == agreed["version"]


def test_FR_INV_5_a_team_change_withdraws_a_proposed_split(  # noqa: N802
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    lead, other = ids(split(api2, mid))
    body = propose(api2, mid, {lead: 6000, other: 4000}).json()
    as_dev(api2, other_member(live, migration_url))
    r = api2.post(f"{BASE}/team-members/{other}/leave", json={"reason": "Moving to another city."})
    assert r.status_code == 200, r.text
    status = _sql(
        migration_url,
        "SELECT status::text FROM contribution_splits WHERE id = :s",
        s=body["split_id"],
    )[0][0]
    assert status == "WITHDRAWN"
    as_dev(api2, live["lead"])
    view = split(api2, mid)
    assert view["status"] == "WITHDRAWN"
    assert view["can_propose"] is True
    assert [m["member_id"] for m in view["members"]] == [lead]  # only the lead is left
    again = propose(api2, mid, {lead: 10_000})
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "AGREED"  # a one-person split agrees at once


def test_an_objection_holds_the_payment(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    lead, other = ids(split(api2, mid))
    body = propose(api2, mid, {lead: 9000, other: 1000}).json()
    lead_obj = api2.post(
        f"{BASE}/splits/{body['split_id']}/object",
        json={"reason": "I disagree with my own proposal."},
        headers={"If-Match": "1"},
    )
    assert lead_obj.status_code == 403  # the lead proposes again instead
    as_dev(api2, other_member(live, migration_url))
    short = api2.post(
        f"{BASE}/splits/{body['split_id']}/object",
        json={"reason": "Unfair."},
        headers={"If-Match": "1"},
    )
    assert short.status_code == 422
    r = api2.post(
        f"{BASE}/splits/{body['split_id']}/object",
        json={"reason": "I built most of the screens; 10 % is far too little."},
        headers={"If-Match": "1"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "DISPUTED"
    escrow = _sql(
        migration_url,
        "SELECT status::text, frozen_reason FROM escrows WHERE milestone_id = :m",
        m=mid,
    )[0]
    assert escrow[0] == "FROZEN"
    dispute = _sql(
        migration_url,
        "SELECT category::text, status::text FROM disputes WHERE milestone_id = :m",
        m=mid,
    )
    # Opening takes the snapshot; the member and the lead first try to settle it (§25.6.3).
    assert [tuple(d) for d in dispute] == [("PAYMENT_SPLIT", "NEGOTIATION")]
    # The work and the review go on; the approval releases nothing.
    as_dev(api2, live["lead"])
    sub = submit(api2, mid)
    assert sub.status_code == 201, sub.text
    held = approve(api, sub.json()["id"], 5)
    assert held.status_code == 200, held.text
    assert (held.json()["held"], held.json()["milestone_status"]) == (True, "APPROVED")
    assert held.json()["payment_stage"] == "FROZEN"
    releases = _sql(
        migration_url,
        "SELECT count(*) FROM ledger_transactions WHERE kind = 'RELEASE' AND reference_id = :m",
        m=mid,
    )
    assert releases[0][0] == 0


def test_the_clients_dispute_freezes_the_milestone(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    body = {
        "category": "MILESTONE_QUALITY",
        "milestone_id": mid,
        "claim": "The screens don't match the agreed designs.",
        "requested_outcome": "Rework",
    }
    early = api.post(f"{BASE}/__test__/disputes/old", json=body)
    assert (early.status_code, _code(early)) == (409, "INVALID_STATE")  # not in review yet
    sub = submit(api2, mid).json()
    assert api2.post(f"{BASE}/__test__/disputes/old", json=body).status_code == 403  # a member
    # Phase 12 (D266): every category opens. A review dispute names a review and a "member left"
    # dispute names the member, so the client's milestone body is refused for those two.
    for category in ("UNFAIR_REVIEW", "MEMBER_LEFT"):
        r = api.post(f"{BASE}/__test__/disputes/old", json={**body, "category": category})
        assert r.status_code == 422, category
    r = api.post(f"{BASE}/__test__/disputes/old", json=body)
    assert r.status_code == 201, r.text
    dispute = r.json()
    assert (dispute["category"], dispute["status"], dispute["opened_by_you"]) == (
        "MILESTONE_QUALITY",
        "EVIDENCE",
        True,
    )
    # OTHER on the same milestone is a valid category now, but one case per milestone (D266).
    other = api.post(f"{BASE}/__test__/disputes/old", json={**body, "category": "OTHER"})
    assert (other.status_code, _code(other)) == (409, "INVALID_STATE")
    rows = _sql(
        migration_url,
        "SELECT m.status::text, s.decision::text, e.status::text, "
        "m.auto_approve_at FROM milestones m JOIN milestone_submissions s "
        "ON s.milestone_id = m.id JOIN escrows e ON e.milestone_id = m.id "
        "WHERE m.id = :m",
        m=mid,
    )[0]
    assert tuple(rows) == ("DISPUTED", "DISPUTED", "FROZEN", None)
    assert approve(api, sub["id"], 5).status_code == 409
    assert api.get(f"{BASE}/disputes/{dispute['id']}").status_code == 200
    assert api2.get(f"{BASE}/disputes/{dispute['id']}").status_code == 200  # a party
    api2.client.cookies.clear()
    api2.sign_in_as("DEVELOPER")
    assert api2.get(f"{BASE}/disputes/{dispute['id']}").status_code == 404
    api2.client.cookies.clear()
    api2.sign_in_as("ADMIN")
    assert api2.get(f"{BASE}/disputes/{dispute['id']}").status_code == 404  # admins use /admin
    assert api2.get(f"{BASE}/admin/disputes/{dispute['id']}").status_code == 200
    assert (
        api2.post(f"{BASE}/__test__/disputes/old", json=body).status_code == 403
    )  # admins never write


def test_five_disputes_a_day(api: Api) -> None:
    api.sign_in_as("CLIENT")
    body = {
        "category": "MILESTONE_QUALITY",
        "project_id": str(uuid.uuid4()),
        "milestone_id": str(uuid.uuid4()),
        "description": "The screens we agreed on are missing from what was handed in.",
        "events": [{"date": "2026-01-05", "text": "The work was handed in"}],
        "requested_outcome": "REQUEST_REVISION",
    }
    for _ in range(5):
        assert api.post(f"{BASE}/disputes", json=body).status_code == 404
    r = api.post(f"{BASE}/disputes", json=body)
    assert r.status_code == 429
