"""The audit log for admins (§7.1, §13.5 screen 55; D278). Before/after are re-redacted on the
way out; nothing here can change a row (the log is append-only)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class AuditEntry(BaseModel):
    seq: int
    at: datetime
    action: str
    actor_id: uuid.UUID | None
    actor: str | None = Field(description="The actor's display name, if any")
    actor_role: str | None
    entity_type: str
    entity_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    request_id: str | None


class AuditPage(BaseModel):
    items: list[AuditEntry]
    next_cursor: int | None = Field(None, description="Pass as `cursor` for older entries")


class ChainCheck(BaseModel):
    intact: bool
    rows: int = Field(ge=0)
    first_broken_seq: int | None
    checked_at: datetime
