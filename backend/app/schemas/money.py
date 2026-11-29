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


# --------------------------------------------------------------------------- funding (D184)

MAX_TOTAL_PAISA = 30_000_000_000  # the largest budget (D127) with its pool, with room to spare

MilestoneStatusName = Literal[
    "PLANNED", "FUNDED", "ACTIVE", "SUBMITTED", "CHANGES_REQUESTED", "APPROVED",
    "AUTO_APPROVED", "PAID", "DISPUTED", "REFUNDED",
]  # fmt: skip
EscrowStatusName = Literal[
    "UNFUNDED", "FUNDED", "FROZEN", "RELEASED", "PARTIALLY_RELEASED", "REFUNDED"
]
PaymentStageName = Literal["NOT_FUNDED", "FUNDED", "IN_REVIEW", "PAID", "FROZEN", "REFUNDED"]


class StartIn(StrictRequest):
    """ "Start project" with its funding (D184): the total the dialog showed, and whether to fund
    the bonus pool (only possible now). A different total is 409 AMOUNT_CHANGED."""

    expected_total_paisa: StrictInt = Field(
        ge=0, le=MAX_TOTAL_PAISA, json_schema_extra={"format": "int64"}
    )
    bonus_pool: bool = False


class FundIn(StrictRequest):
    """Fund one milestone: the gross amount (G) the dialog showed (D184, D199)."""

    expected_gross_paisa: StrictInt = Field(
        ge=0, le=MAX_TOTAL_PAISA, json_schema_extra={"format": "int64"}
    )


class EscrowOut(BaseModel):
    """A milestone's escrow after funding: G, F and A as funded, and the stage (D199, D206)."""

    milestone_id: uuid.UUID
    milestone_status: MilestoneStatusName
    escrow_status: EscrowStatusName
    payment_stage: PaymentStageName
    gross_paisa: Paisa = Field(ge=0)
    fee_paisa: Paisa = Field(ge=0)
    amount_paisa: Paisa = Field(ge=0)
    funded_at: datetime | None


class QuoteLine(BaseModel):
    """What funding one milestone charges: G = F + A."""

    milestone_id: uuid.UUID
    name: str
    gross_paisa: Paisa = Field(ge=0)
    fee_paisa: Paisa = Field(ge=0)
    amount_paisa: Paisa = Field(ge=0)


class StartQuote(BaseModel):
    """The start's charge for a TEAM_PENDING project (client only, D199): the first milestones,
    the bonus pool and both totals, so the dialog never computes an amount itself."""

    milestones: list[QuoteLine]
    bonus_pool_paisa: Paisa = Field(ge=0)
    total_without_pool_paisa: Paisa = Field(ge=0)
    total_with_pool_paisa: Paisa = Field(ge=0)
    fee_bp: int = Field(ge=0, le=10_000)


class MilestoneMoneyOut(BaseModel):
    """One milestone's money (visible to every participant, D181). While unfunded the amounts are
    what funding would charge now (`is_quote`); once funded, what it was funded with (D206)."""

    milestone_id: uuid.UUID
    name: str
    position: int
    share_bp: int = Field(ge=0, le=10_000)
    status: MilestoneStatusName
    escrow_status: EscrowStatusName
    payment_stage: PaymentStageName
    waiting_for_funding: bool
    gross_paisa: Paisa = Field(ge=0)
    fee_paisa: Paisa = Field(ge=0)
    amount_paisa: Paisa = Field(ge=0)
    is_quote: bool
    funded_at: datetime | None
    released_at: datetime | None
    can_fund: bool


class BonusPoolOut(BaseModel):
    """The project's bonus pool: funded once at the start, used by rewards, returned at the end."""

    funded_paisa: Paisa = Field(ge=0)
    rewards_paisa: Paisa = Field(ge=0)
    returned_paisa: Paisa = Field(ge=0)
    remaining_paisa: Paisa = Field(ge=0)


class PaymentsForMember(BaseModel):
    """The project's money as a member sees it (D181)."""

    project_id: uuid.UUID
    project_status: str
    budget_paisa: Paisa = Field(ge=0)
    fee_bp: int = Field(ge=0, le=10_000)
    milestones: list[MilestoneMoneyOut]
    bonus_pool: BonusPoolOut
    server_time: datetime


class PaymentsForClient(PaymentsForMember):
    """The client's (and an admin's) view: also the wallet, and the start quote while the project
    waits to start (D199)."""

    wallet_paisa: Paisa | None
    start_quote: StartQuote | None


EX_ESCROW = {
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "milestone_status": "FUNDED",
    "escrow_status": "FUNDED",
    "payment_stage": "FUNDED",
    "gross_paisa": 2_400_000,
    "fee_paisa": 120_000,
    "amount_paisa": 2_280_000,
    "funded_at": "2026-11-29T06:00:00Z",
}
EX_FUND = {"expected_gross_paisa": 2_400_000}
EX_START = {"expected_total_paisa": 3_600_000, "bonus_pool": True}
EX_MILESTONE_MONEY = {
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "name": "UI design",
    "position": 1,
    "share_bp": 2000,
    "status": "ACTIVE",
    "escrow_status": "FUNDED",
    "payment_stage": "FUNDED",
    "waiting_for_funding": False,
    "gross_paisa": 2_400_000,
    "fee_paisa": 120_000,
    "amount_paisa": 2_280_000,
    "is_quote": False,
    "funded_at": "2026-11-29T06:00:00Z",
    "released_at": None,
    "can_fund": False,
}
EX_PAYMENTS = {
    "project_id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
    "project_status": "IN_PROGRESS",
    "budget_paisa": 12_000_000,
    "fee_bp": 500,
    "milestones": [EX_MILESTONE_MONEY],
    "bonus_pool": {
        "funded_paisa": 1_200_000,
        "rewards_paisa": 75_854,
        "returned_paisa": 0,
        "remaining_paisa": 1_124_146,
    },
    "server_time": "2026-11-29T06:00:00Z",
    "wallet_paisa": 5_000_000,
    "start_quote": None,
}
