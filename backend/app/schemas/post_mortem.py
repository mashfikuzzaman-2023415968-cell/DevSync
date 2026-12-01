"""The post-mortem (spec §10.2 `GET /projects/{id}/post-mortem`, §13.5 screen 41; D233).

Role-shaped like D130: the client (and admins) get the budget; a member gets only their own
payments. Nothing derived from sealed prices or another member's reward (D181, D220).
Amounts are integer paisa.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field

Paisa = Annotated[int, Field(json_schema_extra={"format": "int64"})]


class Duration(BaseModel):
    planned_days: int
    actual_days: int | None
    deadline_days: int
    start_date: date | None
    finished_on: date | None


class MilestoneRow(BaseModel):
    id: uuid.UUID
    name: str
    planned_start: date | None
    planned_finish: date | None
    actual_start: date | None
    actual_finish: date | None
    days_late: int
    revisions: int
    rating: int | None
    critical: bool


class DelayCause(BaseModel):
    milestone_id: uuid.UUID
    name: str
    days_late: int


class Delay(BaseModel):
    """A day the forecast finish slipped, and the milestones that caused it (D151)."""

    day: date
    added_days: int
    total_days: int
    causes: list[DelayCause]


class TeamChange(BaseModel):
    """`member.left` / `member.replaced`, with dates and no reasons (D149)."""

    kind: Literal["LEFT", "REMOVED", "REPLACED"]
    slot_label: str
    name: str
    at: datetime


class ParameterChange(BaseModel):
    parameter: str
    label: str
    old: Decimal
    new: Decimal
    reason: str


class MemberReputation(BaseModel):
    developer_id: uuid.UUID
    name: str
    slot_label: str
    changes: list[ParameterChange]


class Budget(BaseModel):
    """Planned vs actual money (the client and admins only)."""

    budget_paisa: Paisa
    funded_paisa: Paisa
    paid_to_members_paisa: Paisa
    fees_paisa: Paisa
    refunded_paisa: Paisa
    bonus_funded_paisa: Paisa
    bonus_rewards_paisa: Paisa
    bonus_returned_paisa: Paisa


class _PostMortem(BaseModel):
    project_id: uuid.UUID
    title: str
    completed_at: datetime | None
    duration: Duration
    milestones: list[MilestoneRow]
    delays: list[Delay]
    team_changes: list[TeamChange]
    reputation: list[MemberReputation]
    reviews_submitted: int
    reviews_expected: int


class PostMortemForClient(_PostMortem):
    role: Literal["CLIENT", "ADMIN"]
    budget: Budget


class PostMortemForMember(_PostMortem):
    role: Literal["MEMBER"]
    my_paid_paisa: Paisa
