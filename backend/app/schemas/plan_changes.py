"""Plan changes after the start (spec §25.5.4, D372): more work and time on a milestone, or a new
milestone with its own price. One pending request per project; the other side answers."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.core.fair_work_types import PlanChangeKind
from app.schemas.agreements import (
    MAX_ITEMS,
    AgreementItem,
    CriterionText,
    DeliverableText,
    RevisionsIncluded,
)
from app.schemas.common import StrictRequest

MAX_ORDER_PAISA = 10_000_000_000


class PlanChangeIn(StrictRequest):
    """`EXTEND_MILESTONE`: `milestone_id` is the milestone that grows; `extra_days` and the added
    items say by how much. `CHANGE_ORDER`: `milestone_id` is the milestone the new one follows, and
    `name`, `duration_days`, `extra_paisa` and at least one deliverable and criterion are needed."""

    kind: PlanChangeKind
    milestone_id: uuid.UUID
    description: str = Field(min_length=20, max_length=2000)
    added_deliverables: list[DeliverableText] = Field(default_factory=list, max_length=MAX_ITEMS)
    added_criteria: list[CriterionText] = Field(default_factory=list, max_length=MAX_ITEMS)
    extra_days: int = Field(default=0, ge=0, le=60)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    duration_days: int | None = Field(default=None, ge=1, le=60)
    revisions_included: RevisionsIncluded | None = None
    extra_paisa: int = Field(default=0, ge=0, le=MAX_ORDER_PAISA)

    @model_validator(mode="after")
    def _fits_its_kind(self) -> PlanChangeIn:
        if self.kind is PlanChangeKind.CHANGE_ORDER:
            missing = [
                label
                for label, ok in (
                    ("a name", self.name),
                    ("a duration", self.duration_days),
                    ("a price", self.extra_paisa > 0),
                    ("a deliverable", self.added_deliverables),
                    ("an acceptance criterion", self.added_criteria),
                )
                if not ok
            ]
            if missing:
                raise ValueError(f"A change order needs {', '.join(missing)}.")
            if self.extra_days:
                raise ValueError("A change order has its own duration instead of extra days.")
            return self
        if self.extra_paisa or self.name or self.duration_days or self.revisions_included:
            raise ValueError(
                "Extending a milestone changes its work and time only; a new price is a change "
                "order."
            )
        if not (self.extra_days or self.added_deliverables or self.added_criteria):
            raise ValueError("Add days, a deliverable or an acceptance criterion.")
        return self


class PlanChangeAnswerIn(StrictRequest):
    note: str | None = Field(default=None, min_length=1, max_length=500)


class PlanChangeOut(BaseModel):
    id: uuid.UUID
    kind: PlanChangeKind
    status: Literal["PENDING", "APPROVED", "REJECTED", "WITHDRAWN", "EXPIRED"]
    milestone_id: uuid.UUID
    milestone_name: str
    description: str
    added_deliverables: list[AgreementItem]
    added_criteria: list[AgreementItem]
    extra_days: int
    extra_paisa: int
    name: str | None
    duration_days: int | None
    revisions_included: int | None
    proposed_by: str
    by_client: bool
    created_at: datetime
    respond_by: datetime
    responded_by: str | None
    responded_at: datetime | None
    response_note: str | None
    agreement_version: int | None
    can_answer: bool
    can_withdraw: bool


class PlanChanges(BaseModel):
    items: list[PlanChangeOut]
    can_propose: bool
    why_not: str | None = Field(description="Why a new one can't be proposed now.")


_ID = "5b1c7f2e-3d4a-4e6b-9c8d-7a6b5c4d3e2f"
_MID = "3c2b1a09-8f7e-4d6c-b5a4-1e2d3c4b5a60"
EX_PLAN_CHANGE: dict[str, Any] = {
    "id": _ID,
    "kind": "EXTEND_MILESTONE",
    "status": "PENDING",
    "milestone_id": _MID,
    "milestone_name": "Checkout",
    "description": "Add bKash next to card payments at checkout.",
    "added_deliverables": [{"id": "d3", "text": "bKash payment option"}],
    "added_criteria": [{"id": "c4", "text": "A bKash payment completes in the test account."}],
    "extra_days": 4,
    "extra_paisa": 0,
    "name": None,
    "duration_days": None,
    "revisions_included": None,
    "proposed_by": "Nadia Rahman",
    "by_client": True,
    "created_at": "2026-12-21T06:00:00Z",
    "respond_by": "2026-12-24T06:00:00Z",
    "responded_by": None,
    "responded_at": None,
    "response_note": None,
    "agreement_version": None,
    "can_answer": False,
    "can_withdraw": True,
}
