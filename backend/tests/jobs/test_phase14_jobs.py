"""Phase 14's jobs (spec §25.9, D393) under RQ's SimpleWorker: `disputes.advance` is queued with
its limits, moves a case whose stage has ended by exactly one stage, records each run, and changes
nothing when a retry runs it again.

Modules driven: `app/jobs/dispute_jobs.py`, `app/jobs/scheduler.py`.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable
from typing import Any

import pytest

from app.core.config import Environment
from app.jobs import dispute_jobs, scheduler
from app.services import dispute_stages
from tests.helpers import stack_available
from tests.integration.test_dispute_stages import _case, _get
from tests.integration.test_rls_workspace import _workspace
from tests.security.formation_world import _sql

pytestmark = pytest.mark.jobs
RUNS = "SELECT count(*) FROM jobs WHERE type = 'disputes.advance' AND status = :s"
NOTICES = "SELECT count(*) FROM notifications WHERE type = :t AND link_path = :l"


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def _run(work: Awaitable[Any]) -> Any:
    """Await on a loop of its own, so the worker's job can open another one afterwards."""

    async def main() -> Any:
        from app.db.session import dispose_engines  # noqa: PLC0415

        try:
            return await work
        finally:
            await dispose_engines()

    return asyncio.run(main())


def _work() -> dict[str, Any]:
    from rq import Queue, SimpleWorker  # noqa: PLC0415

    from app.jobs.queues import get_sync_redis  # noqa: PLC0415

    queue = Queue(f"test-p14-{uuid.uuid4().hex}", connection=get_sync_redis())
    job = queue.enqueue("app.jobs.dispute_jobs.advance_job", job_timeout=300)
    SimpleWorker([queue], connection=get_sync_redis()).work(burst=True)
    job.refresh()
    assert job.is_finished, job.exc_info
    result = job.return_value()
    assert isinstance(result, dict)
    return result


def test_advance_moves_an_overdue_case_once_and_a_retry_changes_nothing(
    migration_url: str,
) -> None:
    async def overdue() -> uuid.UUID:
        return await _case(await _workspace())

    did = _run(overdue())  # opened in November 2026: direct resolution ended long ago
    before = _sql(migration_url, RUNS, s="SUCCEEDED")[0][0]
    assert _work()["formal"] >= 1
    first = _run(_get(did))
    assert first.status.value == "EVIDENCE"

    assert _work()["formal"] == 0  # the retry finds the case in its new stage
    again = _run(_get(did))
    assert (again.status, again.stage_deadline) == (first.status, first.stage_deadline)
    link = dispute_stages.link(did)
    assert _sql(migration_url, NOTICES, t="DISPUTE_FORMAL_STAGE", l=link)[0][0] == 2
    assert _sql(migration_url, RUNS, s="SUCCEEDED")[0][0] == before + 2


def test_a_failed_run_is_recorded_and_raised(
    migration_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(_now: Any) -> dict[str, int]:
        raise RuntimeError("the database went away")

    before = _sql(migration_url, RUNS, s="FAILED")[0][0]
    monkeypatch.setattr(dispute_jobs.dispute_stages, "advance_due", broken)
    with pytest.raises(RuntimeError):
        dispute_jobs.advance_job()
    assert _sql(migration_url, RUNS, s="FAILED")[0][0] == before + 1


def test_the_scheduler_queues_it_with_its_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    queued: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr("rq.Queue.enqueue", lambda _self, *args, **kw: queued.append((args, kw)))
    scheduler.enqueue_disputes_advance()
    [(args, kw)] = queued
    assert args == (dispute_jobs.advance_job,)
    assert kw["job_timeout"] == 300
    assert kw["retry"].max == 1
