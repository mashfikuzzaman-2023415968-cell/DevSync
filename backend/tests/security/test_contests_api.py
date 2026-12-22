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


# --------------------------------------------------------------------------- a review case (§25.6)


def _review_case(world: dict[str, Any], reviewee: str, rid: str) -> tuple[uuid.UUID, Any]:
    """The reviewee opens an Unfair review case; it reaches investigation, claimed by an admin."""
    from datetime import date  # noqa: PLC0415

    from app.schemas.dispute_opening import CaseIn  # noqa: PLC0415
    from app.services import dispute_opening  # noqa: PLC0415
    from tests.integration.test_dispute_process import claimed, ctx  # noqa: PLC0415

    form = CaseIn.model_validate({
        "category": "UNFAIR_REVIEW", "project_id": world["pid"], "review_id": rid,
        "description": "The three stars ignore the delivered work and the client's late answers.",
        "events": [{"date": date(2026, 11, 1), "text": "The reviews appeared"}],
        "requested_outcome": "REMOVE_REVIEW",
    })  # fmt: skip
    did = _job(dispute_opening.open_case(ctx(uuid.UUID(reviewee), "DEVELOPER", datetime.now(UTC)),
                                         form))  # fmt: skip
    return _job(claimed(did))  # type: ignore[no-any-return]


def _decide_review(world: dict[str, Any], did: uuid.UUID, admin: Any, kind: str) -> datetime:
    from app.schemas.dispute_process import CaseDecisionIn  # noqa: PLC0415
    from app.schemas.disputes import OutcomeIn  # noqa: PLC0415
    from app.services import dispute_decisions as decisions  # noqa: PLC0415
    from tests.integration.test_dispute_process import CHECKS, WHY  # noqa: PLC0415

    shown = _job(decisions.preview(admin, did, OutcomeIn(kind=kind)))
    against = "CLIENT" if kind == "REMOVE_REVIEW" else "NONE"
    form = CaseDecisionIn.model_validate({
        "summary": "Whether the client's review of this developer was fair.",
        "evidence_considered": [{"kind": "SNAPSHOT", "ref": "REVIEW"}],
        "policy_sections": ["9.5"], "checklist": dict.fromkeys(CHECKS, True),
        "findings": "The records show the rating against what was delivered and when.",
        "finding_against": against,
        "finding_subjects": [world["client"].user_id] if against == "CLIENT" else [],
        "explanation": WHY, "outcome": {"kind": kind}, "preview_hash": shown.preview_hash,
    })  # fmt: skip
    _job(decisions.decide(admin, did, form, str(uuid.uuid4())))
    return admin.now  # type: ignore[no-any-return]


def _finish(url: str, did: uuid.UUID, decided: datetime) -> None:
    import asyncio  # noqa: PLC0415
    from datetime import timedelta  # noqa: PLC0415

    from app.services import dispute_decisions as decisions  # noqa: PLC0415

    due = decided + timedelta(days=7, seconds=1)

    async def two_workers() -> None:
        await asyncio.gather(decisions.finish_due(due), decisions.finish_due(due))

    _job(two_workers())
    status = _sql(url, "SELECT status::text, held_outcome FROM disputes WHERE id = :d", d=did)
    assert status[0] == ("RESOLVED", None)


def test_a_removed_review_stays_until_the_appeal_window_ends_then_stops_counting_once(
    api: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid, other = completed["pid"], completed["other"].user_id
    rid = review_about(migration_url, pid, other, "CLIENT_TO_DEV")
    did, admin = _review_case(completed, other, rid)
    assert weight(migration_url, rid)[2] == "CONTESTED"  # the case files the contest
    decided = _decide_review(completed, did, admin, "REMOVE_REVIEW")
    assert weight(migration_url, rid)[2] == "CONTESTED"  # nothing changes in the window
    _finish(migration_url, did, decided)
    run_update(api, pid)
    assert weight(migration_url, rid) == (Decimal(0), ["INVALIDATED"], "INVALIDATED")
    entries = _sql(migration_url, "SELECT count(*) FROM audit_log WHERE entity_id = :r "
                                  "AND action = 'review.invalidate'", r=rid)  # fmt: skip
    assert entries[0][0] == 1  # two workers, one removal


def test_a_kept_review_counts_again_after_the_appeal_window(
    api: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid, lead = completed["pid"], completed["lead"].user_id
    rid = review_about(migration_url, pid, lead, "CLIENT_TO_DEV")
    did, admin = _review_case(completed, lead, rid)
    decided = _decide_review(completed, did, admin, "KEEP_REVIEW")
    assert weight(migration_url, rid)[2] == "CONTESTED"
    _finish(migration_url, did, decided)
    run_update(api, pid)
    w, _flags, status = weight(migration_url, rid)
    assert (status, w > 0) == ("ACTIVE", True)
    contest_row = _sql(migration_url, "SELECT status::text FROM review_contests "
                                      "WHERE review_id = :r", r=rid)  # fmt: skip
    assert contest_row[0][0] == "REJECTED"
