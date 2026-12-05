"""Your data export and account deletion (§13.5 screen 19 danger zone; D282)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequest


class ExportStatus(BaseModel):
    status: Literal["NONE", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "EXPIRED"]
    requested_at: datetime | None
    finished_at: datetime | None
    url: str | None = Field(
        description="A signed link valid for 5 minutes; ask again for a new one"
    )
    expires_at: datetime | None = Field(description="When the export itself is deleted (24 h)")


class DeleteAccountIn(StrictRequest):
    password: Annotated[str, Field(min_length=1, max_length=256)]
    confirm: Annotated[str, Field(min_length=1, max_length=20, description='Type "DELETE"')]
    forfeit_paisa: Annotated[int, Field(ge=0, le=10**12)] = Field(
        0, description="Your wallet balance, typed, when it is above zero: it is forfeited"
    )
