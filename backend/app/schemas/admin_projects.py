"""Projects for admins (§13.5 screen 45; D276, D303): the table, a read-only project, and the
cancellation while the work is on. Money is paisa; no wallet balances of other people."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequest

ProjectStatusName = Literal[
    "DRAFT", "BIDDING", "FORMING", "TEAM_PENDING", "IN_PROGRESS", "ON_HOLD", "REVIEW_WINDOW",
    "COMPLETED", "CANCELLED",
]  # fmt: skip


class AdminProjectItem(BaseModel):
    id: uuid.UUID
    title: str
    client: str
    status: ProjectStatusName
    budget_paisa: int = Field(ge=0)
    team_size: int = Field(ge=0)
    open_disputes: int = Field(ge=0)
    created_at: datetime


class AdminProjectList(BaseModel):
    items: list[AdminProjectItem]
    total: int = Field(ge=0)
    next_cursor: str | None


class AdminProjectMember(BaseModel):
    user_id: uuid.UUID
    name: str
    skill: str | None
    status: str
    is_lead: bool


class AdminProjectMilestone(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    payment_stage: str
    escrow_status: str | None
    amount_paisa: int | None = Field(None, ge=0, description="A: what members share (net of fee)")


class AdminProjectDispute(BaseModel):
    id: uuid.UUID
    category: str
    status: str
    origin: Literal["PARTY", "CANCELLATION"]
    created_at: datetime


class AdminProjectDetail(BaseModel):
    project: AdminProjectItem
    client_id: uuid.UUID
    start_date: date | None
    deadline_days: int
    cancel_reason: str | None
    cancelled_at: datetime | None
    on_hold_since: datetime | None
    team: list[AdminProjectMember]
    milestones: list[AdminProjectMilestone]
    disputes: list[AdminProjectDispute]
    released_paisa: int = Field(ge=0)
    committed_paisa: int = Field(ge=0)
    bonus_remaining_paisa: int = Field(ge=0)
    can_cancel: bool
    cannot_cancel_reason: str | None


class AdminCancelIn(StrictRequest):
    reason: Annotated[str, Field(min_length=20, max_length=500)]


class CancelOut(BaseModel):
    project_id: uuid.UUID
    status: Literal["CANCELLED"]
    refunded_milestones: int = Field(ge=0)
    refunded_paisa: int = Field(ge=0)
    disputes: list[uuid.UUID]
    bonus_returned_paisa: int = Field(ge=0)
    team_released: bool
