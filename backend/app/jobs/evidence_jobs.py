"""Evidence jobs (spec §25.9, D389, D393): `retention.purge` nightly, `case.export` on request."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import case_export, retention


async def purge() -> dict[str, Any]:
    """Safe to repeat: a purged row is never selected again."""
    return dict(await retention.purge(get_clock().now()))


def purge_job() -> dict[str, Any]:
    """RQ entry point for `retention.purge` (10 min, 1 retry)."""
    return asyncio.run(run_recorded("retention.purge", purge))


def export_job(job_id: str, export_id: str) -> dict[str, Any]:
    """RQ entry point for `case.export`; the row `POST /admin/disputes/{id}/export` made."""
    return asyncio.run(run_recorded(
        case_export.JOB_TYPE,
        lambda: case_export.build(uuid.UUID(job_id), uuid.UUID(export_id), get_clock().now()),
        job_id,
    ))  # fmt: skip
