"""Project agreements (spec §25.5.1–2, D370): the stored terms, what people read, and the client's
edits while bidding is open.

`AgreementTerms` is the shape that is hashed; `alembic/versions/0021_fair_work.py` writes the same
one for older projects. A new field needs a default, so an old version still reads.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.fair_work_types import Confidentiality, IpOwnership, PortfolioUse
from app.schemas.common import StrictRequest

MAX_ITEMS = 10
DeliverableText = Annotated[str, Field(min_length=5, max_length=200)]
CriterionText = Annotated[str, Field(min_length=10, max_length=300)]
ItemId = Annotated[str, Field(pattern=r"^[dc][1-9][0-9]{0,3}$")]
RevisionsIncluded = Annotated[int, Field(ge=0, le=5)]
ResponseHours = Literal[24, 48, 72]
ReviewDays = Annotated[int, Field(ge=2, le=7)]
FundingDays = Annotated[int, Field(ge=1, le=7)]
NoticeDays = Annotated[int, Field(ge=0, le=7)]


class AgreementItem(BaseModel):
    """One numbered deliverable (`d1`) or acceptance criterion (`c1`); an id is never reused."""

    id: str
    text: str


class AgreementMilestone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    name: str
    description: str
    share_bp: int
    gross_paisa: int
    change_order: bool
    duration_days: int
    finish_day: int | None = Field(description="Planned last day, counted from the start.")
    deliverables: list[AgreementItem]
    acceptance_criteria: list[AgreementItem]
    revisions_included: int


class AgreementTerms(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    description: str
    scope: str
    client_provides: str
    budget_paisa: int
    platform_fee_bp: int
    start_date: date | None
    deadline_days: int
    review_days: int
    funding_days: int
    auto_approve_days: int
    response_hours: int
    notice_days: int
    ip_ownership: IpOwnership
    source_code_included: bool
    portfolio_use: PortfolioUse
    confidentiality: Confidentiality
    return_or_delete_on_end: bool
    confidentiality_notes: str
    extra_terms: str
    policy_version: int
    # Which text of `core/agreement_text.py` goes with it; versions from the migration are 1.
    standard_terms: int = 1
    milestones: list[AgreementMilestone]


class StandardTerm(BaseModel):
    key: str
    heading: str
    text: str


class AgreementPerson(BaseModel):
    """Someone who accepted, or still has to."""

    user_id: uuid.UUID
    name: str
    role: str
    accepted_at: datetime | None = None


class AgreementVersionRow(BaseModel):
    version: int
    status: str
    legacy: bool
    reason: str | None
    changed: list[str] = Field(description="What differs from the version before, in words.")
    created_at: datetime
    accepted_at: datetime | None


class AgreementOut(BaseModel):
    """One version of a project's agreement. `accepted_by` and `waiting_for` are empty for a
    developer who only bids: who is in the team isn't theirs to see."""

    project_id: uuid.UUID
    version: int
    current: bool
    status: str
    legacy: bool
    reason: str | None
    changed: list[str]
    sha256: str
    created_at: datetime
    accepted_at: datetime | None
    terms: AgreementTerms
    standard_terms: list[StandardTerm]
    accepted_by: list[AgreementPerson]
    waiting_for: list[AgreementPerson]
    you_accepted: bool
    can_accept: bool
    can_edit: bool


class AgreementVersions(BaseModel):
    items: list[AgreementVersionRow]


class AgreementAcceptIn(StrictRequest):
    """The version on the screen; a newer one is a 409, so nobody accepts terms they didn't see."""

    version: int = Field(ge=1, le=100_000)


# --------------------------------------------------------------------------- what the client sets


class ProjectTermsIn(StrictRequest):
    """The project-level terms, all optional: left out, a draft keeps what it has (a new one
    starts with the defaults of the settings)."""

    client_provides: str | None = Field(default=None, max_length=1000)
    response_hours: ResponseHours | None = None
    review_days: ReviewDays | None = None
    funding_days: FundingDays | None = None
    notice_days: NoticeDays | None = None
    ip_ownership: IpOwnership | None = None
    source_code_included: bool | None = None
    portfolio_use: PortfolioUse | None = None
    confidentiality: Confidentiality | None = None
    return_or_delete_on_end: bool | None = None
    confidentiality_notes: str | None = Field(default=None, max_length=1000)
    extra_terms: str | None = Field(default=None, max_length=2000)


class DeliverableIn(StrictRequest):
    """An item to keep (its id) or a new one (no id: the server gives the next number)."""

    id: ItemId | None = None
    text: DeliverableText


class CriterionIn(StrictRequest):
    id: ItemId | None = None
    text: CriterionText


class MilestoneTermsIn(StrictRequest):
    id: uuid.UUID
    deliverables: list[DeliverableIn] | None = Field(default=None, min_length=1, max_length=10)
    acceptance_criteria: list[CriterionIn] | None = Field(default=None, min_length=1, max_length=10)
    revisions_included: RevisionsIncluded | None = None


class AgreementEditIn(ProjectTermsIn):
    """Change the agreement while bidding is open: a new version, and the bidders are told."""

    reason: str = Field(min_length=5, max_length=500, description="What changed and why.")
    milestones: list[MilestoneTermsIn] = Field(default_factory=list, max_length=300)

    @model_validator(mode="after")
    def _each_milestone_once(self) -> AgreementEditIn:
        ids = [m.id for m in self.milestones]
        if len(set(ids)) != len(ids):
            raise ValueError("Each milestone once.")
        return self


_MID = "3c2b1a09-8f7e-4d6c-b5a4-1e2d3c4b5a60"
_UID = "5f0c6c1e-2a43-4d9b-9a53-0a1f5a1b2c3d"
_CLIENT = {
    "user_id": _UID,
    "name": "Nadia Rahman",
    "role": "CLIENT",
    "accepted_at": "2026-12-21T06:00:00Z",
}
EX_AGREEMENT: dict[str, Any] = {
    "project_id": "7a0f6b2c-1d3e-4f5a-8b6c-9d0e1f2a3b4c",
    "version": 1,
    "current": True,
    "status": "PROPOSED",
    "legacy": False,
    "reason": None,
    "changed": [],
    "sha256": "0" * 64,
    "created_at": "2026-12-21T06:00:00Z",
    "accepted_at": None,
    "terms": {
        "title": "Online ordering system",
        "description": "Menu, cart, checkout and an admin dashboard.",
        "scope": "A web app where customers order and pay, and staff follow each order.",
        "client_provides": "Menu photos and the payment test account.",
        "budget_paisa": 12_000_000,
        "platform_fee_bp": 500,
        "start_date": "2027-01-04",
        "deadline_days": 30,
        "review_days": 5,
        "funding_days": 3,
        "auto_approve_days": 7,
        "response_hours": 48,
        "notice_days": 2,
        "ip_ownership": "CLIENT_ON_FULL_PAYMENT",
        "source_code_included": True,
        "portfolio_use": "ALLOWED",
        "confidentiality": "STANDARD",
        "return_or_delete_on_end": True,
        "confidentiality_notes": "",
        "extra_terms": "",
        "policy_version": 1,
        "standard_terms": 1,
        "milestones": [
            {
                "id": _MID,
                "name": "Checkout",
                "description": "Cart and payment.",
                "share_bp": 2500,
                "gross_paisa": 3_000_000,
                "change_order": False,
                "duration_days": 7,
                "finish_day": 7,
                "deliverables": [{"id": "d1", "text": "Checkout page"}],
                "acceptance_criteria": [
                    {"id": "c1", "text": "A card payment completes in the test account."}
                ],
                "revisions_included": 2,
            }
        ],
    },
    "standard_terms": [
        {"key": "refunds", "heading": "Refunds", "text": "Approved work stays paid."}
    ],
    "accepted_by": [_CLIENT],
    "waiting_for": [],
    "you_accepted": True,
    "can_accept": False,
    "can_edit": True,
}
EX_VERSIONS: dict[str, Any] = {
    "items": [
        {
            "version": 2,
            "status": "PROPOSED",
            "legacy": False,
            "reason": "Longer review time.",
            "changed": ["Review time"],
            "created_at": "2026-12-22T06:00:00Z",
            "accepted_at": None,
        }
    ]
}
