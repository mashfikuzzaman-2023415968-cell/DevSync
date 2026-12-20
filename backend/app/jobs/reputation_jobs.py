"""`reputation.recalculate_all` (spec §11: admin-triggered, 30 min timeout, no retries).

Recalculates every developer with a completed-project history in one SYSTEM transaction, so a
failure leaves the previous reputations untouched. Re-running with the same histories and settings
changes nothing (the engine's log is idempotent). In Phase 6 it is started by the stage-2 seed and
`make reputation-recalculate`; the admin endpoint and button come with the Phase 12 console
(DECISIONS D92). The run is recorded in `jobs`.

Phase 11 adds `reputation.update_project` (§11: 60 s, 3 retries; D232, D234): one completed
project's members, idempotent, under a per-project advisory lock, so two runs for one project
give one result and a run queued while another works (a contest filed meanwhile) waits for it
and then sees the new state.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import asdict
from typing import Any

from rq import Queue
from rq.job import Job as RqJob

from app.core.clock import get_clock
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs.queues import get_queue
from app.jobs.runs import run_recorded
from app.services import (
    contests,
    integrity,
    platform_settings,
    reputation_engine,
    reputation_update,
)

JOB_TYPE = "reputation.recalculate_all"
TIMEOUT_SECONDS = 30 * 60
RETRIES = 0


async def recalculate_everyone() -> dict[str, Any]:
    """One SYSTEM transaction over every developer with history."""
    async with open_session(DbContext.system(), job=True) as db:
        version, settings = await platform_settings.get_active(db)
        summary = await reputation_engine.recalculate_all(db, settings, version)
        await db.commit()
    out = asdict(summary)
    out["newcomer_review"] = str(summary.newcomer_review)
    return out


def recalculate_all() -> dict[str, Any]:
    """RQ entry point (sync wrapper); the run is recorded in `jobs` (§11)."""
    return asyncio.run(run_recorded(JOB_TYPE, recalculate_everyone))


def enqueue_recalculate_all(queue: Queue | None = None) -> RqJob:
    """Queue the job with the §11 limits: 30-minute timeout and no automatic retry (an admin
    re-runs it). Low priority: it never competes with formation or auth emails."""
    target = queue if queue is not None else get_queue("low")
    return target.enqueue(recalculate_all, job_timeout=TIMEOUT_SECONDS, result_ttl=86_400)


async def update_project(project_id: str) -> dict[str, Any]:
    """Score one completed project's members (D232)."""
    result = await reputation_update.update_project(uuid.UUID(project_id), get_clock().now())
    if result is None:
        return {"skipped": 1}
    return {"developers": result.developers, "log_rows_added": result.log_rows_added,
            "changed": len(result.changed)}  # fmt: skip


def update_project_job(project_id: str) -> dict[str, Any]:
    """RQ entry point for `reputation.update_project` (60 s, 3 retries, §11)."""
    return asyncio.run(
        run_recorded("reputation.update_project", lambda: update_project(project_id))
    )


async def scan_integrity() -> dict[str, Any]:
    """Every integrity rule, flags raised or refreshed, trust refreshed (D230)."""
    return dict(await integrity.scan(get_clock().now()))


def integrity_scan_job() -> dict[str, Any]:
    """RQ entry point for `integrity.scan` (§11: 10 min, 1 retry); nightly and after reviews."""
    return asyncio.run(run_recorded("integrity.scan", scan_integrity))


async def _dispatch() -> dict[str, Any]:
    return {"queued": int(await integrity.dispatch_if_due(get_clock().now()))}


def integrity_dispatch_job() -> dict[str, Any]:
    """Every minute: queue a scan when reviews arrived at least two minutes ago (D165, D230)."""
    return asyncio.run(_dispatch())


async def contest_admins(contest_id: str) -> dict[str, Any]:
    """Every active admin told of one contest, once (D263)."""
    return {"told": await contests.tell_admins_of_contest(uuid.UUID(contest_id))}


def contest_admins_job(contest_id: str) -> dict[str, Any]:
    """RQ entry point for `review.contest_admins` (2 minutes, one retry, like D214)."""
    return asyncio.run(run_recorded("review.contest_admins", lambda: contest_admins(contest_id)))


async def recalculate_developer(developer_id: str) -> dict[str, Any]:
    """One developer, from the active settings (D279)."""
    from app.services import reputation_engine  # noqa: PLC0415

    async with open_session(DbContext.system(), job=True) as db:
        version, settings = await platform_settings.get_active(db)
        outcome = await reputation_engine.recalculate(db, uuid.UUID(developer_id), settings,
                                                      version)  # fmt: skip
        await db.commit()
    return {"developer_id": developer_id, "recalculated": outcome is not None,
            "log_rows_added": outcome.log_rows_added if outcome else 0}  # fmt: skip


def recalculate_all_job(job_id: str) -> dict[str, Any]:
    """RQ entry point for the admin's "Recalculate everyone" (`reputation.recalculate_all`)."""
    return asyncio.run(run_recorded(JOB_TYPE, recalculate_everyone, job_id))


def recalculate_one_job(job_id: str, developer_id: str) -> dict[str, Any]:
    """RQ entry point for the admin's "Recalculate" on one developer."""
    work = lambda: recalculate_developer(developer_id)  # noqa: E731
    return asyncio.run(run_recorded("reputation.recalculate_one", work, job_id))
