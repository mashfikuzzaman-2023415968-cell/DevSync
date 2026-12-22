"""A case's evidence manifest, its verification, retention and lawful export (spec §25.9)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequest

ItemKind = Literal[
    "OPENING", "SNAPSHOT", "STATEMENT", "OFFER", "NOTE", "DECISION", "APPEAL", "AGREEMENT", "FILE"
]


class ManifestItem(BaseModel):
    id: uuid.UUID
    kind: ItemKind
    detail: str = Field(description="The snapshot's kind, the agreement's version, a file's name")
    project_id: uuid.UUID | None
    actor_id: uuid.UUID | None
    at: datetime
    sha256: str | None = Field(description="None for a record older than Phase 14")
    removed: bool = Field(description="Its text was removed after the retention period")


class Manifest(BaseModel):
    dispute_id: uuid.UUID
    items: list[ManifestItem]


class Mismatch(BaseModel):
    id: uuid.UUID
    kind: ItemKind


class VerifyOut(BaseModel):
    ok: bool
    checked: int
    skipped: int = Field(description="No hash to check: older than Phase 14, or removed")
    mismatches: list[Mismatch]


class CaseExportIn(StrictRequest):
    reason: str = Field(min_length=50, max_length=1000, description="The lawful request it answers")


class CaseExportOut(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID | None
    status: Literal["QUEUED", "READY", "EXPIRED", "FAILED"]
    download_url: str | None
    expires_at: datetime | None
    created_at: datetime


class RetentionItem(BaseModel):
    dispute_id: uuid.UUID
    project_title: str
    closed_at: datetime
    purge_on: datetime


class RetentionList(BaseModel):
    years: int
    items: list[RetentionItem]
