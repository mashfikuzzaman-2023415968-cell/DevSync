"""Sanctions, their appeals and senior admins, for admins (spec §25.7, §25.10; D385, D386). Everyone
but a TOTP-verified admin gets 404. Every write needs a step-up, except taking an appeal."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import acting, rate_limit
from app.api.v1.admin_users import EX_SUSPENSION
from app.api.v1.sanctions import EX_SANCTION
from app.schemas.common import error_responses
from app.schemas.dispute_process import ClaimIn
from app.schemas.sanctions import (
    AdminUserSanctions,
    DirectSanctionIn,
    LiftIn,
    SanctionAppealDecisionIn,
    SanctionAppealQueue,
    SeniorIn,
)
from app.services import sanction_cases as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(rate_limit("admin"))])
Reader = Annotated[Ctx, Depends(acting("admin.user.read"))]
Issuer = Annotated[Ctx, Depends(acting("admin.user.suspend"))]
Lifter = Annotated[Ctx, Depends(acting("admin.user.restore"))]
Granter = Annotated[Ctx, Depends(acting("admin.admin.create"))]
Queue = Annotated[Ctx, Depends(acting("admin.dispute.read"))]
Reviewer = Annotated[Ctx, Depends(acting("admin.dispute.resolve"))]
ERRORS = error_responses(401, 403, 404, 409, 422, 429)
_U = "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f"
EX_USER = {
    "user_id": _U, "display_name": "Arif Hossain", "senior": False,
    "items": [{**EX_SANCTION, "factors": EX_SUSPENSION["factors"], "decided_by": "Nadia Karim",
               "can_lift": True, "can_claim_appeal": False, "can_decide_appeal": False,
               "appeal_conflict": None}],
    "findings": [], "policy_sections": [{"id": "10.4", "heading": "Proportionality"}],
    "max_days": 90, "can_issue": True, "can_ban": False, "can_change_senior": False,
    "cannot_reason": None,
}  # fmt: skip
EX_ISSUE = {"kind": "SUSPENSION", "scopes": [], "dispute_id": None, **EX_SUSPENSION}
EX_QUEUE = {"items": [{
    "id": "2b3c4d5e-6f70-4182-9394-a5b6c7d8e9f0", "sanction_id": EX_SANCTION["id"], "user_id": _U,
    "appellant": "Arif Hossain", "kind": "RESTRICTION", "status": "FILED", "reviewer": None,
    "conflict": None, "created_at": "2026-12-15T06:00:00Z",
}]}  # fmt: skip
EX_DECISION = {
    "result": "REVERSED", "replacement": None,
    "reason": "The comments were quotes, and the warning they followed was about another matter.",
}  # fmt: skip


def _json(example: object) -> dict[str, object]:
    return {"content": {"application/json": {"example": example}}}


def _body(example: object) -> dict[str, object]:
    return {"requestBody": _json(example)}


USER = {200: _json(EX_USER), **ERRORS}


@router.get("/users/{user_id}/sanctions", summary="A user's sanctions",
            response_model=AdminUserSanctions,
            responses={200: _json(EX_USER),
                       **error_responses(401, 403, 404, 422, 429)})  # fmt: skip
async def user_sanctions(user_id: uuid.UUID, ctx: Reader) -> AdminUserSanctions:
    """The history, and earlier decisions that found against the person: a guide for the next one,
    never a rule."""
    return await svc.for_admin(ctx, user_id)


@router.post("/users/{user_id}/sanctions", summary="Issue a sanction", status_code=201,
             response_model=AdminUserSanctions, responses={201: _json(EX_USER), **ERRORS},
             openapi_extra=_body(EX_ISSUE))  # fmt: skip
async def issue_sanction(
    user_id: uuid.UUID, body: DirectSanctionIn, ctx: Issuer
) -> AdminUserSanctions:
    """Step-up required; a ban needs a senior admin. With `dispute_id` it is a protective measure
    while that case is looked into: only its investigator can issue it, and the decision ends it."""
    return await svc.issue_direct(ctx, user_id, body)


@router.post("/sanctions/{sanction_id}/lift", summary="Lift a sanction",
             response_model=AdminUserSanctions, responses=USER,
             openapi_extra=_body({"reason": "They apologised and removed them."}))  # fmt: skip
async def lift_sanction(sanction_id: uuid.UUID, body: LiftIn, ctx: Lifter) -> AdminUserSanctions:
    """Step-up required; a ban needs a senior admin, and a final ban stays."""
    return await svc.lift(ctx, sanction_id, body.reason)


@router.post("/users/{user_id}/senior", summary="Make an admin senior, or not",
             response_model=AdminUserSanctions, responses=USER,
             openapi_extra=_body({"senior": True,
                                  "reason": "Reviews appeals from January."}))  # fmt: skip
async def change_senior(user_id: uuid.UUID, body: SeniorIn, ctx: Granter) -> AdminUserSanctions:
    """Step-up required; senior admins only. The last senior admin stays one."""
    return await svc.set_senior(ctx, user_id, senior=body.senior, reason=body.reason)


@router.get("/sanction-appeals", summary="Appeals of sanctions", response_model=SanctionAppealQueue,
            responses={200: _json(EX_QUEUE), **error_responses(401, 403, 404, 429)})  # fmt: skip
async def sanction_appeals(ctx: Queue) -> SanctionAppealQueue:
    """Those that aren't part of a dispute, still to be decided, the oldest first."""
    return await svc.queue(ctx)


@router.post("/sanction-appeals/{appeal_id}/claim", summary="Take an appeal of a sanction",
             response_model=AdminUserSanctions, responses=USER,
             openapi_extra=_body({"no_conflict": True}))  # fmt: skip
async def claim_sanction_appeal(
    appeal_id: uuid.UUID, body: ClaimIn, ctx: Reviewer
) -> AdminUserSanctions:
    """A senior admin who didn't issue it."""
    return await svc.for_admin(ctx, await svc.claim_appeal(ctx, appeal_id))


@router.post("/sanction-appeals/{appeal_id}/decision", summary="Decide an appeal of a sanction",
             response_model=AdminUserSanctions, responses=USER,
             openapi_extra=_body(EX_DECISION))  # fmt: skip
async def decide_sanction_appeal(
    appeal_id: uuid.UUID, body: SanctionAppealDecisionIn, ctx: Reviewer
) -> AdminUserSanctions:
    """Step-up required. The sanction stays, ends, or is replaced by a milder one; an appeal never
    makes it harder."""
    return await svc.decide_appeal(ctx, appeal_id, body)
