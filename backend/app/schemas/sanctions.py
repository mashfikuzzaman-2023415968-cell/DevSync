"""Sanctions, their appeals and senior admins (spec §25.7; D386, D387)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from app.core.fair_work_types import (
    AppealResult,
    SanctionKind,
    SanctionScope,
    SanctionSource,
    SanctionStatus,
)
from app.schemas.common import StrictRequest

SectionId = Annotated[str, Field(pattern=r"^[0-9]{1,2}(\.[0-9]{1,2}){0,2}$", max_length=8)]
Factor = Annotated[str, Field(min_length=2, max_length=300)]
REASON_MIN = 50
TIMED = (SanctionKind.RESTRICTION, SanctionKind.SUSPENSION)


class FactorsIn(StrictRequest):
    """The six factors of policy 10.4. Each is weighed in words; none is a score."""

    severity: Factor
    intent: Factor
    harm: Factor
    repeat: Factor
    cooperation: Factor
    remediation: Factor


class SanctionIn(StrictRequest):
    kind: SanctionKind
    scopes: list[SanctionScope] = Field(default_factory=list, max_length=len(SanctionScope))
    days: int | None = Field(default=None, ge=1, le=90)
    reason: str = Field(min_length=50, max_length=2000)
    policy_sections: list[SectionId] = Field(min_length=1, max_length=50)
    factors: FactorsIn

    @model_validator(mode="after")
    def _fits_its_kind(self) -> SanctionIn:
        if (self.kind is SanctionKind.RESTRICTION) != bool(self.scopes):
            raise ValueError("A restriction names what it stops; no other sanction does.")
        if len(set(self.scopes)) != len(self.scopes):
            raise ValueError("Name each limit once.")
        if (self.kind in TIMED) != (self.days is not None):
            raise ValueError("A restriction or a suspension lasts 1 to 90 days; nothing else does.")
        if len(self.reason.strip()) < REASON_MIN:
            raise ValueError("Explain the reason in at least 50 characters.")
        return self


class SuspensionIn(StrictRequest):
    """A suspension with its basis, for the routes that only suspend (D275, D272)."""

    days: int = Field(ge=1, le=90)
    reason: str = Field(min_length=50, max_length=2000)
    policy_sections: list[SectionId] = Field(min_length=1, max_length=50)
    factors: FactorsIn

    def sanction(self) -> SanctionIn:
        return SanctionIn(kind=SanctionKind.SUSPENSION, **self.model_dump())


class DirectSanctionIn(SanctionIn):
    """From the Users screen, or a protective measure while a case is investigated: then
    `dispute_id` names the case, and only its investigator can issue it."""

    dispute_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _protective(self) -> DirectSanctionIn:
        if self.dispute_id is not None and self.kind not in TIMED:
            raise ValueError("Before a decision only a restriction or a suspension can protect.")
        return self


class DecisionSanctionIn(SanctionIn):
    """One person's sanction inside a decision; the finding must be about them."""

    user_id: uuid.UUID


class LiftIn(StrictRequest):
    reason: str = Field(min_length=20, max_length=2000)


class SanctionAppealIn(StrictRequest):
    grounds: str = Field(min_length=50, max_length=4000)
    overlooked_evidence: str | None = Field(default=None, max_length=2000)
    procedural_issue: str | None = Field(default=None, max_length=2000)


class SanctionAppealDecisionIn(StrictRequest):
    """CONFIRMED keeps it, REVERSED ends it, MODIFIED replaces it with a milder one."""

    result: Literal["CONFIRMED", "MODIFIED", "REVERSED"]
    reason: str = Field(min_length=50, max_length=4000)
    replacement: SanctionIn | None = None

    @model_validator(mode="after")
    def _replacement(self) -> SanctionAppealDecisionIn:
        if (self.result == "MODIFIED") != (self.replacement is not None):
            raise ValueError("Only a changed sanction names the one that replaces it.")
        return self


class SeniorIn(StrictRequest):
    senior: bool
    reason: str = Field(min_length=20, max_length=500)


class SanctionAppealItem(BaseModel):
    id: uuid.UUID
    sanction_id: uuid.UUID
    user_id: uuid.UUID
    appellant: str
    kind: SanctionKind
    status: str
    reviewer: str | None
    conflict: str | None
    created_at: datetime


class SanctionAppealQueue(BaseModel):
    items: list[SanctionAppealItem]


class SectionOut(BaseModel):
    id: str
    heading: str


class SanctionAppealOut(BaseModel):
    id: uuid.UUID
    status: Literal["FILED", "UNDER_REVIEW", "DECIDED", "WITHDRAWN"]
    grounds: str
    overlooked_evidence: str | None
    procedural_issue: str | None
    result: AppealResult | None
    result_reason: str | None
    created_at: datetime
    decided_at: datetime | None


class SanctionOut(BaseModel):
    """As the person reads it: what, why, how long and what they can do. Not who decided it."""

    id: uuid.UUID
    kind: SanctionKind
    scopes: list[SanctionScope]
    status: SanctionStatus
    protective: bool
    reason: str
    policy_sections: list[SectionOut]
    source: SanctionSource
    dispute_id: uuid.UUID | None
    starts_at: datetime
    ends_at: datetime | None
    final_at: datetime | None
    lifted_reason: str | None
    can_appeal: bool
    appeal_until: datetime | None
    appeal_with_case: bool  # part of a decision: appealed on the case's page, once
    appeal: SanctionAppealOut | None


class MySanctions(BaseModel):
    restricted: bool  # the account is suspended or banned now
    final: bool
    items: list[SanctionOut]
    legal_boundary: str


class AdminSanctionOut(SanctionOut):
    factors: dict[str, str]
    decided_by: str
    can_lift: bool
    can_claim_appeal: bool
    can_decide_appeal: bool
    appeal_conflict: str | None


class FindingLine(BaseModel):
    """An earlier decision that found against this person: a guide, never a rule."""

    dispute_id: uuid.UUID
    category: str
    summary: str
    decided_at: datetime


class AdminUserSanctions(BaseModel):
    user_id: uuid.UUID
    display_name: str
    senior: bool
    items: list[AdminSanctionOut]
    findings: list[FindingLine]
    policy_sections: list[SectionOut]
    max_days: int
    can_issue: bool
    can_ban: bool
    can_change_senior: bool
    cannot_reason: str | None
