"""Reporting a person or an item you can see, and your own reports (spec §25.8, §25.10; D388).
What you read about a report is its outcome in general terms; the reported person never learns
who reported."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import acting, rate_limit
from app.schemas.common import error_responses
from app.schemas.reports import MyReport, MyReports, ReportIn
from app.services import reports as svc
from app.services.context import Ctx

router = APIRouter(tags=["reports"])
Reporter = Annotated[Ctx, Depends(acting("report.create"))]
EX_REPORT = {
    "id": "3f2a1b0c-9d8e-4f7a-8b6c-5d4e3f2a1b0c", "target_type": "DISCUSSION_POST",
    "target_label": "A discussion post", "category": "HARASSMENT_OR_THREAT", "status": "RECEIVED",
    "created_at": "2026-12-14T06:00:00Z", "handled_at": None,
}  # fmt: skip
OK: dict[int | str, dict[str, Any]] = {
    201: {"content": {"application/json": {"example": EX_REPORT}}}
}


@router.post("/reports", summary="Report a person or an item", status_code=201,
             response_model=MyReport, responses={**OK, **error_responses(401, 403, 404, 422, 429)},
             openapi_extra={"requestBody": {"content": {"application/json": {"example": {
                 "target_type": "DISCUSSION_POST",
                 "target_id": "8b7c6d5e-4f3a-4b2c-9d1e-0f9a8b7c6d5e",
                 "category": "HARASSMENT_OR_THREAT",
                 "description": "This post threatens to publish my home address if I don't agree.",
                 "file_ids": []}}}}},
             dependencies=[Depends(rate_limit("report"))])  # fmt: skip
async def create_report(body: ReportIn, ctx: Reporter) -> MyReport:
    """Anything you can't see answers 404. Harassment and threats reach an admin first. A limit on
    opening cases stops reports too, except reports of harassment or threats."""
    return await svc.create(ctx, body)


@router.get("/me/reports", summary="Your reports", response_model=MyReports,
            responses={200: {"content": {"application/json": {"example": {"items": [EX_REPORT]}}}},
                       **error_responses(401, 403, 404, 429)})  # fmt: skip
async def my_reports(ctx: Reporter) -> MyReports:
    """Newest first, with what happened in general terms."""
    return await svc.mine(ctx)
