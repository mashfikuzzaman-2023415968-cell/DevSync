"""Fairness analytics for admins (spec §10.2 Admin, §13.5 screen 52; D280). Everyone but a
TOTP-verified admin gets 404 (§14.17)."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import acting, only_query, rate_limit
from app.schemas.admin_analytics import (
    FairnessAnalytics,
    SimulateIn,
    SimulationList,
    SimulationOut,
)
from app.schemas.common import error_responses
from app.services import admin_analytics as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.analytics.read"))]
Simulator = Annotated[Ctx, Depends(acting("admin.analytics.simulate"))]
_S = {"days": 31, "teams": 8, "places": 21, "newcomer_places": 7, "newcomer_share": 0.3333,
      "candidates": 40, "gini": 0.6125}  # fmt: skip
EX_FAIRNESS = {
    "date_from": "2026-11-01", "date_to": "2026-12-01", "snapshot": _S,
    "baseline_newcomer_share": 0.3, "selections": [{"label": "No place", "count": 24}],
    "cost_of_fairness": [{"label": "None", "count": 5}],
}  # fmt: skip
EX_SIM = {"id": "1f3a5c7e-9b1d-4f3a-8c5e-7a9b1d3f5a7c", "job_id": None,
          "params": {"jobs": 300, "seed": 2026}, "result": None,
          "created_at": "2026-12-06T06:00:00Z"}  # fmt: skip


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/analytics/fairness",
    summary="Fairness from real teams",
    response_model=FairnessAnalytics,
    responses=_ok(EX_FAIRNESS, 400, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin")), Depends(only_query("from", "to"))],
)
async def get_fairness(
    ctx: Reader,
    date_from: Annotated[date, Query(alias="from", description="A day in Asia/Dhaka")],
    date_to: Annotated[date, Query(alias="to", description="A day in Asia/Dhaka (included)")],
) -> FairnessAnalytics:
    """Teams formed in the range (at most a year): newcomer share against the candidates',
    Gini of selections, places per developer, cost of fairness per run."""
    return await svc.fairness(ctx, date_from, date_to)


@router.post(
    "/analytics/simulate",
    summary="Run the fairness simulation (E3)",
    status_code=202,
    response_model=SimulationOut,
    responses=_ok(EX_SIM, 401, 403, 404, 422, 429, code=202),
    dependencies=[Depends(rate_limit("admin"))],
)
async def simulate(body: SimulateIn, ctx: Simulator) -> SimulationOut:
    """DevSync against top-rated on 50–500 simulated jobs, in the background (up to 10
    minutes); the result appears in the simulations list."""
    return await svc.simulate(ctx, body.jobs, body.seed)


@router.get(
    "/analytics/simulations",
    summary="Fairness simulations",
    response_model=SimulationList,
    responses=_ok({"items": [EX_SIM]}, 401, 403, 404, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def list_simulations(ctx: Reader) -> SimulationList:
    """The latest 10, newest first; a run without a result is still going (or failed)."""
    return await svc.simulations(ctx)
