"""Fairness analytics for admins (spec §13.5 screen 52, §19 E3; D280).

Real data for a date range (whole Asia/Dhaka days): the newcomer share of team places against
their share of the candidates, the Gini coefficient of selection counts, how many developers won
0, 1, 2 or 3+ places, and the cost of fairness of each run. "Run simulation" queues
`analytics.simulate` (10 minutes, no retry): §19 E3 on simulated jobs, DevSync against the
top-rated baseline, stored in `simulation_runs`.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import desc, insert, select, update

from app.algorithms.bpso import PsoParams, run_bpso
from app.algorithms.e3 import e3_compare
from app.algorithms.fitness import Problem
from app.core import task_queue
from app.core.authz import authorize
from app.core.clock import dhaka_day_start
from app.core.errors import DomainError, ErrorCode
from app.db.context import DbContext
from app.db.session import open_session
from app.models.content import SimulationRun
from app.models.foundation import Job, JobStatus
from app.schemas.admin_analytics import (
    Bucket,
    FairnessAnalytics,
    SimulationList,
    SimulationOut,
)
from app.services import platform_settings
from app.services.admin_dashboard import fairness_between
from app.services.context import Ctx

JOB_TYPE = "analytics.simulate"
MAX_DAYS = 366
COST_BUCKETS = ((0.0, "None"), (0.01, "Under 1 %"), (0.05, "1–5 %"), (0.10, "5–10 %"))


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _cost_buckets(costs: list[float]) -> list[Bucket]:
    counts = {label: 0 for _limit, label in COST_BUCKETS} | {"Over 10 %": 0}
    for c in costs:
        if c <= 0:
            counts["None"] += 1
        elif c < 0.01:  # noqa: PLR2004
            counts["Under 1 %"] += 1
        elif c < 0.05:  # noqa: PLR2004
            counts["1–5 %"] += 1
        elif c <= 0.10:  # noqa: PLR2004
            counts["5–10 %"] += 1
        else:
            counts["Over 10 %"] += 1
    return [Bucket(label=k, count=v) for k, v in counts.items()]


async def fairness(ctx: Ctx, date_from: date, date_to: date) -> FairnessAnalytics:
    """`GET /admin/analytics/fairness?from&to` (both days included, at most a year)."""
    authorize(ctx.principal, "admin.analytics.read")
    if date_to < date_from or (date_to - date_from).days >= MAX_DAYS:
        raise DomainError("Choose a range of one day to one year, the start first.",
                          code=ErrorCode.VALIDATION_ERROR, fields={"to": "Range"})  # fmt: skip
    days = (date_to - date_from).days + 1
    async with _system() as db:
        snap, counts, costs, baseline = await fairness_between(
            db, dhaka_day_start(date_from), dhaka_day_start(date_to + timedelta(days=1)), days
        )
    places = list(counts.values())
    selections = [
        Bucket(label="No place", count=sum(1 for n in places if n == 0)),
        Bucket(label="1 place", count=sum(1 for n in places if n == 1)),
        Bucket(label="2 places", count=sum(1 for n in places if n == 2)),  # noqa: PLR2004
        Bucket(label="3 or more", count=sum(1 for n in places if n >= 3)),  # noqa: PLR2004
    ]
    return FairnessAnalytics(date_from=date_from, date_to=date_to, snapshot=snap,
                             baseline_newcomer_share=baseline, selections=selections,
                             cost_of_fairness=_cost_buckets(costs))  # fmt: skip


async def simulate(ctx: Ctx, jobs: int, seed: int) -> SimulationOut:
    """`POST /admin/analytics/simulate`: create the job and the run row, queue the job."""
    authorize(ctx.principal, "admin.analytics.simulate")
    params = {"jobs": jobs, "seed": seed}
    async with _system() as db:
        job_id = await db.scalar(insert(Job).values(
            type=JOB_TYPE, status=JobStatus.QUEUED, progress=0, requested_by=ctx.uid
        ).returning(Job.id))  # fmt: skip
        run = SimulationRun(job_id=job_id, requested_by=ctx.uid, params=params)
        db.add(run)
        await db.flush()
        out = _out(run)
        await db.commit()
    task_queue.enqueue(JOB_TYPE, str(job_id), str(out.id))
    return out


def _out(r: SimulationRun) -> SimulationOut:
    return SimulationOut(id=r.id, job_id=r.job_id, params=dict(r.params),
                         result=dict(r.result) if r.result else None,
                         created_at=r.created_at)  # fmt: skip


async def simulations(ctx: Ctx) -> SimulationList:
    """`GET /admin/analytics/simulations`: the latest 10, newest first."""
    authorize(ctx.principal, "admin.analytics.read")
    async with _system() as db:
        q = select(SimulationRun).order_by(desc(SimulationRun.created_at)).limit(10)
        rows = list(await db.scalars(q))
        return SimulationList(items=[_out(r) for r in rows])


async def run_simulation(run_id: uuid.UUID) -> dict[str, Any]:
    """The job: E3 with the active PSO settings; the result is stored on the run."""
    async with _system() as db:
        run = await db.get(SimulationRun, run_id)
        if run is None:
            return {"missing": True}
        jobs, seed = int(run.params["jobs"]), int(run.params["seed"])
        _version, settings = await platform_settings.get_active(db)
    pso = settings.pso
    params = PsoParams(
        particles=pso.particles, max_iter=pso.max_iter, z1=float(pso.z1), z2=float(pso.z2),
        inertia=float(pso.inertia), v_max=float(pso.v_max),
        bounds=(float(pso.bounds[0]), float(pso.bounds[1])),
        early_stop_iters=pso.early_stop_iters,
    )  # fmt: skip

    def solve(problem: Problem) -> tuple[tuple[int, ...], float]:
        r = run_bpso(problem, params, seed)
        return r.team, r.fitness

    result = asdict(e3_compare(seed, jobs, solve))
    async with _system() as db:
        await db.execute(update(SimulationRun).where(SimulationRun.id == run_id)
                         .values(result=result))  # fmt: skip
        await db.commit()
    return {"jobs": jobs}
