"""`policy.notify` (§25.4.4): tells every active user about a published version."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from app.jobs.runs import run_recorded
from app.services import admin_policies


def notify_job(document_id: str) -> dict[str, Any]:
    """RQ entry point (10 minutes, one retry; idempotent per user and version)."""
    return asyncio.run(run_recorded(
        "policy.notify", lambda: admin_policies.notify_everyone(uuid.UUID(document_id))
    ))  # fmt: skip
