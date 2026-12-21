"""`disputes.advance` (spec §25.9, D393): everything in a case or a plan change that moves by the
clock: stages whose time has passed, decisions whose time to appeal has ended, questions and plan
changes nobody answered."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import dispute_decisions, dispute_stages, plan_changes


async def advance() -> dict[str, Any]:
    """Safe to repeat: every step locks its row and checks the state again."""
    now = get_clock().now()
    return {
        **await dispute_stages.advance_due(now),
        **await dispute_decisions.finish_due(now),
        "plan_changes_expired": await plan_changes.expire_due(now),
    }


def advance_job() -> dict[str, Any]:
    """RQ entry point for `disputes.advance` (5 min, 1 retry)."""
    return asyncio.run(run_recorded("disputes.advance", advance))
