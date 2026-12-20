"""Payments for admins (§9.12.1, §13.5 screen 51; D190, D279). Amounts are paisa."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class KindTotal(BaseModel):
    kind: str
    transactions: int = Field(ge=0)
    volume_paisa: int = Field(ge=0, description="Σ of the transaction's credits")


class VerifyRun(BaseModel):
    at: datetime
    ok: bool
    counts: dict[str, Any]
    mismatches: int = Field(ge=0)


class PaymentsSummary(BaseModel):
    balances: dict[str, int] = Field(
        description="Σ by account type: USER (wallets), ESCROW, BONUS, PLATFORM (fees), "
        "EXTERNAL (money in from outside, negative)"
    )
    by_kind: list[KindTotal]
    latest_verify: VerifyRun | None


class LedgerTxn(BaseModel):
    id: uuid.UUID
    kind: str
    reference_type: str
    reference_id: uuid.UUID | None
    note: str
    at: datetime
    volume_paisa: int = Field(ge=0)


class LedgerPage(BaseModel):
    items: list[LedgerTxn]
    next_cursor: str | None


class LedgerLine(BaseModel):
    account_type: str
    label: str
    user_id: uuid.UUID | None
    project_id: uuid.UUID | None
    milestone_id: uuid.UUID | None
    amount_paisa: int


class LedgerTxnDetail(BaseModel):
    transaction: LedgerTxn
    entries: list[LedgerLine]
    balanced: bool


class AdminWalletLine(BaseModel):
    transaction_id: uuid.UUID
    kind: str
    note: str
    at: datetime
    amount_paisa: int


class AdminWallet(BaseModel):
    user_id: uuid.UUID
    name: str
    balance_paisa: int
    lines: list[AdminWalletLine]


class VerifyQueued(BaseModel):
    queued: bool
