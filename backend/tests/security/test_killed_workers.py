"""A worker killed in the middle of a money job or an email (spec §15.6, D457).

A kill is simulated by a `BaseException` (nothing in the job may catch it, as nothing runs after
SIGKILL) at the worst moments: before the money transaction commits, and after it committed but
before RQ recorded the job as done, so RQ runs it again. For email: after the claim committed and
before (or after) the SMTP send.

- money: the effect happens exactly once (one RELEASE, one payout per member);
- email: no email is lost; the one being sent may arrive twice.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import insert, select, update

from app.db.context import DbContext
from app.db.session import open_session
from app.jobs import email_jobs
from app.models.identity import EmailOutbox, OutboxStatus
from app.services import submissions as submissions_svc
from tests.helpers import Api, unique_email
from tests.security.formation_world import _job, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live, submit  # noqa: F401

pytestmark = [pytest.mark.jobs, pytest.mark.api]


class _Killed(BaseException):
    """Stands in for SIGKILL: no `except Exception` sees it."""


def _at(sub: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(sub["auto_approve_at"].replace("Z", "+00:00"))


def _money(url: str, milestone_id: str) -> tuple[int, int, int, str]:
    releases = _sql(
        url,
        "SELECT count(*) FROM ledger_transactions WHERE kind = 'RELEASE' AND reference_id = :m",
        m=milestone_id,
    )[0][0]
    payouts = _sql(
        url,
        "SELECT count(DISTINCT member_id), count(*) FROM payouts WHERE milestone_id = :m",
        m=milestone_id,
    )[0]
    status = _sql(url, "SELECT status::text FROM milestones WHERE id = :m", m=milestone_id)[0][0]
    return int(releases), int(payouts[0]), int(payouts[1]), str(status)


def _alone_in_the_window(url: str, milestone_id: str) -> None:
    """The job approves every due submission in the database; earlier tests leave pending ones
    behind. Move them out of the window so the kill and the retry act on this milestone only."""
    _sql(
        url,
        "UPDATE milestone_submissions SET auto_approve_at = auto_approve_at + interval '100 years'"
        " WHERE decision = 'PENDING' AND milestone_id <> :m",
        m=milestone_id,
    )


def test_money_job_killed_before_its_commit_then_rerun_pays_once(
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mid = live["design"]["milestone_id"]
    when = _at(submit(api2, mid).json()) + timedelta(seconds=1)
    _alone_in_the_window(migration_url, mid)
    real = submissions_svc.decide_approval

    async def dies_after_the_release(*args: Any, **kwargs: Any) -> Any:
        await real(*args, **kwargs)  # the release and payouts are written, not committed
        raise _Killed

    monkeypatch.setattr(submissions_svc, "decide_approval", dies_after_the_release)
    with pytest.raises(_Killed):
        _job(submissions_svc.auto_approve_due(when))
    releases, _members, _rows, status = _money(migration_url, mid)
    assert (releases, status) == (0, "SUBMITTED")  # rolled back with the dead transaction

    monkeypatch.setattr(submissions_svc, "decide_approval", real)
    assert _job(submissions_svc.auto_approve_due(when)) == 1  # RQ's retry
    releases, members, rows, status = _money(migration_url, mid)
    assert (releases, status) == (1, "PAID")
    assert members == rows


def test_money_job_killed_after_its_commit_then_rerun_pays_once(
    api2: Api,
    live: dict[str, Any],  # noqa: F811
    migration_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Committed, then the worker died before RQ marked the job done: RQ runs it again."""
    mid = live["design"]["milestone_id"]
    when = _at(submit(api2, mid).json()) + timedelta(seconds=1)
    _alone_in_the_window(migration_url, mid)

    async def dies_after_commit(*_a: Any, **_k: Any) -> None:
        raise _Killed

    with monkeypatch.context() as m:
        m.setattr(submissions_svc.monitoring, "mark_dirty", dies_after_commit)
        with pytest.raises(_Killed):
            _job(submissions_svc.auto_approve_due(when))
    first = _money(migration_url, mid)
    assert (first[0], first[3]) == (1, "PAID")
    assert _job(submissions_svc.auto_approve_due(when)) == 0  # the retry finds nothing to do
    assert _money(migration_url, mid) == first


# ------------------------------------------------------------------------------ email


@pytest.fixture
async def one_email(migrated: str) -> str:
    """One pending email, alone in the queue (earlier suites leave many waiting)."""
    async with open_session(DbContext.system(), job=True) as db:
        await db.execute(
            update(EmailOutbox)
            .where(EmailOutbox.status == OutboxStatus.PENDING)
            .values(status=OutboxStatus.FAILED, last_error="cleared by test")
        )
        await db.commit()
    to = unique_email()
    async with open_session(DbContext.guest()) as db:
        await db.execute(
            insert(EmailOutbox).values(
                to_email=to, template="verify_email",
                payload={"name": "N", "link": "https://x/verify-email?token=secret"},
            )
        )  # fmt: skip
        await db.commit()
    return to


async def _status(to: str) -> OutboxStatus:
    async with open_session(DbContext.system(), job=True) as db:
        row = await db.scalar(select(EmailOutbox.status).where(EmailOutbox.to_email == to))
        assert row is not None
        return OutboxStatus(row)


class _Later:
    def __init__(self, delta: timedelta) -> None:
        self.delta = delta

    def now(self) -> datetime:
        from app.core.clock import Clock  # noqa: PLC0415

        return Clock().now() + self.delta


@pytest.mark.parametrize("dies", ["before_send", "after_send"])
async def test_email_worker_killed_mid_send_is_sent_after_the_lease(
    one_email: str, monkeypatch: pytest.MonkeyPatch, dies: str
) -> None:
    sent: list[str] = []

    def smtp(_settings: Any, message: Any) -> None:
        if dies == "after_send":
            sent.append(str(message["To"]))
        raise _Killed

    monkeypatch.setattr(email_jobs, "send_via_smtp", smtp)
    with pytest.raises(_Killed):
        await email_jobs.send_due_emails()
    assert await _status(one_email) == OutboxStatus.PENDING  # claimed, leased, not lost

    monkeypatch.setattr(email_jobs, "send_via_smtp", lambda _s, m: sent.append(str(m["To"])))
    await email_jobs.send_due_emails()
    assert one_email not in sent or dies == "after_send"  # leased: no other run takes it yet

    monkeypatch.setattr(email_jobs, "get_clock", lambda: _Later(email_jobs.CLAIM_LEASE))
    await email_jobs.send_due_emails()
    assert await _status(one_email) == OutboxStatus.SENT
    expected = 2 if dies == "after_send" else 1  # the one being sent may arrive twice
    assert sent.count(one_email) == expected
