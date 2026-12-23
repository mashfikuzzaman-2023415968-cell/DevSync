"""Phase 14's jobs (spec §25.9, D393) under RQ's SimpleWorker: `disputes.advance` is queued with
its limits, moves a case whose stage has ended by exactly one stage, records each run, and changes
nothing when a retry runs it again. `sanctions.expire` ends a suspension once and gives the account
back.

Modules driven: `app/jobs/dispute_jobs.py`, `app/jobs/sanction_jobs.py`,
`app/jobs/evidence_jobs.py`, `app/jobs/scheduler.py`.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update

from app.core.audit import write_audit
from app.core.config import Environment
from app.core.fair_work_types import SANCTION_FACTORS, SanctionKind, SanctionStatus
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs import dispute_jobs, evidence_jobs, sanction_jobs, scheduler
from app.models.fair_work import UserSanction
from app.models.identity import User
from app.services import dispute_stages
from tests.helpers import stack_available
from tests.integration.test_dispute_stages import _case, _get
from tests.integration.test_rls_profiles import make_user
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


def _work(job_name: str = "app.jobs.dispute_jobs.advance_job") -> dict[str, Any]:
    from rq import Queue, SimpleWorker  # noqa: PLC0415

    from app.jobs.queues import get_sync_redis  # noqa: PLC0415

    queue = Queue(f"test-p14-{uuid.uuid4().hex}", connection=get_sync_redis())
    job = queue.enqueue(job_name, job_timeout=300)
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


def test_expire_ends_a_suspension_once_and_a_retry_changes_nothing(migration_url: str) -> None:
    async def suspended() -> tuple[uuid.UUID, uuid.UUID]:
        user, admin = await make_user("DEVELOPER"), await make_user("ADMIN")
        async with open_session(DbContext.system(), job=True) as db:
            row = UserSanction(
                user_id=user, kind=SanctionKind.SUSPENSION, scopes=[], reason="x" * 60,
                policy_sections=["10.4"], factors=dict.fromkeys(SANCTION_FACTORS, "Weighed"),
                source="DIRECT", decided_by=admin, status=SanctionStatus.ACTIVE,
                starts_at=datetime.now(UTC) - timedelta(days=5),
                ends_at=datetime.now(UTC) - timedelta(seconds=1),
            )  # fmt: skip
            db.add(row)
            # As `sanctions.issue` does: the gate checks every sanction left here (phase14_check).
            await write_audit(db, action="user.sanction", entity_type="user", entity_id=user,
                              actor_id=admin, actor_role="ADMIN")  # fmt: skip
            await db.execute(update(User).where(User.id == user).values(status="SUSPENDED"))
            await db.commit()
            return user, row.id

    user, sanction = _run(suspended())
    job = "app.jobs.sanction_jobs.expire_job"
    assert _work(job)["ended"] >= 1
    status = "SELECT status::text FROM users WHERE id = :u"
    assert _sql(migration_url, status, u=str(user))[0][0] == "ACTIVE"
    assert _work(job)["ended"] == 0
    row = _sql(migration_url, "SELECT status::text FROM user_sanctions WHERE id = :s",
               s=str(sanction))  # fmt: skip
    assert row[0][0] == "EXPIRED"
    told = _sql(migration_url, NOTICES, t="SANCTION_ENDED", l=f"/sanctions?sanction={sanction}")
    assert told[0][0] == 1


def test_retention_purge_is_recorded_and_a_retry_changes_nothing() -> None:
    """Nothing here is five years old: both runs remove nothing and both are recorded (§25.9)."""
    for _ in range(2):
        assert _work("app.jobs.evidence_jobs.purge_job")["cases"] == 0
    found = _run(_count_runs("retention.purge"))
    assert found >= 2


async def _count_runs(job_type: str) -> int:
    from sqlalchemy import func, select  # noqa: PLC0415

    from app.models.foundation import Job, JobStatus  # noqa: PLC0415

    async with open_session(DbContext.system(), job=True) as db:
        return int(await db.scalar(select(func.count()).select_from(Job).where(
            Job.type == job_type, Job.status == JobStatus.SUCCEEDED)) or 0)  # fmt: skip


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


@pytest.mark.parametrize(
    ("enqueue", "job", "timeout"),
    [
        (scheduler.enqueue_disputes_advance, dispute_jobs.advance_job, 300),
        (scheduler.enqueue_sanctions_expire, sanction_jobs.expire_job, 300),
        (scheduler.enqueue_retention_purge, evidence_jobs.purge_job, 600),
    ],
)
def test_the_scheduler_queues_it_with_its_limits(
    monkeypatch: pytest.MonkeyPatch, enqueue: Callable[[], None], job: Callable[..., Any],
    timeout: int,
) -> None:  # fmt: skip
    queued: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr("rq.Queue.enqueue", lambda _self, *args, **kw: queued.append((args, kw)))
    enqueue()
    [(args, kw)] = queued
    assert args == (job,)
    assert kw["job_timeout"] == timeout
    assert kw["retry"].max == 1
