"""Reputation tools for admins (§9.1, §13.5 screen 50; D92, D279). Paper terms are shown here
only (admin and explanation drawers, §13.10)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequest
from app.schemas.reputation import DeveloperReputation, ReputationChange


class PaperTerm(BaseModel):
    parameter: str
    symbol: str
    name: str
    equations: str = Field(description="[PCS] equations, e.g. 'Eq. 5–9'")
    value: Decimal | None


class LoggedChange(BaseModel):
    at: datetime
    project_label: str
    change: ReputationChange


class AdminReputation(BaseModel):
    developer_id: uuid.UUID
    name: str
    reputation: DeveloperReputation | None
    terms: list[PaperTerm]
    log: list[LoggedChange]


class RecalculateIn(StrictRequest):
    user_id: uuid.UUID | None = Field(None, description="One developer; leave out for everyone")


class JobQueued(BaseModel):
    job_id: uuid.UUID
    type: str
    status: str
