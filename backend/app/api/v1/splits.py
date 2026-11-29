"""Contribution splits (spec §10.2 Splits; D187, D196)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.api.deps import acting, rate_limit
from app.schemas.common import error_responses
from app.schemas.money import EX_SPLIT, ObjectIn, SplitIn, SplitOut
from app.services import splits as svc
from app.services.context import Ctx

router = APIRouter(tags=["money"])

Reader = Annotated[Ctx, Depends(acting("payments.read"))]
Lead = Annotated[Ctx, Depends(acting("split.propose"))]
Member = Annotated[Ctx, Depends(acting("split.respond"))]
IfMatch = Annotated[
    int | None, Header(alias="If-Match", ge=0, le=2_147_483_647, description="Split version")
]


def _ok(*errors: int) -> dict[int | str, dict[str, object]]:
    return {
        200: {"content": {"application/json": {"example": EX_SPLIT}}},
        **error_responses(*errors),
    }


@router.get(
    "/milestones/{milestone_id}/split",
    summary="A milestone's split",
    response_model=SplitOut,
    responses=_ok(401, 403, 404, 422, 429),
)
async def get_split(milestone_id: uuid.UUID, ctx: Reader) -> SplitOut:
    """The proposal with the suggestion (from finished task hours) beside it, who agreed, the
    objection deadline and what you may do."""
    return await svc.get_split(ctx, milestone_id)


@router.post(
    "/milestones/{milestone_id}/split",
    summary="Propose a split (the lead)",
    response_model=SplitOut,
    responses=_ok(401, 403, 404, 409, 422, 429),
)
async def propose(
    milestone_id: uuid.UUID, body: SplitIn, ctx: Lead, if_match: IfMatch = None
) -> SplitOut:
    """Shares in basis points for exactly the split's members, adding up to 100.00 %. Members
    have 72 hours to object; silence is agreement. A new proposal sends If-Match."""
    return await svc.propose(ctx, milestone_id, body, if_match)


@router.post(
    "/splits/{split_id}/agree",
    summary="Agree to a split",
    response_model=SplitOut,
    responses=_ok(401, 403, 404, 409, 422, 429),
)
async def agree(split_id: uuid.UUID, ctx: Member, if_match: IfMatch = None) -> SplitOut:
    """Agree with the proposed shares."""
    return await svc.agree(ctx, split_id, if_match)


@router.post(
    "/splits/{split_id}/object",
    summary="Object to a split",
    response_model=SplitOut,
    responses=_ok(401, 403, 404, 409, 422, 429),
    dependencies=[Depends(rate_limit("dispute"))],
)
async def object_split(
    split_id: uuid.UUID, body: ObjectIn, ctx: Member, if_match: IfMatch = None
) -> SplitOut:
    """Object with a reason (20–1000 characters): the payment is held until an admin decides
    (Phase 12); the work and the review go on."""
    return await svc.object_split(ctx, split_id, body, if_match)
