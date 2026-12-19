"""Run the waiting coding jobs here (test stack only: it has no worker; D330, D346)."""

from __future__ import annotations

import uuid
from typing import cast

from sqlalchemy import select

from app.core.clock import get_clock
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs.runs import run_recorded
from app.models.foundation import Job, JobStatus
from app.services import admin_challenges, coding, coding_similarity

WORK = {
    coding.JUDGE_JOB: coding.judge_attempt,
    coding.SIMILARITY_JOB: coding_similarity.check,
    admin_challenges.VERIFY_JOB: admin_challenges.verify,
}


async def _waiting() -> list[tuple[uuid.UUID, str, str]]:
    async with open_session(DbContext.system(), job=True) as db:
        rows = (await db.execute(
            select(Job.id, Job.type, Job.result_ref)
            .where(Job.type.in_(list(WORK)), Job.status == JobStatus.QUEUED)
            .order_by(Job.created_at)
        )).all()  # fmt: skip
    return [(i, kind, cast(str, ref)) for i, kind, ref in rows]


async def run_pending() -> dict[str, list[str]]:
    """Every queued coding job, oldest first, with the similarity checks judging adds → what each
    worked on."""
    done: dict[str, list[str]] = {name: [] for name in WORK}
    for _round in range(2):
        for job_id, job_type, ref in await _waiting():

            async def work(kind: str = job_type, subject: str = ref) -> bool:
                return await WORK[kind](uuid.UUID(subject), get_clock().now())

            await run_recorded(job_type, work, str(job_id))
            done[job_type].append(ref)
    return done
