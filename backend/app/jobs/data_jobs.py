"""A user's data export (spec §14.12; D282): `export.user_data`."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import data_export


def export_job(job_id: str, user_id: str) -> dict[str, Any]:
    """RQ entry point; the row `POST /me/export` created is the one updated."""
    return asyncio.run(run_recorded(
        data_export.JOB_TYPE,
        lambda: data_export.build(uuid.UUID(user_id), uuid.UUID(job_id), get_clock().now()),
        job_id,
    ))  # fmt: skip
