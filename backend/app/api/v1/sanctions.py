"""Your own sanctions and their appeals (spec §25.7, §25.10; D386). They stay open to a suspended
person: `core/restricted.py`."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import acting, rate_limit
from app.core.legal_text import LEGAL_BOUNDARY
from app.schemas.common import error_responses
from app.schemas.sanctions import MySanctions, SanctionAppealIn
from app.services import sanction_cases as svc
from app.services.context import Ctx

router = APIRouter(tags=["me"])
Self = Annotated[Ctx, Depends(acting("account.read"))]
ERRORS = error_responses(401, 403, 404, 409, 422, 429)
EX_SANCTION = {
    "id": "7c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f", "kind": "RESTRICTION", "scopes": ["MESSAGING"],
    "status": "ACTIVE", "protective": False,
    "reason": "Repeated insulting comments in the project discussion after a formal warning.",
    "policy_sections": [{"id": "8.1", "heading": "Conduct"}], "source": "DIRECT",
    "dispute_id": None, "starts_at": "2026-12-14T06:00:00Z", "ends_at": "2026-12-28T06:00:00Z",
    "final_at": None, "lifted_reason": None, "can_appeal": True,
    "appeal_until": "2026-12-21T06:00:00Z", "appeal_with_case": False, "appeal": None,
}  # fmt: skip
EX_MINE = {"restricted": False, "final": False, "items": [EX_SANCTION],
           "legal_boundary": LEGAL_BOUNDARY}  # fmt: skip
OK: dict[int | str, dict[str, Any]] = {200: {"content": {"application/json": {"example": EX_MINE}}}}


@router.get("/me/sanctions", summary="Your sanctions", response_model=MySanctions,
            responses={**OK, **error_responses(401, 403, 404, 429)})  # fmt: skip
async def my_sanctions(ctx: Self) -> MySanctions:
    """Warnings, limits, suspensions and bans of your account, newest first: what applies, why,
    until when, and whether you can appeal."""
    return await svc.mine(ctx)


@router.post("/me/sanctions/{sanction_id}/appeal", summary="Appeal a sanction",
             response_model=MySanctions, responses={**OK, **ERRORS},
             openapi_extra={"requestBody": {"content": {"application/json": {"example": {
                 "grounds": "The two comments were quotes from the client's own message, and I "
                            "removed them the same day."}}}}},
             dependencies=[Depends(rate_limit("appeal"))])  # fmt: skip
async def appeal_sanction(sanction_id: uuid.UUID, body: SanctionAppealIn, ctx: Self) -> MySanctions:
    """Once, within the appeal period. A senior admin who didn't issue it reviews it, and can only
    end it, soften it or leave it. One that belongs to a dispute's decision is appealed there."""
    return await svc.file_appeal(ctx, sanction_id, body)


@router.post("/me/sanctions/{sanction_id}/appeal/withdraw", summary="Withdraw an appeal of a "
             "sanction", response_model=MySanctions, responses={**OK, **ERRORS})  # fmt: skip
async def withdraw_sanction_appeal(sanction_id: uuid.UUID, ctx: Self) -> MySanctions:
    """Before anyone reviews it."""
    return await svc.withdraw_appeal(ctx, sanction_id)
