"""Earnings and reviews waiting (spec §10.2 Money; D191, D193): a developer's earnings and their
CSV, and a client's milestones awaiting approval."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.api.deps import acting, only_query
from app.schemas.common import error_responses
from app.schemas.money import EX_AWAITING, EX_EARNINGS, AwaitingApproval, Earnings
from app.services import earnings as svc
from app.services.context import Ctx

router = APIRouter(tags=["money"])

Earner = Annotated[Ctx, Depends(acting("earnings.read"))]
Reviewer = Annotated[Ctx, Depends(acting("milestone.review"))]
FILTERS = ("project_id", "from", "to")


def _filters(
    project_id: uuid.UUID | None, date_from: date | None, date_to: date | None
) -> svc.Filters:
    return svc.Filters(project_id=project_id, date_from=date_from, date_to=date_to)


ProjectFilter = Annotated[uuid.UUID | None, Query(description="Only this project")]
FromFilter = Annotated[
    date | None, Query(alias="from", description="From this day (Asia/Dhaka), inclusive")
]
ToFilter = Annotated[
    date | None, Query(alias="to", description="Up to this day (Asia/Dhaka), inclusive")
]


@router.get(
    "/me/earnings",
    summary="Your earnings (developers)",
    response_model=Earnings,
    responses={
        200: {"content": {"application/json": {"example": EX_EARNINGS}}},
        **error_responses(400, 401, 403, 404, 422, 429),
    },
    dependencies=[Depends(only_query(*FILTERS, "cursor", "limit"))],
)
async def get_earnings(
    ctx: Earner,
    *,
    project_id: ProjectFilter = None,
    date_from: FromFilter = None,
    date_to: ToFilter = None,
    cursor: Annotated[str | None, Query(min_length=1, max_length=300)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Earnings:
    """Available (your wallet), pending (an estimate from funded milestones), this month's total
    and your payments, newest first. You only ever see your own amounts."""
    return await svc.earnings(
        ctx, _filters(project_id, date_from, date_to), cursor=cursor, limit=limit
    )


@router.get(
    "/me/earnings.csv",
    summary="Your earnings as CSV (developers)",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/csv": {"schema": {"type": "string"}}}},
        **error_responses(400, 401, 403, 404, 422, 429),
    },
    dependencies=[Depends(only_query(*FILTERS))],
)
async def get_earnings_csv(
    ctx: Earner,
    project_id: ProjectFilter = None,
    date_from: FromFilter = None,
    date_to: ToFilter = None,
) -> StreamingResponse:
    """The same history, one row per payment and per reward; spreadsheet-safe text."""
    lines = await svc.earnings_csv(ctx, _filters(project_id, date_from, date_to))
    return StreamingResponse(
        lines,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="devsync-earnings.csv"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/me/awaiting-approval",
    summary="Your milestones awaiting approval (clients)",
    response_model=AwaitingApproval,
    responses={
        200: {"content": {"application/json": {"example": EX_AWAITING}}},
        **error_responses(400, 401, 403, 404, 429),
    },
    dependencies=[Depends(only_query())],
)
async def get_awaiting(ctx: Reviewer) -> AwaitingApproval:
    """Submitted milestones on your projects, soonest automatic approval first, with the server
    time for the countdowns."""
    return await svc.awaiting_approval(ctx)
