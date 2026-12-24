"""The dispute workflow through the API (FR-DIS-1…4; spec §8 Dispute, §9.12.1 row 5, §17 Phase 12
tests; D266–D271, D288–D295). One started project per test (the shared `live` fixture): api is
the client, api2 the lead (or another member), api3 an admin.

- a quality dispute: EVIDENCE with a 72 h deadline and its snapshot; the party and observer
  views; statements by the parties only; every party spoke → UNDER_REVIEW; the admin queue;
  resolve needs step-up and the preview's hash; a partial decision posts §9.12.1 row 5's split,
  once (the same key replays; a second decision is 409); the ledger reconciles;
- withdraw: only the opener; the auto-approval clock resumes where it stopped; replays by key;
- a dispute about the project with no milestone: no action is the only outcome;
- non-admins get 404 on every admin dispute route; an admin can't open, read a party's view or
  decide without step-up.

Modules driven: `app/api/v1/disputes.py`, `app/api/v1/admin_disputes.py`,
`app/services/disputes.py`, `app/services/dispute_outcomes.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp

from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.money_world import key
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live, other_member, submit  # noqa: F401
from tests.security.test_team_api import as_dev

CLAIM = "The delivered screens don't match the agreed designs at all."
REASON = "Most of the screens were delivered; two were missing their filters."


def _open(api: Api, **body: Any) -> Any:
    """A case of before Phase 14 (D409): these tests keep its process working."""
    return api.post(
        f"{BASE}/__test__/disputes/old",
        json={"claim": CLAIM, "requested_outcome": "A refund", **body},
    )


def _admin(api3: Api) -> Any:
    return api3.sign_in_as("ADMIN")


def _step_up(api3: Api, admin: Any) -> None:
    """A code is single use (§14.4): after the sign-in at step s, step s+1's code (D288)."""
    code = pyotp.TOTP(admin.totp_secret or "").at(datetime.now(UTC), counter_offset=1)
    r = api3.post(f"{BASE}/auth/step-up", json={"code": code})
    assert r.status_code == 204, r.text


def _queue_ids(api3: Api, params: dict[str, str]) -> set[str]:
    """Every id the admin queue lists for these filters, page by page (oldest first, 25 a
    page)."""
    found: set[str] = set()
    cursor = None
    for _page in range(200):
        r = api3.get(f"{BASE}/admin/disputes", params={**params, **({"cursor": cursor} if cursor
                                                                    else {})})  # fmt: skip
        assert r.status_code == 200, r.text
        found |= {i["id"] for i in r.json()["items"]}
        cursor = r.json()["next_cursor"]
        if cursor is None:
            break
    return found


def _statement(api: Api, did: str, body: str = "My side of it, with the facts.") -> Any:
    return api.post(f"{BASE}/disputes/{did}/statements", json={"body": body})


def test_fr_dis_1_to_4_a_quality_dispute_from_opening_to_a_partial_decision(  # noqa: PLR0915
    api: Api,
    api2: Api,
    api3: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    opened = _open(api, category="MILESTONE_QUALITY", milestone_id=mid)
    assert opened.status_code == 201, opened.text
    did = opened.json()["id"]
    assert opened.json()["status"] == "EVIDENCE"
    deadline = datetime.fromisoformat(opened.json()["evidence_deadline"])
    assert timedelta(hours=71, minutes=59) < deadline - datetime.now(UTC) <= timedelta(hours=72)
    # A second case on the same milestone is refused with a link to the open one.
    again = _open(api, category="OTHER", milestone_id=mid)
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")

    # The parties' view: the claim, the tabs; the evidence was captured at opening.
    view = api.get(f"{BASE}/disputes/{did}").json()
    assert (view["view"], view["side"], view["claim"]) == ("PARTY", "OPENER", CLAIM)
    assert "SUBMISSIONS" in {t["kind"] for t in view["evidence"]}
    assert view["can_withdraw"]
    assert view["can_post_statement"]
    subs = api.get(f"{BASE}/disputes/{did}/evidence/SUBMISSIONS")
    assert subs.status_code == 200
    assert subs.json()["total"] == 1
    assert api.get(f"{BASE}/disputes/{did}/evidence/BOGUS").status_code == 422
    lead_view = api2.get(f"{BASE}/disputes/{did}").json()
    assert (lead_view["side"], lead_view["can_withdraw"]) == ("RESPONDENT", False)
    # Another member is an observer: no claim, statements or evidence.
    as_dev(api2, other_member(live, migration_url))
    watcher = api2.get(f"{BASE}/disputes/{did}").json()
    assert (watcher["view"], watcher["claim"], watcher["statements"], watcher["evidence"]) == (
        "OBSERVER", None, [], [])  # fmt: skip
    assert api2.get(f"{BASE}/disputes/{did}/evidence/SUBMISSIONS").status_code == 404
    assert _statement(api2, did).status_code == 403  # not a party
    as_dev(api2, live["lead"])

    # Statements: the parties only, while EVIDENCE; every party spoke → UNDER_REVIEW.
    assert _statement(api, did).status_code == 201
    assert api.get(f"{BASE}/disputes/{did}").json()["status"] == "EVIDENCE"
    bad_file = api.post(f"{BASE}/disputes/{did}/statements",
                        json={"body": "With a file.", "file_ids": [str(uuid.uuid4())]})  # fmt: skip
    assert bad_file.status_code == 422
    assert _statement(api2, did).status_code == 201
    assert api.get(f"{BASE}/disputes/{did}").json()["status"] == "UNDER_REVIEW"
    late = _statement(api, did)
    assert (late.status_code, _code(late)) == (409, "INVALID_STATE")
    withdraw_late = api.post(f"{BASE}/disputes/{did}/withdraw", headers=key())
    assert (withdraw_late.status_code, _code(withdraw_late)) == (409, "INVALID_STATE")

    # The admin area is hidden from non-admins (§14.17).
    for path in ("/admin/disputes", f"/admin/disputes/{did}"):
        assert api.get(f"{BASE}{path}").status_code == 404
    assert api.post(f"{BASE}/admin/disputes/{did}/preview",
                    json={"outcome": "REFUND", "reason": REASON}).status_code == 404  # fmt: skip

    admin = _admin(api3)
    assert did in _queue_ids(api3, {"status": "UNDER_REVIEW"})
    case = api3.get(f"{BASE}/admin/disputes/{did}").json()
    assert case["allowed_outcomes"] == ["RELEASE_FULL", "PARTIAL", "REFUND", "REQUEST_REVISION"]
    assert case["can_decide"]
    assert len(case["statements"]) == 2
    assert api3.get(f"{BASE}/disputes/{did}").status_code == 404  # admins use /admin
    body = {"outcome": "PARTIAL", "release_bp": 6000, "reason": REASON}
    # An outcome that doesn't fit the category: 422 with the allowed list.
    wrong = api3.post(f"{BASE}/admin/disputes/{did}/preview",
                      json={"outcome": "NO_ACTION", "reason": REASON})  # fmt: skip
    assert wrong.status_code == 422
    preview = api3.post(f"{BASE}/admin/disputes/{did}/preview", json=body)
    assert preview.status_code == 200, preview.text
    p = preview.json()
    amount = case["amount_paisa"]
    assert sum(x["amount_paisa"] for x in p["postings"]) == 0
    assert p["released_paisa"] == amount * 6000 // 10_000
    assert p["refund_paisa"] == amount - p["released_paisa"]
    # The preview wrote nothing.
    assert api3.get(f"{BASE}/admin/disputes/{did}").json()["status"] == "UNDER_REVIEW"

    # Resolve: step-up first, then the preview's hash.
    k = key()
    no_step = api3.post(f"{BASE}/admin/disputes/{did}/resolve",
                        json={**body, "preview_hash": p["preview_hash"]}, headers=k)  # fmt: skip
    assert (no_step.status_code, _code(no_step)) == (403, "STEP_UP_REQUIRED")
    _step_up(api3, admin)
    stale = api3.post(f"{BASE}/admin/disputes/{did}/resolve",
                      json={**body, "preview_hash": "0" * 64}, headers=key())  # fmt: skip
    assert (stale.status_code, _code(stale)) == (409, "PREVIEW_STALE")
    done = api3.post(f"{BASE}/admin/disputes/{did}/resolve",
                     json={**body, "preview_hash": p["preview_hash"]}, headers=k)  # fmt: skip
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["outcome"]["kind"]) == ("RESOLVED", "PARTIAL")
    replay = api3.post(f"{BASE}/admin/disputes/{did}/resolve",
                       json={**body, "preview_hash": p["preview_hash"]}, headers=k)  # fmt: skip
    assert replay.json() == done.json()  # the same key: the stored answer, no new posting
    twice = api3.post(f"{BASE}/admin/disputes/{did}/resolve",
                      json={**body, "preview_hash": p["preview_hash"]}, headers=key())  # fmt: skip
    assert (twice.status_code, _code(twice)) == (409, "INVALID_STATE")

    # The money: one DISPUTE_PARTIAL, the escrow empty, the client's refund exact.
    rows = _sql(migration_url, "SELECT count(*) FROM ledger_transactions WHERE kind = "
                "'DISPUTE_PARTIAL' AND reference_id = :d", d=did)  # fmt: skip
    assert rows[0][0] == 1
    esc = _sql(migration_url, "SELECT status::text FROM escrows WHERE milestone_id = :m", m=mid)
    assert esc[0][0] == "PARTIALLY_RELEASED"
    ms = _sql(migration_url, "SELECT status::text FROM milestones WHERE id = :m", m=mid)
    assert ms[0][0] == "PAID"
    party = api.get(f"{BASE}/disputes/{did}").json()
    assert (party["outcome"]["kind"], party["outcome"]["reason"]) == ("PARTIAL", REASON)
    assert party["your_amount_paisa"] == p["refund_paisa"]


def test_fr_dis_2_withdraw_resumes_the_auto_approval_clock(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    sub = submit(api2, mid)
    assert sub.status_code == 201
    before = _sql(migration_url, "SELECT auto_approve_at FROM milestone_submissions WHERE id = :s",
                  s=sub.json()["id"])[0][0]  # fmt: skip
    opened = _open(api, category="MILESTONE_QUALITY", milestone_id=mid)
    did = opened.json()["id"]
    not_mine = api2.post(f"{BASE}/disputes/{did}/withdraw", headers=key())
    assert not_mine.status_code == 403  # only the opener
    k = key()
    out = api.post(f"{BASE}/disputes/{did}/withdraw", headers=k)
    assert out.status_code == 200, out.text
    assert out.json()["status"] == "WITHDRAWN"
    assert api.post(f"{BASE}/disputes/{did}/withdraw", headers=k).json() == out.json()
    after, decision, decided = _sql(
        migration_url,
        "SELECT auto_approve_at, decision::text, decided_at FROM milestone_submissions "
        "WHERE id = :s", s=sub.json()["id"],
    )[0]  # fmt: skip
    assert decision == "PENDING"
    assert decided is None
    assert after >= before  # resumed from where it stopped, never restarted or earlier
    assert after - before < timedelta(minutes=5)
    state = _sql(migration_url, "SELECT m.status::text, e.status::text, m.auto_approve_at "
                 "FROM milestones m JOIN escrows e ON e.milestone_id = m.id WHERE m.id = :m",
                 m=mid)[0]  # fmt: skip
    assert (state[0], state[1], state[2]) == ("SUBMITTED", "FUNDED", after)
    # The milestone can be disputed again now.
    assert _open(api, category="MILESTONE_QUALITY", milestone_id=mid).status_code == 201


def test_fr_dis_1_a_dispute_about_the_project_closes_with_a_reason_only(
    api: Api,
    api2: Api,
    api3: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    opened = api2.post(f"{BASE}/__test__/disputes/old", json={
        "category": "OTHER", "project_id": live["pid"], "claim": CLAIM,
        "requested_outcome": "An admin's view"})  # fmt: skip
    assert opened.status_code == 201, opened.text
    did = opened.json()["id"]
    view = api.get(f"{BASE}/disputes/{did}").json()
    assert view["side"] == "RESPONDENT"  # a member's claim answers to the client
    # D439: every new snapshot ends with GitHub, then the agreement and the payments.
    assert [e["kind"] for e in view["evidence"]][-3:] == ["GITHUB", "AGREEMENT", "PAYMENTS"]
    assert api.get(f"{BASE}/projects/{live['pid']}/disputes").json()["open_count"] == 1
    assert api3.get(f"{BASE}/projects/{live['pid']}/disputes").status_code == 401  # anonymous
    # Both parties speak: the case goes to an admin at once (the deadline path is tested in
    # tests/integration/test_dispute_workflow.py with a frozen clock).
    assert _statement(api2, did).status_code == 201
    assert _statement(api, did).status_code == 201
    assert api.get(f"{BASE}/disputes/{did}").json()["status"] == "UNDER_REVIEW"
    admin = _admin(api3)
    assert api3.get(f"{BASE}/projects/{live['pid']}/disputes").status_code == 200  # admins read
    case = api3.get(f"{BASE}/admin/disputes/{did}").json()
    assert case["allowed_outcomes"] == ["NO_ACTION"]
    body = {"outcome": "NO_ACTION", "reason": REASON}
    p = api3.post(f"{BASE}/admin/disputes/{did}/preview", json=body).json()
    assert p["postings"] == []
    _step_up(api3, admin)
    done = api3.post(f"{BASE}/admin/disputes/{did}/resolve",
                     json={**body, "preview_hash": p["preview_hash"]}, headers=key())  # fmt: skip
    assert done.status_code == 200, done.text
    mine = api2.get(f"{BASE}/me/disputes").json()["items"]
    assert any(i["id"] == did and i["status"] == "RESOLVED" for i in mine)
    # An admin never opens a dispute (D266).
    assert api3.post(f"{BASE}/__test__/disputes/old", json={
        "category": "OTHER", "project_id": live["pid"], "claim": CLAIM,
        "requested_outcome": "x"}).status_code == 403  # fmt: skip
