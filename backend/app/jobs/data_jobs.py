"""A user's data export (spec §14.12; D282): `export.user_data`."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import admin_analytics, data_export


def export_job(job_id: str, user_id: str) -> dict[str, Any]:
    """RQ entry point; the row `POST /me/export` created is the one updated."""
    return asyncio.run(run_recorded(
        data_export.JOB_TYPE,
        lambda: data_export.build(uuid.UUID(user_id), uuid.UUID(job_id), get_clock().now()),
        job_id,
    ))  # fmt: skip


def simulate_job(job_id: str, run_id: str) -> dict[str, Any]:
    """RQ entry point for `analytics.simulate` (§19 E3)."""
    return asyncio.run(run_recorded(
        admin_analytics.JOB_TYPE, lambda: admin_analytics.run_simulation(uuid.UUID(run_id)), job_id
    ))  # fmt: skip
