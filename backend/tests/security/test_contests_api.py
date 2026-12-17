"""Contests and Phase 12's review decisions (spec §8 Review, §9.14 rule 6, §10.2; D226, D235,
D257; FR-REV-2).

Covered: only the reviewee contests (others get 404), once (CONTEST_EXISTS), within 14 days of
the reveal (a minute late is INVALID_STATE), with this project's evidence only and a reason of
20+ characters; the review becomes CONTESTED, the reviewer and admins are told, the reviewer
never sees the evidence; the re-run update weighs it 0 and logs a new revision; Phase 12's
`decide_contest` (REJECTED → counts again) and `invalidate_review` (removed) re-weigh it; a
decided contest is final.

Modules driven: `app/services/contests.py`, `app/api/v1/reviews.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.models.reviews import ContestStatus
from app.services import contests
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_reputation_update_api import completed, run_update  # noqa: F401
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.test_team_api import confirmed  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]
REASON = "The delay came from the client's late answers, not from my work."


def review_about(url: str, pid: str, reviewee: str, kind: str) -> str:
    return str(_sql(url, "SELECT id FROM reviews WHERE project_id = :p AND reviewee_id = :r "
                         "AND kind = :k", p=pid, r=reviewee, k=kind)[0][0])  # fmt: skip


def contest(api: Api, review_id: str, **body: Any) -> Any:
    return api.post(f"{BASE}/reviews/{review_id}/contest", json={"reason": REASON, **body})


def weight(url: str, review_id: str) -> tuple[Decimal, list[str], str]:
    w, flags, status = _sql(url, "SELECT weight, flags, status::text FROM reviews WHERE id = :r",
                            r=review_id)[0]  # fmt: skip
    return Decimal(w), list(flags), status


def test_FR_REV_2_the_reviewee_contests_once_and_it_stops_counting(  # noqa: N802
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
    assert weight(migration_url, rid)[0] > 0
    # Not the reviewee: the reviewer, a teammate → 404.
    assert contest(api, rid).status_code == 404
    assert contest(api3, rid).status_code == 404
    # Too short, foreign evidence → 422.
    assert contest(api2, rid, reason="unfair").status_code == 422
    assert contest(api2, rid, evidence_ids=[str(uuid.uuid4())]).status_code == 422
    r = contest(api2, rid)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "OPEN"
    # The admins are told by a job after the commit, once per contest (D263).
    cid = uuid.UUID(r.json()["id"])
    told_admins = _job(contests.tell_admins_of_contest(cid))
    assert _job(contests.tell_admins_of_contest(cid)) == 0
    rows = _sql(migration_url, "SELECT count(*) FROM notifications WHERE link_path = :l",
                l=contests.admin_contest_link(cid))[0][0]  # fmt: skip
    assert rows == told_admins
    again = contest(api2, rid)
    assert again.status_code == 409
    assert _code(again) == "CONTEST_EXISTS"
    assert weight(migration_url, rid)[2] == "CONTESTED"
    # The reviewer is told; their view shows the contest's status, not its evidence.
    told = _sql(
        migration_url,
        "SELECT count(*) FROM notifications WHERE user_id = :u AND type = 'REVIEW_CONTESTED'",
        u=completed["client"].user_id,
    )
    assert told[0][0] == 1
    item = next(i for i in api.get(f"{BASE}/projects/{pid}/reviews").json()["items"]
                if i["id"] == rid)  # fmt: skip
    assert item["contest_status"] == "OPEN"
    assert "evidence_ids" not in item
    assert "reason" not in item
    # The re-run weighs it 0 and logs a new revision of the lead's record.
    run_update(api, pid)
    w, flags, _status = weight(migration_url, rid)
    assert w == 0
    assert "CONTESTED" in flags
    revision = _sql(
        migration_url,
        "SELECT inputs_revision FROM reputation_history WHERE project_id = :p "
        "AND developer_id = :d",
        p=pid,
        d=lead,
    )
    assert revision[0][0] == 2
    reasons = next(i for i in api2.get(f"{BASE}/projects/{pid}/reviews").json()["items"]
                   if i["id"] == rid)["weight_reasons"]  # fmt: skip
    assert reasons == ["Not counted while the contest is decided."]
    # Phase 12 rejects the contest: it counts again.
    now = datetime.now(UTC)
    status = _job(contests.decide_contest(uuid.UUID(rid), ContestStatus.REJECTED,
                                          "The rating matches the delivered work.",
                                          uuid.UUID(completed["client"].user_id), now))  # fmt: skip
    assert status.value == "ACTIVE"
    run_update(api, pid)
    assert weight(migration_url, rid)[0] > 0
    with pytest.raises(Exception, match="already decided"):
        _job(contests.decide_contest(uuid.UUID(rid), ContestStatus.UPHELD, "x" * 25,
                                     uuid.UUID(completed["client"].user_id), now))  # fmt: skip


def test_the_contest_period_ends_14_days_after_the_reveal(
    api2: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid = completed["pid"]
    rid = review_about(migration_url, pid, completed["lead"].user_id, "CLIENT_TO_DEV")
    # Test setup only: the reveal was 14 days and a minute ago.
    _sql(migration_url, "UPDATE projects SET reviews_revealed_at = now() - interval '14 days 1 "
                        "minute' WHERE id = :p", p=pid)  # fmt: skip
    late = contest(api2, rid)
    assert late.status_code == 409
    assert _code(late) == "INVALID_STATE"
    _sql(migration_url, "UPDATE projects SET reviews_revealed_at = now() - interval '13 days 23 "
                        "hours 59 minutes' WHERE id = :p", p=pid)  # fmt: skip
    assert contest(api2, rid).status_code == 201


def test_phase_12_removes_a_review(
    api: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid = completed["pid"]
    rid = review_about(migration_url, pid, completed["other"].user_id, "CLIENT_TO_DEV")
    admin = uuid.UUID(completed["client"].user_id)  # the actor id is only audited here
    with pytest.raises(Exception, match="20 characters"):
        _job(contests.invalidate_review(uuid.UUID(rid), "short", admin, datetime.now(UTC)))
    _job(contests.invalidate_review(uuid.UUID(rid), "Abusive language in the comment.", admin,
                                    datetime.now(UTC)))  # fmt: skip
    run_update(api, pid)
    w, flags, status = weight(migration_url, rid)
    assert (w, flags, status) == (Decimal(0), ["INVALIDATED"], "INVALIDATED")
