"""Platform alerts for admins (§7.7, §13.5 screen 48; D190, D274)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequest

AlertSeverityName = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
AlertStatusName = Literal["OPEN", "RESOLVED"]


class AlertItem(BaseModel):
    id: uuid.UUID
    type: str
    severity: AlertSeverityName
    status: AlertStatusName
    entity_type: str
    entity_id: uuid.UUID | None
    message: str
    created_at: datetime
    last_seen_at: datetime


class AlertList(BaseModel):
    items: list[AlertItem]
    open_by_severity: dict[str, int]
    total: int = Field(ge=0)
    next_cursor: str | None


class AlertDetail(BaseModel):
    alert: AlertItem
    details: dict[str, Any]
    link: str | None = Field(None, description="Where the thing it is about lives in the admin")
    resolved_by: str | None
    resolved_at: datetime | None
    resolution_reason: str | None


class ResolveAlertIn(StrictRequest):
    reason: Annotated[str, Field(min_length=20, max_length=2000)]
