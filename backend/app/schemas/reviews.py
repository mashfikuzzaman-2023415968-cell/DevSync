"""Reviews, contests and client reputation on the wire (spec §10.2, §10.4; D224–D247).

Requests are `StrictRequest` (unknown fields such as `weight`, `flags`, `status`, `visibility` or
`reviewer_id` are a 422: mass assignment, §14.5). `scores` is a typed object per kind with every
category required and each an integer 1–5 (D224): never a free-form map. A float, a string, a
boolean, 0 or 6, a missing category or another kind's category is a 422 (D179).

Responses never carry a hidden review of someone else (D225), and participants' weight
explanations are neutral about integrity flags (D229).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool, StrictInt

from app.core.review_types import ContestStatus, ReviewKind, ReviewStatus, ReviewVisibility
from app.schemas.common import StrictRequest
from app.schemas.tasks import PersonRef

Stars = Annotated[StrictInt, Field(ge=1, le=5)]
Comment = Annotated[str, Field(max_length=2000)]


class ClientToDevScores(StrictRequest):
    communication: Stars
    quality: Stars
    timeliness: Stars


class DevToDevScores(StrictRequest):
    collaboration: Stars
    reliability: Stars
    help: Stars


class DevToClientScores(StrictRequest):
    payment_reliability: Stars
    communication: Stars
    requirement_clarity: Stars
    fairness: Stars


class _ReviewIn(StrictRequest):
    reviewee_id: uuid.UUID
    overall: Stars
    comment: Comment | None = None


class ClientToDevReviewIn(_ReviewIn):
    """The client reviews a developer."""

    kind: Literal["CLIENT_TO_DEV"]
    scores: ClientToDevScores


class DevToDevReviewIn(_ReviewIn):
    """A developer reviews a teammate."""

    kind: Literal["DEV_TO_DEV"]
    scores: DevToDevScores


class DevToClientReviewIn(_ReviewIn):
    """A developer reviews the client."""

    kind: Literal["DEV_TO_CLIENT"]
    scores: DevToClientScores
    # Shown only as a percentage over at least three answers (§25.3.4).
    would_work_again: StrictBool


# A plain union: each variant's `kind` is a distinct literal and unknown fields are forbidden, so
# exactly one variant matches. (A pydantic discriminator can't be used with `StrictRequest`'s
# before-validator on every field.)
ReviewIn = ClientToDevReviewIn | DevToDevReviewIn | DevToClientReviewIn


class PendingReview(BaseModel):
    """A review the caller still owes."""

    reviewee: PersonRef
    kind: ReviewKind
    categories: list[str]
    can_review: bool


class ReviewStatusOut(BaseModel):
    """`GET /projects/{id}/reviews/pending` (D247): the window, "N of M submitted" and what the
    caller still owes."""

    project_id: uuid.UUID
    project_status: str
    opens_at: datetime | None
    closes_at: datetime | None
    revealed: bool
    revealed_at: datetime | None
    submitted_count: int
    expected_count: int
    pending: list[PendingReview]
    my_submitted_count: int
    my_expected_count: int


class ReviewOut(BaseModel):
    """One review as the caller may see it: their own (any time) or a revealed one."""

    id: uuid.UUID
    project_id: uuid.UUID
    kind: ReviewKind
    reviewer: PersonRef
    reviewee: PersonRef
    scores: dict[Literal[
        "communication", "quality", "timeliness", "collaboration", "reliability", "help",
        "payment_reliability", "requirement_clarity", "fairness",
    ], int]  # fmt: skip
    overall: int
    comment: str | None
    comment_hidden_reason: str | None = None  # an administrator hid it (§25.3.5)
    visibility: ReviewVisibility
    status: ReviewStatus
    submitted_at: datetime
    # The weight the review counts with (0–1) and why, in plain words (D229); null before the
    # project's reputation update has weighed it.
    weight: Decimal | None
    weight_reasons: list[str]
    mine: bool
    about_me: bool
    can_contest: bool
    contest_deadline: datetime | None
    contest_status: ContestStatus | None


class ReviewList(BaseModel):
    """`GET /projects/{id}/reviews`: before reveal only the caller's own reviews; after, every
    revealed review, ordered by reviewee name then id (D241)."""

    revealed: bool
    items: list[ReviewOut]


class ContestIn(StrictRequest):
    """The reviewee contests a revealed review about them (D226)."""

    reason: str = Field(min_length=20, max_length=2000)
    evidence_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


class ContestOut(BaseModel):
    id: uuid.UUID
    review_id: uuid.UUID
    status: ContestStatus
    reason: str
    evidence_ids: list[uuid.UUID]
    created_at: datetime


class ClientRatingSummary(BaseModel):
    """The client rating shown on project details (screen 11, D231): no ids, no rates."""

    new_client: bool
    rating_display: Decimal | None
    completed_projects: int


class ClientReputationOut(BaseModel):
    """`GET /clients/{id}/reputation` (D231): safe fields only. `rating_display` is the
    Bayesian-smoothed rating in stars (§9.14 rule 7, display only); null for a new client."""

    client_id: uuid.UUID
    new_client: bool
    rating_display: Decimal | None
    completed_projects: int
    on_time_approval_rate: Decimal | None
    dispute_rate: Decimal | None


# --------------------------------------------------------------------------- examples (§10.4)

_P = "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a"
_DEV = {"id": "6b5a4f3e-2d1c-4b0a-9f8e-7d6c5b4a3f2e", "name": "Arif Hossain"}
_CLIENT = {"id": "1c2b3a4d-5e6f-4a70-8b9c-0d1e2f3a4b5c", "name": "Rahim Chowdhury"}
EX_REVIEW_IN = {
    "kind": "CLIENT_TO_DEV",
    "reviewee_id": _DEV["id"],
    "scores": {"communication": 4, "quality": 5, "timeliness": 4},
    "overall": 4,
    "comment": "Clear updates every week and careful work.",
}
EX_REVIEW = {
    "id": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
    "project_id": _P,
    "kind": "CLIENT_TO_DEV",
    "reviewer": _CLIENT,
    "reviewee": _DEV,
    "scores": {"communication": 4, "quality": 5, "timeliness": 4},
    "overall": 4,
    "comment": "Clear updates every week and careful work.",
    "visibility": "HIDDEN",
    "status": "ACTIVE",
    "submitted_at": "2026-12-01T06:00:00Z",
    "weight": None,
    "weight_reasons": [],
    "mine": True,
    "about_me": False,
    "can_contest": False,
    "contest_deadline": None,
    "contest_status": None,
}
EX_REVIEW_LIST = {"revealed": False, "items": [EX_REVIEW]}
EX_REVIEW_STATUS = {
    "project_id": _P,
    "project_status": "REVIEW_WINDOW",
    "opens_at": "2026-12-01T06:00:00Z",
    "closes_at": "2026-12-08T06:00:00Z",
    "revealed": False,
    "revealed_at": None,
    "submitted_count": 3,
    "expected_count": 9,
    "pending": [
        {"reviewee": _DEV, "kind": "CLIENT_TO_DEV",
         "categories": ["communication", "quality", "timeliness"], "can_review": True},
    ],
    "my_submitted_count": 1,
    "my_expected_count": 2,
}  # fmt: skip
EX_CONTEST_IN = {
    "reason": "The milestone was late because the client changed the requirements twice.",
    "evidence_ids": [],
}
EX_CONTEST = {
    "id": "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e",
    "review_id": EX_REVIEW["id"],
    "status": "OPEN",
    "reason": EX_CONTEST_IN["reason"],
    "evidence_ids": [],
    "created_at": "2026-12-09T06:00:00Z",
}
EX_CLIENT_REPUTATION = {
    "client_id": _CLIENT["id"],
    "new_client": False,
    "rating_display": "4.30",
    "completed_projects": 3,
    "on_time_approval_rate": "0.9000",
    "dispute_rate": "0.0000",
}
