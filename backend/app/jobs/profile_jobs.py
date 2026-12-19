"""Phase 3 maintenance jobs (spec §11, §14.9): orphan uploads and expired skill-test attempts."""

from __future__ import annotations

import asyncio

from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs.runs import run_recorded
from app.services import coding, coding_sessions, files, role_assessments, skill_tests

log = get_logger(__name__)


async def purge_uploads() -> dict[str, int]:
    """Delete removed and never-attached files (rows and bytes)."""
    async with open_session(DbContext.system(), job=True) as db:
        counts = await files.purge_orphans(db, files.storage_for(get_settings()), get_clock().now())
    log.info("uploads_purged", **counts)
    return counts


async def score_expired() -> int:
    """Score attempts whose time ran out without a submit: practice tests at the deadline, role
    assessments 5 s after it (role assessment spec §6.3). Coding attempts whose worker died end
    too (D339)."""
    async with open_session(DbContext.system(), job=True) as db:
        now = get_clock().now()
        practice = await skill_tests.score_expired_attempts(db, now)
        role = await role_assessments.score_expired(db, now)
        stuck = await coding.end_stuck(db, now)
    expired = await coding_sessions.close_expired(now)
    log.info(
        "attempts_expired",
        scored=practice,
        role_scored=role,
        coding_stuck=stuck,
        coding_expired=expired,
    )
    return practice + role


def uploads_cleanup() -> dict[str, int]:
    """RQ entry point (sync wrapper); the run is recorded in `jobs` (§11)."""
    return asyncio.run(run_recorded("uploads.cleanup", purge_uploads))


def attempts_expire() -> int:
    """RQ entry point (sync wrapper); the run is recorded in `jobs` (§11)."""
    return asyncio.run(run_recorded("attempts.expire", score_expired))
