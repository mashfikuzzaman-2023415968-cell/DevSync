"""Phase 11's jobs (spec §11; D230, D232, D234).

- `reputation.update_project` (60 s, 3 retries) and `integrity.scan` (10 min, 1 retry) are
  registered with §11's limits; the scan runs nightly at 02:00 Asia/Dhaka and a dispatcher runs
  every minute;
- the debounce (D165's way): the first review of a burst marks the scan due; a scan is queued
  only two minutes later; the dispatcher clears the mark before queuing, so a review arriving
  meanwhile marks it again and the next minute queues another scan: the last event is never lost;
- under RQ's SimpleWorker, `integrity.scan` runs twice with the same result (no new flag the
  second time) and `reputation.update_project` skips a project that isn't completed.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.task_queue import TASKS
from app.jobs import reputation_jobs, scheduler
from app.services import integrity

pytestmark = pytest.mark.jobs
NOW = datetime(2026, 12, 1, 6, tzinfo=UTC)
needs_stack = pytest.mark.skipif(
    not os.environ.get("REDIS_URL"), reason="needs Redis and Postgres from the test stack"
)


def test_the_jobs_are_registered_with_section_11_limits() -> None:
    update, scan = TASKS["reputation.update_project"], TASKS["integrity.scan"]
    assert (update.path, update.timeout, update.retries) == (
        "app.jobs.reputation_jobs.update_project_job", 60, 3,
    )  # fmt: skip
    assert (scan.path, scan.timeout, scan.retries) == (
        "app.jobs.reputation_jobs.integrity_scan_job", 600, 1,
    )  # fmt: skip
    notice = TASKS["review.contest_admins"]
    assert (notice.path, notice.timeout, notice.retries) == (
        "app.jobs.reputation_jobs.contest_admins_job", 120, 1,
    )  # fmt: skip
    jobs = {j.id: j for j in scheduler.build_scheduler().get_jobs()}
    nightly = str(jobs["integrity.scan"].trigger)
    assert "hour='2'" in nightly
    assert "minute='0'" in nightly
    assert jobs["integrity.dispatch"].trigger.interval == timedelta(minutes=1)


@needs_stack
async def test_the_debounce_never_loses_the_last_event(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.redis import get_redis  # noqa: PLC0415

    queued: list[str] = []
    monkeypatch.setattr(integrity.task_queue, "enqueue", lambda name, *a: queued.append(name))
    await get_redis().delete(integrity.DIRTY_KEY)
    await integrity.mark_dirty(NOW)
    await integrity.mark_dirty(NOW + timedelta(seconds=30))  # the burst keeps the first mark
    assert not await integrity.dispatch_if_due(NOW + timedelta(seconds=119))
    assert await integrity.dispatch_if_due(NOW + timedelta(seconds=121))
    assert queued == ["integrity.scan"]
    # A review just after the dispatch: marked again, scanned by the next dispatch.
    await integrity.mark_dirty(NOW + timedelta(seconds=122))
    assert not await integrity.dispatch_if_due(NOW + timedelta(seconds=150))
    assert await integrity.dispatch_if_due(NOW + timedelta(seconds=243))
    assert queued == ["integrity.scan", "integrity.scan"]
    assert not await integrity.dispatch_if_due(NOW + timedelta(seconds=400))  # nothing left


def _run(func: Any, *args: str) -> Any:
    from rq import Queue, SimpleWorker  # noqa: PLC0415

    from app.jobs.queues import get_sync_redis  # noqa: PLC0415

    queue = Queue(f"test-p11-{uuid.uuid4().hex}", connection=get_sync_redis())
    job = queue.enqueue(func, *args, job_timeout=600)
    SimpleWorker([queue], connection=get_sync_redis()).work(burst=True)
    job.refresh()
    assert job.is_finished, job.exc_info
    return job.return_value()


@needs_stack
def test_the_scan_is_idempotent_under_a_simple_worker() -> None:
    first = _run(reputation_jobs.integrity_scan_job)
    assert set(first) == {"flags_created", "flags_refreshed", "trust_refreshed"}
    second = _run(reputation_jobs.integrity_scan_job)
    assert second["flags_created"] == 0
    assert second["flags_refreshed"] == first["flags_created"] + first["flags_refreshed"]


@needs_stack
def test_the_update_skips_a_project_that_isnt_completed() -> None:
    assert _run(reputation_jobs.update_project_job, str(uuid.uuid4())) == {"skipped": 1}


@needs_stack
def test_the_contest_notice_for_an_unknown_contest_tells_nobody() -> None:
    assert _run(reputation_jobs.contest_admins_job, str(uuid.uuid4())) == {"told": 0}
