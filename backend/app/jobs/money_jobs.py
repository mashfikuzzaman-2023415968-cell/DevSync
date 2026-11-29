"""Money jobs (spec §9.12.1, §14.11; D190): the nightly `ledger.verify`."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import ledger_verify


async def verify_ledger() -> dict[str, Any]:
    """Check the six invariants, record the run, raise one alert per problem."""
    result = await ledger_verify.verify(get_clock().now())
    return {"ok": result.ok, **result.counts}


def ledger_verify_job() -> dict[str, Any]:
    """RQ entry point (sync wrapper); the run is recorded in `jobs` (§11)."""
    return asyncio.run(run_recorded("ledger.verify", verify_ledger))
