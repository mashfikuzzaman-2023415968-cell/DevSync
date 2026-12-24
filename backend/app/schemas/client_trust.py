"""Client trust on the wire (§25.3; D375–D378). No amounts, no per-review "would work again",
and nothing that names who opened a dispute."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field

from app.schemas.common import Page, StrictRequest
from app.schemas.tasks import PersonRef

ClientCategory = Literal["payment_reliability", "communication", "requirement_clarity", "fairness"]


class CategoryAverage(BaseModel):
    average: Decimal = Field(description="1–5 stars, weighted like the overall rating.")
    n: int


class PaymentCounts(BaseModel):
    on_time: int
    late: int
    pending: int
    disputed: int
    resolved: int


class ClientTrust(BaseModel):
    """The compact block of a client's record: search, project details, the bid sheet, and the
    head of the profile."""

    client_id: uuid.UUID
    new_client: bool
    stars: Decimal | None = Field(description="Smoothed for display (§9.14 rule 7).")
    review_count: int
    completed_projects: int
    payments: PaymentCounts
    payment_reliability_percent: int | None = Field(description="From 3 counted records.")
    open_payment_disputes: int
    would_work_again_percent: int | None = Field(description="From 3 answers.")
    would_work_again_answers: int


class ClientRecordOut(ClientTrust):
    name: str
    member_since: datetime
    categories: dict[ClientCategory, CategoryAverage]
    updated_at: datetime | None
    is_you: bool


class ReviewResponseOut(BaseModel):
    id: uuid.UUID
    body: str | None = Field(description="Null when an administrator hid it.")
    hidden_reason: str | None
    created_at: datetime


class ClientReviewOut(BaseModel):
    """One revealed review by a developer. `would_work_again` is never here (§25.3.4)."""

    id: uuid.UUID
    reviewer: PersonRef
    project_title: str
    submitted_at: datetime
    overall: int
    scores: dict[ClientCategory, int]
    comment: str | None
    hidden_reason: str | None = Field(description="Why an administrator hid the comment.")
    being_checked: bool = Field(description="Contested: it doesn't count until decided.")
    response: ReviewResponseOut | None
    can_respond: bool


class PaymentRecordOut(BaseModel):
    milestone_name: str
    kind: Literal["FUNDING", "RELEASE"]
    status: Literal["ON_TIME", "LATE", "PENDING", "DISPUTED", "RESOLVED_DISPUTE"]
    note: Literal["OVERDUE", "AUTO_RELEASED", "CHANGES_ASKED_LATE", "PAID_AFTER_DECISION"] | None
    due_at: datetime
    done_at: datetime | None


class ProjectPayments(BaseModel):
    """A completed project's records. No amounts: finished budgets stay private (D130, D181)."""

    project_id: uuid.UUID
    project_title: str
    completed_at: datetime
    records: list[PaymentRecordOut]


class TrustPoint(BaseModel):
    month: date
    stars: Decimal | None
    completed_projects: int
    on_time: int
    late: int
    open_payment_disputes: int
    would_work_again_percent: int | None


class TrustChange(BaseModel):
    at: datetime
    reason: str


class ClientTrustHistory(BaseModel):
    """The last 12 months: the values at the end of each month, and what changed them."""

    points: list[TrustPoint]
    changes: list[TrustChange]


class ReviewResponseIn(StrictRequest):
    body: str = Field(min_length=20, max_length=1000)


def _half(value: Decimal) -> Decimal:
    if value % Decimal("0.5") != 0:
        raise ValueError("Use steps of half a star.")
    return value


MinRating = Annotated[Decimal, Field(ge=1, le=5), AfterValidator(_half)]


class SearchPreferences(StrictRequest):
    """A developer's saved client filters (§25.3.7). They narrow only this developer's search."""

    client_min_rating: MinRating | None = None
    client_min_projects: int | None = Field(default=None, ge=0, le=50)
    client_no_open_disputes: bool = False
    include_new_clients: bool = True


_C = "1c2b3a4d-5e6f-4a70-8b9c-0d1e2f3a4b5c"
_P = "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a"
EX_TRUST: dict[str, Any] = {
    "client_id": _C, "new_client": False, "stars": "4.30", "review_count": 6,
    "completed_projects": 3,
    "payments": {"on_time": 9, "late": 1, "pending": 1, "disputed": 0, "resolved": 0},
    "payment_reliability_percent": 90, "open_payment_disputes": 0,
    "would_work_again_percent": 83, "would_work_again_answers": 6,
}  # fmt: skip
EX_PROFILE: dict[str, Any] = {
    **EX_TRUST,
    "name": "Rahim Uddin",
    "member_since": "2026-10-17T00:00:00Z",
    "categories": {
        "payment_reliability": {"average": "4.60", "n": 6},
        "fairness": {"average": "4.20", "n": 6},
    },
    "updated_at": "2026-12-21T06:00:00Z",
    "is_you": False,
}
EX_RESPONSE: dict[str, Any] = {
    "id": "7e6d5c4b-3a29-4180-9f8e-7d6c5b4a3f2e",
    "body": "Thank you. We now answer questions within one day.",
    "hidden_reason": None,
    "created_at": "2026-12-21T06:00:00Z",
}
EX_REVIEWS: dict[str, Any] = {
    "items": [
        {
            "id": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
            "reviewer": {"id": "6b5a4f3e-2d1c-4b0a-9f8e-7d6c5b4a3f2e", "name": "Arif Hossain"},
            "project_title": "Online ordering system",
            "submitted_at": "2026-12-01T06:00:00Z",
            "overall": 4,
            "scores": {"payment_reliability": 5, "requirement_clarity": 3, "fairness": 4},
            "comment": "Clear goals and paid on time.",
            "hidden_reason": None,
            "being_checked": False,
            "response": EX_RESPONSE,
            "can_respond": False,
        }
    ],
    "next_cursor": None,
}
EX_RECORDS: dict[str, Any] = {
    "items": [
        {
            "project_id": _P,
            "project_title": "Online ordering system",
            "completed_at": "2026-12-01T06:00:00Z",
            "records": [
                {
                    "milestone_name": "Database", "kind": "RELEASE", "status": "ON_TIME",
                    "note": None, "due_at": "2026-11-11T09:00:00Z",
                    "done_at": "2026-11-09T06:00:00Z",
                }
            ],
        }
    ],
    "next_cursor": None,
}  # fmt: skip
EX_TRUST_HISTORY: dict[str, Any] = {
    "points": [
        {
            "month": "2026-12-01", "stars": "4.30", "completed_projects": 3, "on_time": 9,
            "late": 1, "open_payment_disputes": 0, "would_work_again_percent": 83,
        }
    ],
    "changes": [{"at": "2026-12-01T06:00:00Z", "reason": "Project completed"}],
}  # fmt: skip
EX_PREFERENCES: dict[str, Any] = {
    "client_min_rating": "4.0",
    "client_min_projects": 1,
    "client_no_open_disputes": True,
    "include_new_clients": True,
}

ClientReviewPage = Page[ClientReviewOut]
PaymentRecordPage = Page[ProjectPayments]
