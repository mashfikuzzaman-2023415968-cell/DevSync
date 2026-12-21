"""`sanctions.expire` (spec §25.15, D393): restrictions and suspensions whose time is over, a
reminder a day before, and bans nobody can appeal any more."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import sanctions


async def expire() -> dict[str, Any]:
    """Safe to repeat: each step locks the person and reads the sanction again."""
    return dict(await sanctions.expire_due(get_clock().now()))


def expire_job() -> dict[str, Any]:
    """RQ entry point for `sanctions.expire` (5 min, 1 retry)."""
    return asyncio.run(run_recorded("sanctions.expire", expire))
