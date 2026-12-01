"""Wallet endpoints (spec §10.2 Money; D183): your balance, your entries, simulated deposits."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response

from app.api.deps import acting, only_query
from app.schemas.common import Page, error_responses
from app.schemas.money import EX_WALLET, EX_WALLET_PAGE, DepositIn, Wallet, WalletLine
from app.services import wallet as svc
from app.services.context import Ctx

router = APIRouter(tags=["money"])

Reader = Annotated[Ctx, Depends(acting("wallet.read"))]
Depositor = Annotated[Ctx, Depends(acting("wallet.deposit"))]
IdempotencyKey = Annotated[
    uuid.UUID,
    Header(
        alias="Idempotency-Key",
        description="A UUID per intent; a repeat returns the stored response, the same key with "
        "another body is 409 (§10.1).",
    ),
]


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/wallet",
    summary="Your wallet",
    response_model=Wallet,
    responses=_ok(EX_WALLET, 401, 403, 404, 429),
)
async def get_wallet(ctx: Reader) -> Wallet:
    """Your simulated balance and whether you may add money (clients). Admins have no wallet."""
    return await svc.get_wallet(ctx)


@router.get(
    "/wallet/transactions",
    summary="Your wallet entries",
    response_model=Page[WalletLine],
    responses=_ok(EX_WALLET_PAGE, 400, 401, 403, 404, 422, 429),
    dependencies=[Depends(only_query("cursor", "limit"))],
)
async def list_transactions(
    ctx: Reader,
    cursor: Annotated[str | None, Query(min_length=1, max_length=300)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[WalletLine]:
    """Newest first; each entry with its project and milestone."""
    return await svc.list_transactions(ctx, cursor=cursor, limit=limit)


@router.post(
    "/wallet/deposit",
    summary="Add simulated money (clients)",
    status_code=201,
    response_model=Wallet,
    responses=_ok(EX_WALLET, 400, 401, 403, 404, 409, 422, 429, code=201),
)
async def deposit(
    body: DepositIn, ctx: Depositor, idempotency_key: IdempotencyKey, response: Response
) -> Wallet:
    """Simulated deposit: no real money moves. ৳100 to ৳10,00,000 at a time, 20 times a day."""
    status, wallet = await svc.deposit(ctx, body.amount_paisa, str(idempotency_key))
    response.status_code = status
    return wallet
