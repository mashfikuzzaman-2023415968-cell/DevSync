"""Platform settings for admins (§6.2, §13.5 screen 54; D277). Values are the validated
document; every change is a new immutable version."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequest


class SettingsOut(BaseModel):
    version: int = Field(ge=1)
    values: dict[str, Any]
    changed_at: datetime
    changed_by: str | None
    reason: str
    fields_schema: dict[str, Any] = Field(
        description="JSON Schema of the values (types, limits, descriptions): the editor builds "
        "its form from the same rules the server validates with"
    )


class SettingsIn(StrictRequest):
    values: dict[str, Any]
    reason: Annotated[str, Field(min_length=20, max_length=2000)]


class SettingsVersion(BaseModel):
    version: int
    changed_at: datetime
    changed_by: str | None
    reason: str


class SettingsHistory(BaseModel):
    items: list[SettingsVersion]
    next_before: int | None = Field(None, description="Pass as `before` for older versions")


class SettingsChange(BaseModel):
    key: str = Field(description="group.field, e.g. alerts.auto_approval_spike")
    before: Any
    after: Any


class SettingsDiff(BaseModel):
    a: int
    b: int
    changes: list[SettingsChange]
