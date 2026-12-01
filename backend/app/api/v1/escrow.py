"""Escrow and the payments overview (spec §10.2 Money; D184, D191, D199)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.api.deps import acting
from app.schemas.common import error_responses
from app.schemas.money import (
    EX_ESCROW,
    EX_PAYMENTS,
    EscrowOut,
    FundIn,
    PaymentsForClient,
    PaymentsForMember,
)
from app.services import escrow as escrow_svc
from app.services import payments as payments_svc
from app.services.context import Ctx

router = APIRouter(tags=["money"])

Funder = Annotated[Ctx, Depends(acting("escrow.fund"))]
Reader = Annotated[Ctx, Depends(acting("payments.read"))]
IdempotencyKey = Annotated[
    uuid.UUID,
    Header(alias="Idempotency-Key", description="A UUID per intent; a repeat returns the stored "
           "response, the same key with another body is 409 (§10.1)."),
]  # fmt: skip


def _ok(example: object, *errors: int) -> dict[int | str, dict[str, object]]:
    return {
        200: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.post(
    "/milestones/{milestone_id}/escrow/fund",
    summary="Fund a milestone's escrow (client)",
    response_model=EscrowOut,
    responses=_ok(EX_ESCROW, 400, 401, 403, 404, 409, 422, 429),
)
async def fund(
    milestone_id: uuid.UUID, body: FundIn, ctx: Funder, idempotency_key: IdempotencyKey
) -> EscrowOut:
    """Pay the milestone's gross amount from your wallet: the platform fee (5 %) and the rest held
    in escrow for the team. Send the amount the dialog showed; it is refused if it changed."""
    return await escrow_svc.fund_milestone(
        ctx, milestone_id, body.expected_gross_paisa, str(idempotency_key)
    )


@router.get(
    "/projects/{project_id}/payments",
    summary="The project's payments",
    response_model=PaymentsForClient | PaymentsForMember,
    responses=_ok(EX_PAYMENTS, 401, 403, 404, 422, 429),
)
async def payments(project_id: uuid.UUID, ctx: Reader) -> PaymentsForClient | PaymentsForMember:
    """Every milestone's escrow and stage, the bonus pool and (for the client) the wallet and, while
    the project waits to start, what starting will charge. Members see the same amounts without
    the wallet (D181)."""
    return await payments_svc.overview(ctx, project_id)
