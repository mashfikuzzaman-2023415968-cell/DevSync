"""Money jobs (spec §9.12.1, §14.11; D190): the nightly `ledger.verify`."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from app.core.clock import get_clock
from app.jobs.runs import run_recorded
from app.services import ledger_verify, money_notify


async def verify_ledger() -> dict[str, Any]:
    """Check the six invariants, record the run, raise one alert per problem."""
    result = await ledger_verify.verify(get_clock().now())
    return {"ok": result.ok, **result.counts}


async def notify_admins(dispute_id: str) -> dict[str, Any]:
    """Tell every active admin of one new dispute (D214)."""
    return {"told": await money_notify.tell_admins_of_dispute(uuid.UUID(dispute_id))}


def dispute_admins_job(dispute_id: str) -> dict[str, Any]:
    """RQ entry point for `dispute.notify_admins`."""
    return asyncio.run(run_recorded("dispute.notify_admins", lambda: notify_admins(dispute_id)))


def ledger_verify_job() -> dict[str, Any]:
    """RQ entry point (sync wrapper); the run is recorded in `jobs` (§11)."""
    return asyncio.run(run_recorded("ledger.verify", verify_ledger))


async def housekeeping() -> dict[str, Any]:
    """`admin.housekeeping` (D274): long-open disputes and a spike of automatic approvals."""
    from app.services import admin_alerts, data_export  # noqa: PLC0415

    now = get_clock().now()
    out = await admin_alerts.housekeeping(now)
    out["exports_deleted"] = await data_export.purge(now)
    return out


def housekeeping_job() -> dict[str, Any]:
    """RQ entry point for `admin.housekeeping` (2 min, 1 retry)."""
    return asyncio.run(run_recorded("admin.housekeeping", housekeeping))


async def failed_logins(user_id: str) -> dict[str, Any]:
    """`auth.failed_logins` (D274): an account was just locked after repeated failed sign-ins."""
    from app.services import admin_alerts  # noqa: PLC0415

    return {"new": await admin_alerts.failed_logins(uuid.UUID(user_id), get_clock().now())}


def failed_logins_job(user_id: str) -> dict[str, Any]:
    """RQ entry point for `auth.failed_logins`."""
    return asyncio.run(run_recorded("auth.failed_logins", lambda: failed_logins(user_id)))
