"""Reputation tools for admins (spec §9.1, §11, §13.5 screen 50; D92, D279).

A developer's breakdown with the paper's terms (ω, X, X_m, C, β, μ, T, P with their [PCS]
equations), the latest 50 logged changes with their reasons, and recalculation: one developer or
everyone, with a step-up. The route creates the `jobs` row (QUEUED, `requested_by` the admin)
before queueing, so the admin sees it at once; the worker updates that row. A second "everyone"
while one is queued or running is 409.
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, insert, select

from app.core import task_queue
from app.core.authz import authorize
from app.core.errors import InvalidStateTransition, NotFoundError
from app.db.context import DbContext
from app.db.session import open_session
from app.models.foundation import Job, JobStatus
from app.models.identity import User, UserRole
from app.models.reputation import ReputationHistory, ReputationLog
from app.schemas.admin_reputation import AdminReputation, JobQueued, LoggedChange, PaperTerm
from app.services import reputation
from app.services.context import Ctx, require_step_up

LOG_LIMIT = 50
BUSY_WINDOW = timedelta(hours=1)
TERMS = (
    ("omega", "ω", "Expertise (domain diversity)", "Eq. 1"),
    ("x", "X", "Communication", "Eq. 2"),
    ("xm", "X_m", "Teamwork capacity", "Eq. 3"),
    ("c", "C", "Competency", "Eq. 4"),
    ("beta", "β", "Quality (internal and external reviews)", "Eq. 5–9"),
    ("mu", "μ", "Client re-employment diversity", "Eq. 10"),
    ("t", "T", "Punctuality", "Eq. 11"),
    ("p", "P", "Performance", "Eq. 12"),
)
ALL_JOB = "reputation.recalculate_all"
ONE_JOB = "reputation.recalculate_one"


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


async def view(ctx: Ctx, user_id: uuid.UUID) -> AdminReputation:
    """`GET /admin/reputation/{user_id}`: a developer's breakdown and change log."""
    authorize(ctx.principal, "admin.reputation.read")
    async with _system() as db:
        user = await db.get(User, user_id)
        if user is None or user.role != UserRole.DEVELOPER:
            raise NotFoundError
        try:
            rep = await reputation.developer_reputation(
                dataclasses.replace(ctx, db=db), user_id, production=True
            )
        except NotFoundError:  # no public profile (e.g. suspended): the log still shows
            rep = None
        values: dict[str, Any] = {}
        if rep is not None:
            values = {**rep.parameters.model_dump(), "c": rep.competency, "p": rep.performance}
        rows = (await db.execute(
            select(ReputationLog, ReputationHistory.project_label)
            .join(ReputationHistory, ReputationHistory.id == ReputationLog.history_id)
            .where(ReputationLog.developer_id == user_id)
            .order_by(ReputationLog.created_at.desc()).limit(LOG_LIMIT))).all()  # fmt: skip
        log = []
        for row, label in rows:
            change = reputation._change(row)
            if change is not None:
                log.append(LoggedChange(at=row.created_at, project_label=label, change=change))
        return AdminReputation(
            developer_id=user_id, name=user.display_name, reputation=rep,
            terms=[PaperTerm(parameter=k, symbol=s, name=n, equations=e, value=values.get(k))
                   for k, s, n, e in TERMS],
            log=log,
        )  # fmt: skip


async def recalculate(ctx: Ctx, user_id: uuid.UUID | None) -> JobQueued:
    """`POST /admin/reputation/recalculate` (step-up): one developer, or everyone."""
    authorize(ctx.principal, "admin.reputation.recalculate")
    require_step_up(ctx)
    job_type = ONE_JOB if user_id else ALL_JOB
    async with _system() as db:
        if user_id is not None:
            user = await db.get(User, user_id)
            if user is None or user.role != UserRole.DEVELOPER:
                raise NotFoundError
        else:
            # A queued or running one from the last hour (its limit is 30 minutes): an older
            # one belongs to a worker that died and must not block the button forever.
            busy = int(await db.scalar(select(func.count()).select_from(Job).where(
                Job.type == ALL_JOB, Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
                Job.created_at > ctx.now - BUSY_WINDOW)) or 0)  # fmt: skip
            if busy:
                raise InvalidStateTransition(
                    "RUNNING", [], "A recalculation of everyone is already queued or running."
                )
        job_id = await db.scalar(
            insert(Job).values(type=job_type, status=JobStatus.QUEUED, progress=0,
                               requested_by=ctx.uid).returning(Job.id)
        )  # fmt: skip
        await db.commit()
    args = (str(job_id), str(user_id)) if user_id else (str(job_id),)
    task_queue.enqueue(job_type, *args)
    return JobQueued(job_id=job_id, type=job_type, status="QUEUED")
