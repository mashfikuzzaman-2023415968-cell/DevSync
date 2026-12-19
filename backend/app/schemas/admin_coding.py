"""Scored coding sessions for admins (D331): the review queue's second kind. Admin-only, so the
detail shows the code, its saved versions and the hidden tests' verdicts."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.admin_challenges import VerdictName
from app.schemas.assessment_admin import VoidIn
from app.schemas.coding import StatusName

__all__ = ["VoidIn"]


class SessionItem(BaseModel):
    attempt_id: uuid.UUID
    candidate_id: uuid.UUID
    candidate_name: str
    skill: str
    challenge: str
    status: StatusName
    started_at: datetime
    submitted_at: datetime | None
    score: Decimal | None = Field(description="0 to 1 once scored")
    ended_by: Literal["SUBMITTED", "EXPIRED", "FOCUS_LIMIT"] | None
    flagged: bool
    focus_leaves: int
    offline_seconds: int
    large_inserts: int
    reviewed_at: datetime | None
    voided: bool


class TestVerdict(BaseModel):
    ordinal: int
    hidden: bool
    verdict: VerdictName
    time_ms: int | None
    memory_kb: int | None


class SnapshotItem(BaseModel):
    seq: int
    at: datetime


class SnapshotOut(SnapshotItem):
    source: str


class SimilarityMatch(BaseModel):
    flag_id: uuid.UUID
    status: Literal["OPEN", "CONFIRMED", "DISMISSED"]
    similarity: Decimal
    reference: bool = Field(description="It resembles the reference solution, not a developer's")
    other_attempt_id: uuid.UUID | None
    other_name: str | None
    other_submitted_at: datetime | None
    other_source: str | None = Field(description="Null when that session no longer exists")


class SessionDetail(SessionItem):
    language_id: int
    deadline_at: datetime | None
    extra_time_seconds: int
    passed: int | None
    total: int | None
    focus_events: list[dict[str, Any]]
    connection_gaps: int
    paste_blocked: int
    source: str
    compile_output: str | None
    tests: list[TestVerdict]
    snapshots: list[SnapshotItem]
    matches: list[SimilarityMatch]
    void_reason: str | None
    can_void: bool
