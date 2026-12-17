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


# --------------------------------------------------------------------------- example (§10.4)

EX_POST_MORTEM = {
    "project_id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
    "title": "Company website",
    "completed_at": "2026-12-01T06:00:00Z",
    "role": "CLIENT",
    "duration": {"planned_days": 20, "actual_days": 22, "deadline_days": 30,
                 "start_date": "2026-11-05", "finished_on": "2026-11-26"},
    "milestones": [
        {"id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d", "name": "Dashboard frontend",
         "planned_start": "2026-11-05", "planned_finish": "2026-11-15",
         "actual_start": "2026-11-05", "actual_finish": "2026-11-17", "days_late": 2,
         "revisions": 1, "rating": 4, "critical": True},
    ],
    "delays": [
        {"day": "2026-11-16", "added_days": 2, "total_days": 2,
         "causes": [{"milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
                     "name": "Dashboard frontend", "days_late": 2}]},
    ],
    "team_changes": [],
    "reputation": [
        {"developer_id": "6b5a4f3e-2d1c-4b0a-9f8e-7d6c5b4a3f2e", "name": "Arif Hossain",
         "slot_label": "Frontend developer",
         "changes": [{"parameter": "t", "label": "Punctuality", "old": "0.620", "new": "0.600",
                      "reason": "Finished in 22 of 20 planned days."}]},
    ],
    "reviews_submitted": 6,
    "reviews_expected": 6,
    "budget": {"budget_paisa": 10000000, "funded_paisa": 10500000,
               "paid_to_members_paisa": 9800000, "fees_paisa": 500000, "refunded_paisa": 200000,
               "bonus_funded_paisa": 1000000, "bonus_rewards_paisa": 300000,
               "bonus_returned_paisa": 700000},
}  # fmt: skip
