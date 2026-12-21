"""Integrity flags and review contests for admins (spec §10.2 Admin, §13.5 screen 47; D229, D235,
D269–D272). Everyone but a TOTP-verified admin gets 404 (§14.17). Confirming a flag and deciding
a contest lower someone's reputation, so both need a step-up (D270); dismissing restores weights
and doesn't. An admin the case is about gets 403."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.api.deps import acting, only_query, rate_limit
from app.schemas.admin_flags import (
    ConfirmIn,
    ContestDecideIn,
    ContestDetail,
    ContestList,
    DismissIn,
    FlagDecisionOut,
    FlagDetail,
    FlagList,
    FlagRuleName,
    FlagStatusName,
)
from app.schemas.common import error_responses
from app.services import admin_flags as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
FlagReader = Annotated[Ctx, Depends(acting("admin.flag.read"))]
FlagConfirmer = Annotated[Ctx, Depends(acting("admin.flag.confirm"))]
FlagDismisser = Annotated[Ctx, Depends(acting("admin.flag.dismiss"))]
ContestReader = Annotated[Ctx, Depends(acting("admin.contest.read"))]
ContestDecider = Annotated[Ctx, Depends(acting("admin.contest.decide"))]
ContestStatusName = Literal["OPEN", "UPHELD", "REJECTED"]

_F = "2c4e6a8b-0d1f-4a3c-8e5b-7d9f1a3c5e7b"
_U = "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f"
_C = "8d0f2b4c-6e8a-4b1d-9f3c-5e7a9b1d3f5a"
_R = "9e1a3c5d-7f9b-4c2e-8a4d-6f8b0c2e4a6c"
EX_FLAG = {
    "id": _F, "rule": "R1", "rule_label": "Repeat pairing",
    "status": "OPEN", "subjects": [{"id": _U, "kind": "USER", "name": "Rahim Uddin"}],
    "created_at": "2026-12-04T06:00:00Z", "last_seen_at": "2026-12-05T06:00:00Z",
}  # fmt: skip
EX_FLAG_DETAIL = {
    "flag": EX_FLAG, "details": {"projects": 3}, "reviews": [], "hidden_reviews": 0,
    "effect": [{"developer_id": _U, "name": "Arif Hossain",
                "before": {"reputation": "0.71"}, "after": {"reputation": "0.64"}}],
    "decided_by": None, "reason": None, "decided_at": None,
    "can_decide": True, "cannot_reason": None,
}  # fmt: skip
EX_DECISION = {"flag_id": _F, "status": "CONFIRMED", "projects_rerun": 2, "suspended": 0}
EX_CONTEST = {
    "id": _C, "review_id": _R, "project_title": "Inventory dashboard",
    "reviewer": "Rahim Uddin", "reviewee": "Arif Hossain", "status": "OPEN",
    "dispute_id": None, "dispute_status": None, "created_at": "2026-12-04T06:00:00Z",
}  # fmt: skip
EX_CONTEST_DETAIL: dict[str, object] = {
    "contest": EX_CONTEST, "review": None,
    "reason": "The delay was caused by the client's late answers.", "evidence_ids": [],
    "evidence_closes_at": None, "decision_reason": None, "decided_at": None,
    "can_decide": True, "cannot_reason": None,
}  # fmt: skip
EX_REASON = {"reason": "The three projects were separate tenders, won fairly."}


def _ok(example: object, *errors: int) -> dict[int | str, dict[str, object]]:
    return {
        200: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


def _body(example: object) -> dict[str, object]:
    return {"requestBody": {"content": {"application/json": {"example": example}}}}


@router.get(
    "/flags",
    summary="The integrity flag queue",
    response_model=FlagList,
    responses=_ok(
        {"items": [EX_FLAG], "open_by_rule": {"R1": 1}, "total": 1, "next_cursor": None},
        400,
        401,
        403,
        404,
        422,
        429,
    ),
    dependencies=[Depends(rate_limit("admin")), Depends(only_query("status", "rule", "cursor"))],
)
async def list_flags(
    ctx: FlagReader,
    status: Annotated[FlagStatusName | None, Query()] = None,
    rule: Annotated[FlagRuleName | None, Query()] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> FlagList:
    """Grouped by rule, oldest first; no `status` lists every status (the screen asks for OPEN
    first, D302). `open_by_rule` counts every open flag for the rule chips."""
    return await svc.list_flags(ctx, status=status, rule=rule, cursor=cursor)


@router.get(
    "/flags/{flag_id}",
    summary="An integrity flag",
    response_model=FlagDetail,
    responses=_ok(EX_FLAG_DETAIL, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_flag(flag_id: uuid.UUID, ctx: FlagReader) -> FlagDetail:
    """What was detected, the revealed reviews it concerns (hidden ones only as a count), and
    while it is open, everyone's reputation before and after confirming (nothing is written)."""
    return await svc.flag_detail(ctx, flag_id)


@router.post(
    "/flags/{flag_id}/confirm",
    summary="Confirm an integrity flag",
    response_model=FlagDecisionOut,
    responses=_ok(EX_DECISION, 401, 403, 404, 409, 422, 429),
    openapi_extra=_body({**EX_REASON, "suspension": None}),
    dependencies=[Depends(rate_limit("admin"))],
)
async def confirm_flag(flag_id: uuid.UUID, body: ConfirmIn, ctx: FlagConfirmer) -> FlagDecisionOut:
    """Step-up required. The flagged reviews stop counting and affected projects are re-run.
    `suspension` also suspends everyone the flag names; if any one can't be suspended (you, or
    the last admin) nothing is done."""
    return await svc.confirm(ctx, flag_id, body.reason, suspension=body.suspension)


@router.post(
    "/flags/{flag_id}/dismiss",
    summary="Dismiss an integrity flag",
    response_model=FlagDecisionOut,
    responses=_ok({**EX_DECISION, "status": "DISMISSED"}, 401, 403, 404, 409, 422, 429),
    openapi_extra=_body(EX_REASON),
    dependencies=[Depends(rate_limit("admin"))],
)
async def dismiss_flag(flag_id: uuid.UUID, body: DismissIn, ctx: FlagDismisser) -> FlagDecisionOut:
    """The reviews count in full again and affected projects are re-run."""
    return await svc.dismiss(ctx, flag_id, body.reason)


@router.get(
    "/contests",
    summary="The review contest queue",
    response_model=ContestList,
    responses=_ok(
        {"items": [EX_CONTEST], "total": 1, "next_cursor": None}, 400, 401, 403, 404, 422, 429
    ),
    dependencies=[Depends(rate_limit("admin")), Depends(only_query("status", "cursor"))],
)
async def list_contests(
    ctx: ContestReader,
    status: Annotated[ContestStatusName | None, Query()] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ContestList:
    """Oldest first, with the dispute that filed each one; no `status` lists every status."""
    return await svc.list_contests(ctx, status=status, cursor=cursor)


@router.get(
    "/contests/{contest_id}",
    summary="A review contest",
    response_model=ContestDetail,
    responses=_ok(EX_CONTEST_DETAIL, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_contest(contest_id: uuid.UUID, ctx: ContestReader) -> ContestDetail:
    """The contest, the review if it was revealed, and whether it can be decided now."""
    return await svc.contest_detail(ctx, contest_id)


@router.post(
    "/contests/{contest_id}/decide",
    summary="Decide a review contest",
    response_model=ContestDetail,
    responses=_ok(
        {**EX_CONTEST_DETAIL, "can_decide": False, "cannot_reason": "This contest was decided."},
        401,
        403,
        404,
        409,
        422,
        429,
    ),
    openapi_extra=_body({"outcome": "UPHELD", **EX_REASON}),
    dependencies=[Depends(rate_limit("admin"))],
)
async def decide_contest(
    contest_id: uuid.UUID, body: ContestDecideIn, ctx: ContestDecider
) -> ContestDetail:
    """Step-up required. UPHELD removes the review from every score; REJECTED keeps it. A
    contest whose dispute is still collecting evidence waits (409); the dispute is decided with
    it."""
    return await svc.decide_contest(ctx, contest_id, body.outcome, body.reason)
