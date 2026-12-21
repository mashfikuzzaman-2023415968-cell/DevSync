"""`disputes.advance` (spec §25.9, D393): everything in a case or a plan change that moves by the
clock. For now: plan changes nobody answered in time."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import plan_changes


async def advance() -> dict[str, Any]:
    """Safe to repeat: every step locks its row and checks the state again."""
    return {"plan_changes_expired": await plan_changes.expire_due(get_clock().now())}


def advance_job() -> dict[str, Any]:
    """RQ entry point for `disputes.advance` (5 min, 1 retry)."""
    return asyncio.run(run_recorded("disputes.advance", advance))
