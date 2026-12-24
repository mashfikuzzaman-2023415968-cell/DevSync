"""The payment timeline (spec §25.5.6, screen 63)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

PaymentEventKind = Literal[
    "AGREED",
    "FUNDED",
    "BONUS_FUNDED",
    "SUBMITTED",
    "CHANGES_REQUESTED",
    "APPROVED",
    "AUTO_APPROVED",
    "FROZEN",
    "DISPUTE_DECIDED",
    "RELEASED",
    "PAID_TO_YOU",
    "REWARD",
    "REFUNDED",
    "BONUS_RETURNED",
]


class PaymentEvent(BaseModel):
    at: datetime
    kind: PaymentEventKind
    milestone_id: uuid.UUID | None = None
    milestone_name: str | None = None
    amount_paisa: int | None = Field(default=None, ge=0)
    transaction_ref: uuid.UUID | None = Field(default=None, description="The ledger transaction.")
    round: int | None = None
    agreement_version: int | None = None
    dispute_id: uuid.UUID | None = None


class PaymentTimeline(BaseModel):
    """Oldest first. A member sees only what was paid to them."""

    items: list[PaymentEvent]


EX_TIMELINE: dict[str, Any] = {
    "items": [
        {
            "at": "2026-12-06T09:00:00Z",
            "kind": "FUNDED",
            "milestone_id": "3c2b1a09-8f7e-4d6c-b5a4-1e2d3c4b5a60",
            "milestone_name": "Checkout",
            "amount_paisa": 3_000_000,
            "transaction_ref": "9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f",
            "round": None,
            "agreement_version": None,
            "dispute_id": None,
        }
    ]
}
