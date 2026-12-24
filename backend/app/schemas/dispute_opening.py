"""The opening form of a dispute (spec §25.6.3 item 2; policy 9.3; D379, D417)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from app.core.dispute_cases import RULES, wishes
from app.core.money_types import DisputeCategory
from app.schemas.common import StrictRequest

DESCRIPTION_MIN = 50
DESCRIPTION_MAX = 4000
REVIEW_DESCRIPTION_MAX = 2000  # it becomes the contest's reason (D269)
EventText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Description = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=DESCRIPTION_MIN, max_length=DESCRIPTION_MAX
    ),
]
WishText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class CaseEventIn(StrictRequest):
    """One thing that happened, with its day in Bangladesh."""

    date: date
    text: EventText


class CaseIn(StrictRequest):
    """Open a dispute. `respondent_id` names the other side where the category allows more than one
    person; otherwise the service knows who it is. `serious`: threats, harassment, fraud or a
    security risk; the case then skips direct resolution."""

    category: DisputeCategory
    project_id: uuid.UUID
    milestone_id: uuid.UUID | None = None
    review_id: uuid.UUID | None = None
    task_id: uuid.UUID | None = None
    respondent_id: uuid.UUID | None = None
    description: Description
    events: list[CaseEventIn] = Field(min_length=1, max_length=20)
    requested_outcome: str = Field(min_length=1, max_length=40)
    requested_text: WishText | None = None
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    serious: bool = False

    @model_validator(mode="after")
    def _fits_its_category(self) -> CaseIn:
        if RULES[self.category].needs_milestone and self.milestone_id is None:
            raise ValueError("Name the milestone.")
        review = self.category is DisputeCategory.UNFAIR_REVIEW
        if review != (self.review_id is not None):
            raise ValueError("Name the review." if review else "Only a review dispute names one.")
        if review and len(self.description) > REVIEW_DESCRIPTION_MAX:
            raise ValueError("Describe a review dispute in at most 2000 characters.")
        if self.requested_outcome not in wishes(self.category):
            raise ValueError("Choose one of the results this kind of dispute can have.")
        if self.requested_outcome == "OTHER" and self.requested_text is None:
            raise ValueError("Say in words what you ask for.")
        return self
