"""Queue a job a user asked for (spec §11): its `jobs` row first, so the caller can follow it
through `GET /jobs/{id}`, then the task. `ref` names what the job works on."""

from __future__ import annotations

import uuid

from sqlalchemy import insert

from app.core import task_queue
from app.db.context import DbContext
from app.db.session import open_session
from app.models.foundation import Job, JobStatus


async def queue(job_type: str, requested_by: uuid.UUID | None, ref: uuid.UUID) -> uuid.UUID:
    """Committed before it is queued: the worker must find the row. The task gets (job id, ref)."""
    async with open_session(DbContext.system(), job=True) as db:
        job_id = await db.scalar(
            insert(Job)
            .values(type=job_type, status=JobStatus.QUEUED, progress=0,
                    requested_by=requested_by, result_ref=str(ref))
            .returning(Job.id)
        )  # fmt: skip
        await db.commit()
    task_queue.enqueue(job_type, str(job_id), str(ref))
    return uuid.UUID(str(job_id))
