"""The report queue and its actions, for admins (spec §25.8, §25.3.5, §25.10; D388). Everyone but a
TOTP-verified admin gets 404; a report about the admin themselves is 404 to them too. Hiding a text
and issuing a sanction need a step-up."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query

from app.api.deps import acting, only_query, rate_limit
from app.api.v1.admin_users import EX_SUSPENSION
from app.core.fair_work_types import ReportTarget
from app.schemas.common import error_responses
from app.schemas.reports import AdminReport, AdminReportList, HideIn, ReportActionIn
from app.services import reports as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(rate_limit("admin"))])
Reader = Annotated[Ctx, Depends(acting("admin.report.read"))]
Actor = Annotated[Ctx, Depends(acting("admin.report.act"))]
ERRORS = error_responses(401, 403, 404, 409, 422, 429)
_R = "3f2a1b0c-9d8e-4f7a-8b6c-5d4e3f2a1b0c"
_U = "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f"
EX_ITEM = {"id": _R, "category": "HARASSMENT_OR_THREAT", "status": "UNDER_REVIEW",
           "target_type": "REVIEW", "target_user_name": "Arif Hossain", "urgent": True,
           "created_at": "2026-12-14T06:00:00Z"}  # fmt: skip
EX_DETAIL = {
    **EX_ITEM, "reporter_id": "9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c6b",
    "reporter_name": "Nadia Karim",
    "description": "The comment names my phone number and says people should call me at night.",
    "file_ids": [],
    "target": {"type": "REVIEW", "id": "8b7c6d5e-4f3a-4b2c-9d1e-0f9a8b7c6d5e", "user_id": _U,
               "user_name": "Arif Hossain", "text": "Call her on 017… any time after midnight.",
               "hidden": False, "project_id": None, "dispute_id": None, "can_hide": True},
    "projects": [], "open_flags": [], "action": None, "outcome_note": None, "handled_by": None,
    "handled_at": None, "can_act": True, "conflict": None, "misconduct_case_id": None,
}  # fmt: skip
OK: dict[int | str, dict[str, Any]] = {
    200: {"content": {"application/json": {"example": EX_DETAIL}}}
}
EX_HIDE: dict[str, Any] = {"report_id": _R, "reason_category": "PRIVATE_INFORMATION",
           "reason": "The comment publishes the client's phone number."}  # fmt: skip
HIDE_BODY = {"requestBody": {"content": {"application/json": {"example": EX_HIDE}}}}


@router.get("/reports", summary="The report queue", response_model=AdminReportList,
            responses={200: {"content": {"application/json": {"example": {
                "items": [EX_ITEM], "next_cursor": None}}}},
                       **error_responses(400, 401, 403, 404, 422, 429)},
            dependencies=[Depends(only_query("show", "cursor"))])  # fmt: skip
async def report_queue(
    ctx: Reader,
    show: Literal["OPEN", "HANDLED"] = "OPEN",
    cursor: Annotated[str | None, Query(max_length=300)] = None,
) -> AdminReportList:
    """Open reports with harassment and threats first, oldest first; or handled ones."""
    return await svc.queue(ctx, show=show, cursor=cursor)


@router.get("/reports/{report_id}", summary="A report", response_model=AdminReport,
            responses={**OK, **error_responses(401, 403, 404, 422, 429)})  # fmt: skip
async def report_detail(report_id: uuid.UUID, ctx: Reader) -> AdminReport:
    """The report, the reported item and the person's open integrity flags. Opening it moves it to
    "Under review"."""
    return await svc.detail(ctx, report_id)


@router.post("/reports/{report_id}/action", summary="Act on a report", response_model=AdminReport,
             responses={**OK, **ERRORS},
             openapi_extra={"requestBody": {"content": {"application/json": {"example": {
                 "action": "SANCTION", "note": "Threatening message confirmed in the thread.",
                 "sanction": {"kind": "SUSPENSION", **EX_SUSPENSION}}}}}})  # fmt: skip
async def act_on_report(report_id: uuid.UUID, body: ReportActionIn, ctx: Actor) -> AdminReport:
    """Hide the text, issue a sanction, open a misconduct case in your own name, or record that
    nothing is done. The reporter learns only whether action was taken."""
    return await svc.act(ctx, report_id, body)


@router.post("/reviews/{review_id}/hide-comment", summary="Hide a review's comment",
             response_model=AdminReport, responses={**OK, **ERRORS},
             openapi_extra=HIDE_BODY)  # fmt: skip
async def hide_review_comment(review_id: uuid.UUID, body: HideIn, ctx: Actor) -> AdminReport:
    """Only with the report about it. The stars stay; the text reads "Hidden by an administrator"
    with the rule it broke."""
    return await svc.hide(ctx, ReportTarget.REVIEW, review_id, body)


@router.post("/review-responses/{response_id}/hide", summary="Hide a response to a review",
             response_model=AdminReport, responses={**OK, **ERRORS},
             openapi_extra=HIDE_BODY)  # fmt: skip
async def hide_review_response(response_id: uuid.UUID, body: HideIn, ctx: Actor) -> AdminReport:
    """Only with the report about it."""
    return await svc.hide(ctx, ReportTarget.REVIEW_RESPONSE, response_id, body)
