"""Integrity flags and review contests through the admin API (spec §10.2 Admin, §13.5 screen 47,
§14.13 row 12; D229, D235, D269–D272).

Covered: the admin area is 404 for everyone else; the flag queue filters by status and rule
(unknown values 422, a broken cursor 400); a flag's detail shows the effect of confirming while
it is open; confirming needs a step-up (403 STEP_UP_REQUIRED, then success) and a reason of
20–2000 characters (19 and 2001 refused); a decided flag can't be decided again (409); dismissing
needs no step-up; a flag about the admin is someone else's to decide (403, both ways); the
sanction suspends the flagged user; a contest is decided once, with a step-up.

Modules driven: `app/api/v1/admin_flags.py`, `app/services/admin_flags.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from app.db.context import DbContext
from app.db.session import open_session
from app.models.reviews import FlagRule
from app.services import integrity
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.sanction_world import suspension
from tests.security.test_contests_api import contest, review_about
from tests.security.test_disputes_api import _step_up
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_reputation_update_api import completed, run_update  # noqa: F401
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.test_team_api import confirmed  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]
REASON = "The repeat pattern is a long-standing contract."  # 47 characters
EXACT_20 = "x" * 20


async def _flag(user: str) -> tuple[uuid.UUID, bool]:
    """An R1 flag on one user. Admins aren't told here: the shared test database holds thousands
    of them (the notice itself is tested with the scan)."""
    async with open_session(DbContext.system(), job=True) as db:
        out = await integrity.upsert_flag(db, FlagRule.R1, "USER", [uuid.UUID(user)],
                                          {"projects": 3}, now=datetime.now(UTC),
                                          tell_admins=False)  # fmt: skip
        await db.commit()
    return out


def _flag_ids(api: Api, params: dict[str, str]) -> set[str]:
    """Every flag id the queue lists for these filters, page by page."""
    found: set[str] = set()
    cursor = None
    for _page in range(200):
        r = api.get(f"{BASE}/admin/flags", params={**params, **({"cursor": cursor} if cursor
                                                                 else {})})  # fmt: skip
        assert r.status_code == 200, r.text
        found |= {i["id"] for i in r.json()["items"]}
        cursor = r.json()["next_cursor"]
        if cursor is None:
            break
    return found


def test_confirming_a_flag_needs_a_step_up_and_a_reason_and_happens_once(
    api: Api,
    api3: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid, client = completed["pid"], completed["client"].user_id
    run_update(api, pid)
    flag_id, _new = _job(_flag(client))
    fid = str(flag_id)
    # Hidden from everyone else (§14.17).
    assert api.get(f"{BASE}/admin/flags").status_code == 404
    assert api.get(f"{BASE}/admin/flags/{fid}").status_code == 404
    assert api.post(f"{BASE}/admin/flags/{fid}/dismiss",
                    json={"reason": REASON}).status_code == 404  # fmt: skip

    admin = api3.sign_in_as("ADMIN")
    assert fid in _flag_ids(api3, {"status": "OPEN", "rule": "R1"})
    assert fid not in _flag_ids(api3, {"status": "DISMISSED", "rule": "R1"})
    assert api3.get(f"{BASE}/admin/flags", params={"rule": "R9"}).status_code == 422
    assert api3.get(f"{BASE}/admin/flags", params={"status": "GONE"}).status_code == 422
    assert api3.get(f"{BASE}/admin/flags", params={"cursor": "%%%"}).status_code == 400
    assert api3.get(f"{BASE}/admin/flags", params={"page": "2"}).status_code == 400
    assert api3.get(f"{BASE}/admin/flags/{uuid.uuid4()}").status_code == 404

    detail = api3.get(f"{BASE}/admin/flags/{fid}").json()
    assert (detail["flag"]["status"], detail["can_decide"]) == ("OPEN", True)
    assert [s["id"] for s in detail["flag"]["subjects"]] == [client]
    assert detail["effect"], "an open flag shows what confirming would change"

    url = f"{BASE}/admin/flags/{fid}/confirm"
    no_step_up = api3.post(url, json={"reason": REASON})
    assert (no_step_up.status_code, _code(no_step_up)) == (403, "STEP_UP_REQUIRED")
    _step_up(api3, admin)
    for bad in ({"reason": "x" * 19}, {"reason": "x" * 2001}, {"reason": REASON, "x": 1},
                {"reason": REASON, "suspension": {"days": 14}}, {}):  # fmt: skip
        assert api3.post(url, json=bad).status_code == 422, bad
    done = api3.post(url, json={"reason": EXACT_20})
    assert done.status_code == 200, done.text
    assert done.json() == {"flag_id": fid, "status": "CONFIRMED", "projects_rerun": 1,
                           "suspended": 0}  # fmt: skip
    again = api3.post(url, json={"reason": REASON})
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    dismissed = api3.post(f"{BASE}/admin/flags/{fid}/dismiss", json={"reason": REASON})
    assert dismissed.status_code == 409
    after = api3.get(f"{BASE}/admin/flags/{fid}").json()
    assert (after["flag"]["status"], after["can_decide"], after["effect"]) == (
        "CONFIRMED", False, [])  # fmt: skip
    assert after["reason"] == EXACT_20
    # No status lists every status (D302).
    assert fid in _flag_ids(api3, {"rule": "R1"})
    audit = _sql(migration_url, "SELECT count(*) FROM audit_log WHERE entity_id = :f AND "
                                "action = 'integrity.confirm'", f=fid)[0][0]  # fmt: skip
    assert audit == 1


def test_dismissing_needs_no_step_up_and_a_flag_about_you_is_another_admins(
    api: Api, api2: Api, migration_url: str
) -> None:
    flagged = api.seed("DEVELOPER")
    sanctioned = api.seed("DEVELOPER")
    admin = api2.sign_in_as("ADMIN")
    about_me, _n = _job(_flag(admin.user_id))
    other, _n = _job(_flag(flagged.user_id))
    to_sanction, _n = _job(_flag(sanctioned.user_id))

    # Your own flag: readable, not decidable, by either route.
    mine = api2.get(f"{BASE}/admin/flags/{about_me}").json()
    assert mine["can_decide"] is False
    assert mine["cannot_reason"] == "This flag is about you, so another admin decides it."
    r = api2.post(f"{BASE}/admin/flags/{about_me}/dismiss", json={"reason": REASON})
    assert r.status_code == 403
    _step_up(api2, admin)
    r = api2.post(f"{BASE}/admin/flags/{about_me}/confirm", json={"reason": REASON})
    assert r.status_code == 403

    # Dismissing: no step-up needed (checked on a fresh session without one).
    api.sign_in_as("ADMIN")
    r = api.post(f"{BASE}/admin/flags/{other}/dismiss", json={"reason": REASON})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "DISMISSED"

    # The sanction suspends the flagged developer.
    r = api2.post(f"{BASE}/admin/flags/{to_sanction}/confirm",
                  json={"reason": REASON, "suspension": suspension()})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["suspended"] == 1
    status = _sql(migration_url, "SELECT status::text FROM users WHERE id = :u",
                  u=sanctioned.user_id)[0][0]  # fmt: skip
    assert status == "SUSPENDED"


def test_a_contest_is_decided_once_with_a_step_up(
    api: Api,
    api2: Api,
    api3: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid = completed["pid"]
    lead = completed["lead"].user_id
    run_update(api, pid)
    rid = review_about(migration_url, pid, lead, "CLIENT_TO_DEV")
    filed = contest(api2, rid)
    assert filed.status_code == 201, filed.text
    cid = filed.json()["id"]
    assert api.get(f"{BASE}/admin/contests").status_code == 404
    assert api2.get(f"{BASE}/admin/contests/{cid}").status_code == 404

    admin = api3.sign_in_as("ADMIN")
    queue = api3.get(f"{BASE}/admin/contests", params={"status": "OPEN"})
    assert queue.status_code == 200
    assert api3.get(f"{BASE}/admin/contests", params={"status": "LOST"}).status_code == 422
    detail = api3.get(f"{BASE}/admin/contests/{cid}").json()
    assert (detail["contest"]["status"], detail["contest"]["review_id"]) == ("OPEN", rid)
    assert detail["reason"]

    url = f"{BASE}/admin/contests/{cid}/decide"
    body = {"outcome": "REJECTED", "reason": REASON}
    r = api3.post(url, json=body)
    assert (r.status_code, _code(r)) == (403, "STEP_UP_REQUIRED")
    _step_up(api3, admin)
    for bad in ({**body, "outcome": "MAYBE"}, {**body, "reason": "x" * 19},
                {**body, "reason": "x" * 2001}, {"outcome": "UPHELD"}):  # fmt: skip
        assert api3.post(url, json=bad).status_code == 422, bad
    r = api3.post(url, json=body)
    assert r.status_code == 200, r.text
    assert (r.json()["contest"]["status"], r.json()["can_decide"]) == ("REJECTED", False)
    assert r.json()["decision_reason"] == REASON
    again = api3.post(url, json={**body, "outcome": "UPHELD"})
    assert again.status_code == 409
    assert api3.get(f"{BASE}/admin/contests/{uuid.uuid4()}").status_code == 404
