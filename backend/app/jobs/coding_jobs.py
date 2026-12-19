"""Judging code (spec §11, §14.12; D312, D327). The only jobs that talk to Judge0."""

from __future__ import annotations

import asyncio
import uuid

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import admin_challenges


def verify_job(job_id: str, challenge_id: str) -> bool:
    """RQ entry point for `coding.verify` (30 s, 1 retry)."""
    return asyncio.run(run_recorded(
        admin_challenges.VERIFY_JOB,
        lambda: admin_challenges.verify(uuid.UUID(challenge_id), get_clock().now()), job_id,
    ))  # fmt: skip
