"""Reports of people and content (spec §25.8; D388). A reporter's view never says what was done to
the other person, and nothing the reported person can read names the reporter."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.core.fair_work_types import ContentRule, ReportAction, ReportCategory, ReportTarget
from app.schemas.common import StrictRequest
from app.schemas.sanctions import SanctionIn


class ReportIn(StrictRequest):
    target_type: ReportTarget
    target_id: uuid.UUID
    category: ReportCategory
    description: str = Field(min_length=20, max_length=2000)
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


class MyReport(BaseModel):
    """What the reporter reads: the outcome in general terms only."""

    id: uuid.UUID
    target_type: ReportTarget
    target_label: str = Field(description="What was reported, in words; never a hidden text")
    category: ReportCategory
    status: Literal["RECEIVED", "UNDER_REVIEW", "ACTIONED", "NO_ACTION"]
    created_at: datetime
    handled_at: datetime | None


class MyReports(BaseModel):
    items: list[MyReport]


class ReportTargetView(BaseModel):
    """The reported item as an admin reads it, with a link to where it lives."""

    type: ReportTarget
    id: uuid.UUID
    user_id: uuid.UUID
    user_name: str
    text: str | None = Field(description="The reported words, when the item has any")
    hidden: bool
    project_id: uuid.UUID | None
    dispute_id: uuid.UUID | None
    can_hide: bool


class AdminReportItem(BaseModel):
    id: uuid.UUID
    category: ReportCategory
    status: Literal["RECEIVED", "UNDER_REVIEW", "ACTIONED", "NO_ACTION"]
    target_type: ReportTarget
    target_user_name: str
    urgent: bool
    created_at: datetime


class AdminReportList(BaseModel):
    items: list[AdminReportItem]
    next_cursor: str | None


class OpenFlag(BaseModel):
    id: uuid.UUID
    rule: str
    created_at: datetime


class AdminReport(AdminReportItem):
    reporter_id: uuid.UUID
    reporter_name: str
    description: str
    file_ids: list[uuid.UUID]
    target: ReportTargetView
    projects: list[dict[str, str]] = Field(
        description="Projects the reported person took part in, for a misconduct case"
    )
    open_flags: list[OpenFlag] = Field(description="The person's open integrity flags")
    action: ReportAction | None
    outcome_note: str | None
    handled_by: str | None
    handled_at: datetime | None
    can_act: bool
    conflict: str | None
    misconduct_case_id: uuid.UUID | None


class ReportActionIn(StrictRequest):
    """One of four actions, with a note for the record (never shown to the reported person)."""

    action: ReportAction
    note: str = Field(min_length=20, max_length=1000)
    hide_rule: ContentRule | None = None
    sanction: SanctionIn | None = None
    project_id: uuid.UUID | None = None
    description: str | None = Field(default=None, min_length=50, max_length=2000)

    @model_validator(mode="after")
    def _parts(self) -> ReportActionIn:
        needs = {
            ReportAction.HIDE_CONTENT: {"hide_rule"},
            ReportAction.SANCTION: {"sanction"},
            ReportAction.MISCONDUCT_CASE: {"description"},
            ReportAction.NONE: set(),
        }[self.action]
        given = {
            name for name in ("hide_rule", "sanction", "project_id", "description")
            if getattr(self, name) is not None
        }  # fmt: skip
        if self.action is ReportAction.MISCONDUCT_CASE:
            given.discard("project_id")
        if given != needs:
            raise ValueError(f"{self.action.value} takes {', '.join(sorted(needs)) or 'no more'}")
        return self


class HideIn(StrictRequest):
    """`/admin/reviews/{id}/hide-comment` and `/admin/review-responses/{id}/hide`."""

    report_id: uuid.UUID
    reason_category: ContentRule
    reason: str = Field(min_length=20, max_length=1000)
