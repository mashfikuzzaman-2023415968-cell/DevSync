"""Auto-approval (spec §8 "AUTO_APPROVED → PAID (no client action within 7 days)", §11
`lifecycle.expire`, §14.13 row 10; D186, D195; FR-DEL-4).

With the job's "now" given as exact instants (FrozenClock-style, as the scheduler would run it):
one minute before the countdown nothing happens; at the instant the submission is approved
automatically at 4 stars and paid through the same release; a request for changes a second
before wins; a run missed while the scheduler was down catches up later; two workers at once
release once; a client approving afterwards is refused; a disputed milestone never
auto-approves; the test route's `as_of` reaches "7 days later" without rewriting a stored time.

Modules driven: `app/services/submissions.py` (`auto_approve_due`), `app/jobs/email_jobs.py`
(`expire_records`), `app/api/v1/test_seed.py` (`/lifecycle/expire` with `as_of`).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.jobs.email_jobs import expire_records
from app.services import submissions as submissions_svc
from tests.agreements import UNMET
from tests.helpers import Api
from tests.security.formation_world import BASE, _job, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import approve, live, submit  # noqa: F401
from tests.security.workspace_world import audits

pytestmark = [pytest.mark.security, pytest.mark.api, pytest.mark.jobs]


def _at(sub: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(sub["auto_approve_at"].replace("Z", "+00:00"))


def _status(url: str, milestone_id: str) -> tuple[str, str]:
    row = _sql(
        url,
        "SELECT m.status::text, s.decision::text FROM milestones m JOIN "
        "milestone_submissions s ON s.milestone_id = m.id WHERE m.id = :m "
        "ORDER BY s.round DESC LIMIT 1",
        m=milestone_id,
    )[0]
    return str(row[0]), str(row[1])


def test_FR_DEL_4_auto_approval_at_the_instant_and_not_a_minute_before(  # noqa: N802
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    sub = submit(api2, mid).json()
    due = _at(sub)
    _job(submissions_svc.auto_approve_due(due - timedelta(minutes=1)))
    assert _status(migration_url, mid) == ("SUBMITTED", "PENDING")
    _job(submissions_svc.auto_approve_due(due))
    assert _status(migration_url, mid) == ("PAID", "AUTO_APPROVED")
    row = _sql(
        migration_url,
        "SELECT rating, auto, decided_by FROM milestone_submissions WHERE id = :s",
        s=sub["id"],
    )[0]
    assert tuple(row) == (4, True, None)
    payouts = _sql(
        migration_url, "SELECT policy->>'rating' FROM payouts WHERE milestone_id = :m", m=mid
    )
    assert payouts
    assert {p[0] for p in payouts} == {"4"}
    assert audits(migration_url, mid, "milestone.auto_approve") == 1
    events = _sql(
        migration_url,
        "SELECT count(*) FROM activity_events WHERE entity_id = :m "
        "AND type = 'milestone.auto_approved' AND actor_id IS NULL",
        m=mid,
    )
    assert events[0][0] == 1
    _job(submissions_svc.auto_approve_due(due + timedelta(days=1)))  # idempotent
    releases = _sql(
        migration_url,
        "SELECT count(*) FROM ledger_transactions WHERE kind = 'RELEASE' AND reference_id = :m",
        m=mid,
    )
    assert releases[0][0] == 1
    late = approve(api, sub["id"], 5)
    assert late.status_code == 409


def test_changes_a_second_before_win(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    sub = submit(api2, mid).json()
    r = api.post(
        f"{BASE}/submissions/{sub['id']}/request-changes",
        json={"reason": "BUGS", "comment": "Totals are wrong.", "unmet_criteria": UNMET},
    )
    assert r.status_code == 200
    _job(submissions_svc.auto_approve_due(_at(sub)))
    assert _status(migration_url, mid) == ("CHANGES_REQUESTED", "CHANGES")


def test_a_missed_run_catches_up_and_two_workers_release_once(
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    sub = submit(api2, mid).json()
    later = _at(sub) + timedelta(days=3)  # the scheduler was down for three days

    async def two_workers() -> list[int]:
        return list(
            await asyncio.gather(
                submissions_svc.auto_approve_due(later), submissions_svc.auto_approve_due(later)
            )
        )

    _job(two_workers())
    assert _status(migration_url, mid) == ("PAID", "AUTO_APPROVED")
    releases = _sql(
        migration_url,
        "SELECT count(*) FROM ledger_transactions WHERE kind = 'RELEASE' AND reference_id = :m",
        m=mid,
    )
    assert releases[0][0] == 1
    payout_rows = _sql(
        migration_url,
        "SELECT count(DISTINCT member_id), count(*) FROM payouts WHERE milestone_id = :m",
        m=mid,
    )[0]
    assert payout_rows[0] == payout_rows[1]


def test_a_disputed_milestone_never_auto_approves(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    sub = submit(api2, mid).json()
    r = api.post(
        f"{BASE}/__test__/disputes/old",
        json={
            "category": "MILESTONE_QUALITY",
            "milestone_id": mid,
            "claim": "Nothing works as described in the brief.",
            "requested_outcome": "Rework",
        },
    )
    assert r.status_code == 201, r.text
    _job(expire_records(_at(sub) + timedelta(days=1)))
    assert _status(migration_url, mid) == ("DISPUTED", "DISPUTED")


def test_the_test_route_reaches_seven_days_later(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    sub = submit(api2, mid).json()
    stored = _sql(
        migration_url,
        "SELECT auto_approve_at FROM milestone_submissions WHERE id = :s",
        s=sub["id"],
    )[0][0]
    early = api.post(
        f"{BASE}/__test__/lifecycle/expire",
        json={"as_of": (_at(sub) - timedelta(seconds=1)).isoformat()},
    )
    assert early.status_code == 200
    assert _status(migration_url, mid) == ("SUBMITTED", "PENDING")
    r = api.post(f"{BASE}/__test__/lifecycle/expire", json={"as_of": _at(sub).isoformat()})
    assert r.status_code == 200, r.text
    assert r.json()["auto_approved"] >= 1
    assert _status(migration_url, mid) == ("PAID", "AUTO_APPROVED")
    after = _sql(
        migration_url,
        "SELECT auto_approve_at FROM milestone_submissions WHERE id = :s",
        s=sub["id"],
    )[0][0]
    assert after == stored  # no stored time was rewritten (D195)
    assert api.post(f"{BASE}/__test__/lifecycle/expire").status_code == 200  # no body: now
