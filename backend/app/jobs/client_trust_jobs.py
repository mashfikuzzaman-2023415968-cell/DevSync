"""`client_trust.refresh` and the nightly `client_trust.refresh_all` (§25.3.3, D393). Both
recompute from the records, so a repeat changes nothing."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import client_trust


async def refresh(project_id: str) -> dict[str, Any]:
    done = await client_trust.refresh_project(uuid.UUID(project_id), get_clock().now())
    return {"clients": int(done)}


async def refresh_all() -> dict[str, Any]:
    return {"clients": await client_trust.refresh_all(get_clock().now())}


def refresh_job(project_id: str) -> dict[str, Any]:
    """RQ entry point: one project's client (60 s, 3 retries)."""
    return asyncio.run(run_recorded(client_trust.JOB_TYPE, lambda: refresh(project_id)))


def refresh_all_job() -> dict[str, Any]:
    """RQ entry point: every client, nightly (10 min, 1 retry)."""
    return asyncio.run(run_recorded("client_trust.refresh_all", refresh_all))
