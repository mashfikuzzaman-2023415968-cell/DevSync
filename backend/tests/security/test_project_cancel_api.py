"""Cancelling a project while the work is on (spec §8 Project, §9.12.1, §10.2, §14.13 row 12;
D135, D182, D276, D303).

Covered on a started project (api is the client, api2 the lead, api3 an admin):
- the client cancels: a short reason is refused (422); the funded milestone that hasn't started
  is refunded to the client (fee kept), the active one is frozen and goes to an admin as an
  `OTHER` case with origin CANCELLATION opened by the client; the bonus pool goes back; the
  project is CANCELLED at once, the team stays until the case is decided, then is released; a
  second cancel is 409; another client gets 404; the ledger's invariants hold;
- an admin cancels: hidden from everyone else (404); a step-up, then an `Idempotency-Key`, are
  required; while a milestone is in review the 409 says what to finish first and the read view
  says the same; after the approval the cancel goes through and a repeat with the same key
  returns the same answer.

Modules driven: `app/services/project_cancel.py`, `app/services/admin_projects.py`,
`app/schemas/admin_projects.py`,
`app/api/v1/admin_projects.py`, `app/services/projects.py`.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.db.context import DbContext
from app.db.session import open_session
from app.services import ledger_verify
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.money_world import deposit, key
from tests.security.test_disputes_api import _step_up
from tests.security.test_funding_api import fund, payments, ready, wallet  # noqa: F401
from tests.security.test_submissions_api import approve, live, submit  # noqa: F401

pytestmark = [pytest.mark.security, pytest.mark.api]
REASON = "The client's company closed; nothing more can be delivered."


async def _ledger_ok() -> bool:
    async with open_session(DbContext.system(), job=True) as db:
        return (await ledger_verify.check(db)).ok


def _by_name(api: Api, pid: str) -> dict[str, dict[str, Any]]:
    return {m["name"]: m for m in payments(api, pid)["milestones"]}


def _members(url: str, pid: str) -> set[str]:
    rows = _sql(url, "SELECT tm.status::text FROM team_members tm JOIN teams t ON t.id = "
                     "tm.team_id WHERE t.project_id = :p AND tm.status IN ('ACTIVE', "
                     "'COMPLETED')", p=pid)  # fmt: skip
    return {r[0] for r in rows}


def test_the_client_cancels_mid_work_refund_hold_and_a_case(  # noqa: PLR0915
    api: Api,
    api2: Api,
    api3: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    pid = live["pid"]
    design, build = live["design"], live["build"]
    deposit(api, build["gross_paisa"])
    funded = fund(api, build["milestone_id"], build["gross_paisa"])
    assert funded.status_code == 200, funded.text
    before = _by_name(api, pid)
    assert before[design["name"]]["status"] == "ACTIVE"
    assert before[build["name"]]["escrow_status"] == "FUNDED"
    start_wallet = wallet(api)
    pool = payments(api, pid)["bonus_pool"]["remaining_paisa"]
    assert pool > 0  # the fixture starts with the bonus pool

    url = f"{BASE}/projects/{pid}/cancel"
    short = api.post(url, json={"reason": "Too short."})
    assert (short.status_code, _code(short)) == (422, "VALIDATION_ERROR")
    api3.sign_in_as("CLIENT")  # another client
    assert api3.post(url, json={"reason": REASON}).status_code == 404

    r = api.post(url, json={"reason": REASON})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CANCELLED"
    after = _by_name(api, pid)
    assert (after[build["name"]]["status"], after[build["name"]]["escrow_status"]) == (
        "REFUNDED", "REFUNDED")  # fmt: skip
    assert (after[design["name"]]["status"], after[design["name"]]["escrow_status"]) == (
        "DISPUTED", "FROZEN")  # fmt: skip
    # The client gets the build's A back (the fee stays) and what was left of the bonus pool.
    assert wallet(api) == start_wallet + build["amount_paisa"] + pool
    assert payments(api, pid)["bonus_pool"]["returned_paisa"] == pool
    case = _sql(migration_url, "SELECT id, category::text, origin, status::text, opened_by "
                               "FROM disputes WHERE project_id = :p", p=pid)  # fmt: skip
    assert len(case) == 1
    did, category, origin, status, opener = case[0]
    assert (category, origin, status) == ("OTHER", "CANCELLATION", "NEGOTIATION")
    assert str(opener) == str(_sql(migration_url, "SELECT client_id FROM projects WHERE id = :p",
                                   p=pid)[0][0])  # fmt: skip
    assert _members(migration_url, pid) == {"ACTIVE"}  # released only after the case
    again = api.post(url, json={"reason": REASON})
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    assert _job(_ledger_ok())

    # The two sides settle what the started work is worth (§25.6.1): the team is released.
    api3.client.cookies.clear()
    api3.sign_in_as("ADMIN")
    case_view = api3.get(f"{BASE}/admin/disputes/{did}").json()
    assert (case_view["can_decide"], case_view["origin"]) == (False, "CANCELLATION")
    party = api.get(f"{BASE}/disputes/{did}").json()
    assert party["can_withdraw"] is False  # the project is over: its money must be settled
    assert party["process"]["offer_outcomes"] == ["RELEASE_FULL", "PARTIAL", "REFUND"]
    outcome = {"kind": "REFUND"}
    shown = api2.post(f"{BASE}/disputes/{did}/offers/preview", json={"outcome": outcome})
    assert shown.status_code == 200, shown.text
    offer = {"outcome": outcome, "preview_hash": shown.json()["preview_hash"]}
    made = api2.post(f"{BASE}/disputes/{did}/offers", json=offer)
    assert made.status_code == 201, made.text
    offer_id = made.json()["process"]["offers"][0]["id"]
    done = api.post(f"{BASE}/offers/{offer_id}/accept", headers=key())
    assert (done.status_code, done.json()["status"]) == (200, "SETTLED")
    assert _members(migration_url, pid) == {"COMPLETED"}
    assert _job(_ledger_ok())


def test_an_admin_cancels_with_step_up_and_a_key_once_nothing_waits(
    api: Api,
    api2: Api,
    api3: Api,
    live: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid = live["pid"]
    design = live["design"]
    url = f"{BASE}/admin/projects/{pid}/cancel"
    assert api.get(f"{BASE}/admin/projects/{pid}").status_code == 404
    assert api.post(url, json={"reason": REASON}, headers=key()).status_code == 404

    admin = api3.sign_in_as("ADMIN")
    title = _sql(migration_url, "SELECT title FROM projects WHERE id = :p", p=pid)[0][0]
    listed = api3.get(f"{BASE}/admin/projects", params={"q": title, "status": "IN_PROGRESS"})
    assert pid in {p["id"] for p in listed.json()["items"]} or listed.json()["next_cursor"]
    assert api3.get(f"{BASE}/admin/projects", params={"status": "LOST"}).status_code == 422
    assert api3.get(f"{BASE}/admin/projects/{uuid.uuid4()}").status_code == 404
    r = api3.post(url, json={"reason": REASON}, headers=key())
    assert (r.status_code, _code(r)) == (403, "STEP_UP_REQUIRED")
    _step_up(api3, admin)
    assert api3.post(url, json={"reason": REASON}).status_code == 422  # no key
    assert api3.post(url, json={"reason": "x" * 19}, headers=key()).status_code == 422
    assert api3.post(url, json={"reason": "x" * 501}, headers=key()).status_code == 422

    # A milestone in review: refused, and the read view says what to finish first.
    sub = submit(api2, design["milestone_id"])
    assert sub.status_code == 201, sub.text
    waiting = api3.post(url, json={"reason": REASON}, headers=key())
    assert (waiting.status_code, _code(waiting)) == (409, "INVALID_STATE")
    assert "is in review" in waiting.json()["error"]["message"]
    view = api3.get(f"{BASE}/admin/projects/{pid}").json()
    assert view["can_cancel"] is False
    assert "is in review" in view["cannot_cancel_reason"]
    assert approve(api, sub.json()["id"], 5).status_code == 200
    assert api3.get(f"{BASE}/admin/projects/{pid}").json()["can_cancel"] is True

    same = key()
    first = api3.post(url, json={"reason": REASON}, headers=same)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "CANCELLED"
    replay = api3.post(url, json={"reason": REASON}, headers=same)
    assert (replay.status_code, replay.json()) == (200, first.json())
    view = api3.get(f"{BASE}/admin/projects/{pid}").json()
    assert view["project"]["status"] == "CANCELLED"
    assert view["cancel_reason"] == REASON
    assert len(view["disputes"]) == len(first.json()["disputes"])
