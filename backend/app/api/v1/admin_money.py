"""Reputation tools and payments for admins (spec §10.2 Admin, §13.5 screens 50 and 51; D92,
D190, D279). Everyone but a TOTP-verified admin gets 404 (§14.17). Recalculating needs a step-up.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import acting, only_query, rate_limit
from app.schemas.admin_payments import (
    AdminWallet,
    LedgerPage,
    LedgerTxnDetail,
    PaymentsSummary,
    VerifyQueued,
    VerifyRun,
)
from app.schemas.admin_reputation import AdminReputation, JobQueued, RecalculateIn
from app.schemas.common import error_responses
from app.services import admin_payments as pay
from app.services import admin_reputation as rep
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
RepReader = Annotated[Ctx, Depends(acting("admin.reputation.read"))]
Recalculator = Annotated[Ctx, Depends(acting("admin.reputation.recalculate"))]
PayReader = Annotated[Ctx, Depends(acting("admin.payments.read"))]
Verifier = Annotated[Ctx, Depends(acting("admin.payments.verify"))]
KindName = Annotated[
    str | None,
    Query(pattern="^(DEPOSIT|ESCROW_FUND|RELEASE|REWARD|REFUND|DISPUTE_PARTIAL|BONUS_FUND|"
                  "BONUS_RETURN)$"),
]  # fmt: skip


ADMIN_RATE = [Depends(rate_limit("admin"))]


def _r(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


_D = "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f"
_T = "7d9f1b3c-5e7a-4b9d-8f1c-3e5a7b9d1f3a"
EX_REP = {
    "developer_id": _D,
    "name": "Arif Hossain",
    "reputation": None,
    "terms": [
        {
            "parameter": "beta",
            "symbol": "β",
            "name": "Quality (internal and external reviews)",
            "equations": "Eq. 5–9",
            "value": "0.812",
        }
    ],
    "log": [],
}
EX_JOB = {"job_id": _T, "type": "reputation.recalculate_one", "status": "QUEUED"}
EX_VERIFY = {
    "at": "2026-12-06T21:30:00Z",
    "ok": True,
    "counts": {"transactions": 412},
    "mismatches": 0,
}
EX_SUMMARY = {
    "balances": {
        "USER": 1200000,
        "ESCROW": 2280000,
        "BONUS": 0,
        "PLATFORM": 120000,
        "EXTERNAL": -3600000,
    },
    "by_kind": [{"kind": "DEPOSIT", "transactions": 3, "volume_paisa": 3600000}],
    "latest_verify": EX_VERIFY,
}
EX_TXN = {
    "id": _T,
    "kind": "DEPOSIT",
    "reference_type": "user",
    "reference_id": _D,
    "note": "Deposit",
    "at": "2026-12-06T06:00:00Z",
    "volume_paisa": 123400,
}
EX_DETAIL = {
    "transaction": EX_TXN,
    "balanced": True,
    "entries": [
        {
            "account_type": "EXTERNAL",
            "label": "Outside DevSync (deposits)",
            "user_id": None,
            "project_id": None,
            "milestone_id": None,
            "amount_paisa": -123400,
        },
        {
            "account_type": "USER",
            "label": "Wallet of Rahim Uddin",
            "user_id": _D,
            "project_id": None,
            "milestone_id": None,
            "amount_paisa": 123400,
        },
    ],
}
EX_WALLET = {
    "user_id": _D,
    "name": "Rahim Uddin",
    "balance_paisa": 123400,
    "lines": [
        {
            "transaction_id": _T,
            "kind": "DEPOSIT",
            "note": "Deposit",
            "at": "2026-12-06T06:00:00Z",
            "amount_paisa": 123400,
        }
    ],
}


@router.get("/reputation/{user_id:uuid}", summary="A developer's reputation breakdown",
            response_model=AdminReputation, responses=_r(EX_REP, 401, 403, 404, 422, 429),
            dependencies=ADMIN_RATE)  # fmt: skip
async def get_reputation(user_id: uuid.UUID, ctx: RepReader) -> AdminReputation:
    """The parameters with the paper's terms and equations, and the latest 50 changes."""
    return await rep.view(ctx, user_id)


@router.post("/reputation/recalculate", summary="Recalculate reputation", status_code=202,
             response_model=JobQueued, responses=_r(EX_JOB, 401, 403, 404, 409, 422, 429, code=202),
             dependencies=[Depends(rate_limit("admin"))])  # fmt: skip
async def recalculate(body: RecalculateIn, ctx: Recalculator) -> JobQueued:
    """Step-up required. One developer (`user_id`) or everyone (no body field); a second
    "everyone" while one is queued or running is 409. Follow the job at `/jobs/{id}`."""
    return await rep.recalculate(ctx, body.user_id)


@router.get("/payments/summary", summary="Money totals", response_model=PaymentsSummary,
            responses=_r(EX_SUMMARY, 401, 403, 404, 429), dependencies=ADMIN_RATE)  # fmt: skip
async def payments_summary(ctx: PayReader) -> PaymentsSummary:
    """Balances by account type (they sum to zero), totals by kind, the latest ledger check."""
    return await pay.summary(ctx)


@router.get(
    "/ledger/transactions", summary="Search the ledger", response_model=LedgerPage,
    responses=_r({"items": [EX_TXN], "next_cursor": None}, 400, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin")),
                  Depends(only_query("kind", "reference_id", "user_id", "from", "to", "cursor"))],
)  # fmt: skip
async def ledger_transactions(
    ctx: PayReader,
    *,
    kind: KindName = None,
    reference_id: Annotated[uuid.UUID | None, Query()] = None,
    user_id: Annotated[uuid.UUID | None, Query()] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> LedgerPage:
    """Newest first, 25 a page; days are Asia/Dhaka days, `to` included."""
    return await pay.transactions(ctx, kind=kind, reference_id=reference_id, user_id=user_id,
                                  date_from=date_from, date_to=date_to, cursor=cursor)  # fmt: skip


@router.get("/ledger/transactions/{transaction_id}", summary="A ledger transaction",
            response_model=LedgerTxnDetail, responses=_r(EX_DETAIL, 401, 403, 404, 422, 429),
            dependencies=[Depends(rate_limit("admin"))])  # fmt: skip
async def ledger_transaction(transaction_id: uuid.UUID, ctx: PayReader) -> LedgerTxnDetail:
    """Its entries, whose account each is, and whether they balance."""
    return await pay.transaction(ctx, transaction_id)


@router.get("/users/{user_id}/wallet", summary="A user's wallet (support view)",
            response_model=AdminWallet, responses=_r(EX_WALLET, 401, 403, 404, 422, 429),
            dependencies=[Depends(rate_limit("admin"))])  # fmt: skip
async def user_wallet(user_id: uuid.UUID, ctx: PayReader) -> AdminWallet:
    """Balance and the latest 50 lines."""
    return await pay.wallet(ctx, user_id)


@router.get("/ledger/verify", summary="The latest ledger check", response_model=VerifyRun | None,
            responses=_r(EX_VERIFY, 401, 403, 404, 429), dependencies=ADMIN_RATE)  # fmt: skip
async def ledger_verify_latest(ctx: PayReader) -> VerifyRun | None:
    """The six invariants' latest nightly run, or null before the first."""
    return await pay.latest_verify(ctx)


@router.post("/ledger/verify", summary="Run the ledger check now", status_code=202,
             response_model=VerifyQueued, responses=_r({"queued": True}, 401, 403, 404, 429,
                                                       code=202),
             dependencies=[Depends(rate_limit("admin"))])  # fmt: skip
async def ledger_verify_now(ctx: Verifier) -> VerifyQueued:
    """Queues `ledger.verify`; its result appears here and in alerts."""
    return pay.run_verify(ctx)
