"""Disputes (spec §10.2 Disputes; D189, D212): Phase 10 opens the hold; Phase 12 adds the rest."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import acting, rate_limit
from app.schemas.common import error_responses
from app.schemas.money import EX_DISPUTE, DisputeIn, DisputeOut
from app.services import disputes as svc
from app.services.context import Ctx

router = APIRouter(tags=["money"])

Opener = Annotated[Ctx, Depends(acting("dispute.open"))]
Reader = Annotated[Ctx, Depends(acting("dispute.read"))]


def _ok(*errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": EX_DISPUTE}}},
        **error_responses(*errors),
    }


@router.post(
    "/disputes",
    summary="Open a dispute",
    status_code=201,
    response_model=DisputeOut,
    responses=_ok(401, 403, 404, 409, 422, 429, code=201),
    dependencies=[Depends(rate_limit("dispute"))],
)
async def open_dispute(body: DisputeIn, ctx: Opener) -> DisputeOut:
    """The client disputes a milestone in review (its escrow freezes and it stops auto-approving);
    a member of the milestone's split objects to it. Five a day."""
    return await svc.open_dispute(ctx, body)


@router.get(
    "/disputes/{dispute_id}",
    summary="A dispute",
    response_model=DisputeOut,
    responses=_ok(401, 403, 404, 422, 429),
)
async def get_dispute(dispute_id: uuid.UUID, ctx: Reader) -> DisputeOut:
    """For its parties and admins."""
    return await svc.get_dispute(ctx, dispute_id)
