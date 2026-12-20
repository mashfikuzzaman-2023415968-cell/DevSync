"""The admin dashboard (spec §10.2 Admin, §13.5 screen 43; D280). Everyone but a TOTP-verified
admin gets 404 (§14.17)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import acting, rate_limit
from app.schemas.admin_dashboard import Dashboard
from app.schemas.common import error_responses
from app.services import admin_dashboard as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.dashboard.read"))]
EX_DASHBOARD = {
    "counts": {
        "clients": 12, "developers": 48, "admins": 2, "suspended": 1,
        "projects_open_for_bids": 4, "projects_active": 6, "projects_completed": 9,
        "open_disputes": 1, "open_flags": 2, "open_alerts": 0,
    },
    "workers": {"newcomers": 31, "experienced": 17, "threshold": 3},
    "fairness": {"days": 90, "teams": 8, "places": 21, "newcomer_places": 7,
                 "newcomer_share": 0.3333, "candidates": 40, "gini": 0.6125},
    "alerts": [],
    "as_of": "2026-12-05T06:00:00Z",
}  # fmt: skip


@router.get(
    "/dashboard",
    summary="The admin dashboard",
    response_model=Dashboard,
    responses={
        200: {"content": {"application/json": {"example": EX_DASHBOARD}}},
        **error_responses(401, 403, 404, 429),
    },
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_dashboard(ctx: Reader) -> Dashboard:
    """Counts, newcomers vs experienced developers, the last 90 days' fairness (newcomer share
    of team places, Gini of selection counts) and the newest open alerts."""
    return await svc.dashboard(ctx)
