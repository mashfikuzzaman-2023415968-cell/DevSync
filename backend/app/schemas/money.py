"""Money request and response models (spec §10.1, §10.2 Money, Milestones; D181–D199).

Every amount is an integer number of paisa in a field ending `_paisa` (OpenAPI `integer`,
`int64`); money request fields are `StrictInt`, so a float or a string is a 422 (D179, §16.4
"malicious client"). Request bodies are `StrictRequest`: an unknown field (`balance_paisa`, a
`status`, …) is a 422 (mass assignment, §14.5).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt

from app.core.money_types import DEPOSIT_MAX_PAISA, DEPOSIT_MIN_PAISA
from app.schemas.common import StrictRequest

Paisa = Annotated[int, Field(json_schema_extra={"format": "int64"})]

LedgerKindName = Literal[
    "DEPOSIT", "ESCROW_FUND", "FEE", "RELEASE", "REWARD", "PENALTY_REFUND", "REFUND",
    "DISPUTE_PARTIAL", "BONUS_FUND", "BONUS_RETURN",
]  # fmt: skip


# --------------------------------------------------------------------------- wallet (D183)


class Wallet(BaseModel):
    """Your simulated wallet: the balance, and whether you may add money (clients only)."""

    balance_paisa: Paisa = Field(ge=0)
    can_deposit: bool


class WalletLine(BaseModel):
    """One of your own wallet entries (D183, D199). `amount_paisa` is signed: money in is
    positive. `is_refund` marks a RELEASE that reached you as the client (the rest after a
    reduced payment), so the label can say "Refund after a reduced payment"."""

    id: uuid.UUID
    kind: LedgerKindName
    amount_paisa: Paisa
    is_refund: bool
    project_id: uuid.UUID | None
    project_title: str | None
    milestone_id: uuid.UUID | None
    milestone_name: str | None
    at: datetime


class DepositIn(StrictRequest):
    """Add simulated money to your wallet: ৳100 to ৳10,00,000 per deposit (D183)."""

    amount_paisa: StrictInt = Field(
        ge=DEPOSIT_MIN_PAISA,
        le=DEPOSIT_MAX_PAISA,
        json_schema_extra={"format": "int64"},
        description="Paisa: 10,000 (৳100) to 100,000,000 (৳10,00,000).",
    )


EX_WALLET = {"balance_paisa": 5_000_000, "can_deposit": True}
EX_WALLET_LINE = {
    "id": "6a3d1c2e-0b4f-4f6e-9a1d-2c3b4a5d6e7f",
    "kind": "RELEASE",
    "amount_paisa": 1_368_000,
    "is_refund": False,
    "project_id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
    "project_title": "Inventory dashboard",
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "milestone_name": "UI design",
    "at": "2026-11-29T06:00:00Z",
}
EX_WALLET_PAGE = {"items": [EX_WALLET_LINE], "next_cursor": None}
EX_DEPOSIT = {"amount_paisa": 5_000_000}
