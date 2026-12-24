"""Integrity flags and contests for admins (§13.5 screen 47; D229, D235, D269, D271, D272).
Reviews here are always VISIBLE ones (D271); a hidden review's content never leaves the server."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequest
from app.schemas.sanctions import SuspensionIn

FlagRuleName = Literal[
    "R1",
    "R2",
    "R3",
    "R4",
    "CONSISTENCY",
    "OUTLIER",
    "B1",
    "B2",
    "B3",
    "SELF_DEALING",
    "CODE_SIMILARITY",
]
FlagStatusName = Literal["OPEN", "CONFIRMED", "DISMISSED"]
DecisionReason = Annotated[str, Field(min_length=20, max_length=2000)]


class Subject(BaseModel):
    id: uuid.UUID
    kind: Literal["USER", "REVIEW"]
    name: str


class FlagItem(BaseModel):
    id: uuid.UUID
    rule: FlagRuleName
    rule_label: str
    status: FlagStatusName
    subjects: list[Subject]
    created_at: datetime
    last_seen_at: datetime


class FlagList(BaseModel):
    items: list[FlagItem]
    open_by_rule: dict[str, int]
    total: int = Field(ge=0)
    next_cursor: str | None


class VisibleReview(BaseModel):
    """A revealed review (never a hidden one): who about whom, scores and comment."""

    id: uuid.UUID
    project_title: str
    reviewer: str
    reviewee: str
    overall: int
    comment: str | None
    status: str
    weight: str


class EffectRow(BaseModel):
    developer_id: uuid.UUID
    name: str
    before: dict[str, str]
    after: dict[str, str]


class FlagDetail(BaseModel):
    flag: FlagItem
    details: dict[str, Any]
    reviews: list[VisibleReview]
    hidden_reviews: int = Field(ge=0)
    effect: list[EffectRow]
    effect_note: str | None = Field(
        None, description="What confirming does when it isn't about reputation"
    )
    decided_by: str | None
    reason: str | None
    decided_at: datetime | None
    can_decide: bool
    cannot_reason: str | None


class ConfirmIn(StrictRequest):
    """`suspension` also suspends everyone the flag names; its reason is what they read."""

    reason: DecisionReason
    suspension: SuspensionIn | None = None


class DismissIn(StrictRequest):
    reason: DecisionReason


class FlagDecisionOut(BaseModel):
    flag_id: uuid.UUID
    status: FlagStatusName
    projects_rerun: int = Field(ge=0)
    suspended: int = Field(ge=0)


class ContestItem(BaseModel):
    id: uuid.UUID
    review_id: uuid.UUID
    project_title: str
    reviewer: str
    reviewee: str
    status: Literal["OPEN", "UPHELD", "REJECTED"]
    dispute_id: uuid.UUID | None
    dispute_status: str | None
    created_at: datetime


class ContestList(BaseModel):
    items: list[ContestItem]
    total: int = Field(ge=0)
    next_cursor: str | None


class ContestDetail(BaseModel):
    contest: ContestItem
    review: VisibleReview | None
    reason: str
    evidence_ids: list[uuid.UUID]
    evidence_closes_at: datetime | None
    decision_reason: str | None
    decided_at: datetime | None
    can_decide: bool
    cannot_reason: str | None


class ContestDecideIn(StrictRequest):
    outcome: Literal["UPHELD", "REJECTED"]
    reason: DecisionReason
