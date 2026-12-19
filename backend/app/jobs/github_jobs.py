"""Syncing GitHub evidence (spec §11 `github.sync`; D319). The only job that talks to GitHub."""

from __future__ import annotations

import asyncio
import uuid

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import github_sync, job_records


def sync_job(job_id: str, project_id: str) -> str:
    """RQ entry point for `github.sync` (120 s, 3 retries). Syncing twice gives the same rows."""
    return asyncio.run(run_recorded(
        github_sync.SYNC_JOB,
        lambda: github_sync.sync_project(uuid.UUID(project_id), get_clock().now()), job_id,
    ))  # fmt: skip


def sync_due_job() -> int:
    """Every 6 hours: one `github.sync` per project with a repository whose work is going on."""
    return asyncio.run(_queue_due())


async def _queue_due() -> int:
    projects = await github_sync.due(get_clock().now())
    for project_id in projects:
        await job_records.queue(github_sync.SYNC_JOB, None, project_id)
    return len(projects)
