"""`job.failed` platform alerts (D274): an RQ `on_failure` callback on every queued job. It alerts
only when the job has no retries left, so a retry that then succeeds raises nothing. The alert is
one per job name (`entity_type = "job"`, the name in the details), refreshed by later failures,
and never raises itself: a broken alert path must not hide the job's own failure."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.clock import get_clock
from app.core.logging import get_logger
from app.core.money_types import AlertSeverity
from app.db.context import DbContext
from app.db.session import open_session

log = get_logger(__name__)


async def _raise(name: str, error: str) -> bool:
    from app.services import admin_alerts, alerts  # noqa: PLC0415 - keep the worker import light

    now = get_clock().now()
    async with open_session(DbContext.system(), job=True) as db:
        _alert, created = await admin_alerts.raise_alert(
            db, type_="job.failed", severity=AlertSeverity.HIGH, entity_type=f"job:{name}"[:40],
            entity_id=None, message=f"The background job “{name}” failed after its retries.",
            details={"job": name, "error": error[:200]}, now=now,
        )  # fmt: skip
        await db.commit()
    if created:
        await alerts.tell_admins(1, now)
    return created


def alert_on_final_failure(job: Any, connection: Any, type_: Any, value: Any, tb: Any) -> None:
    """RQ `on_failure` callback (the signature RQ calls)."""
    try:
        if getattr(job, "retries_left", None):
            return
        name = str(getattr(job, "func_name", "") or "unknown").rsplit(".", 1)[-1]
        asyncio.run(_raise(name, f"{getattr(type_, '__name__', 'Error')}"))
    except Exception:
        log.warning("job_failed_alert_not_raised")
