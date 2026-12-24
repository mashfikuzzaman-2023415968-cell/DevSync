"""A case opened from Phase 14, as its parties, the project's other participants and admins read
it (spec §25.6.3, §25.6.7, §25.10; policy 14.1–14.3).

`process` holds what the five stages add. It is null for a case that keeps the earlier process and
for an observer, who reads only that the case exists, its stage and, once it is over, its result.
Private notes, assignments and what stops an admin from handling the case are for admins only."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.dispute_process import (
    AppealOut,
    AssignmentOut,
    CaseSanction,
    DecisionOut,
    InfoRequestOut,
    NoteOut,
    OfferOut,
)
from app.schemas.disputes import (
    AdminDisputeDetail,
    DisputeView,
    OutcomeName,
    Paisa,
    SplitMember,
)


class CaseEvent(BaseModel):
    date: str
    text: str


class CaseProcess(BaseModel):
    """What a party reads and may do now."""

    events: list[CaseEvent]
    requested_text: str | None
    # None when hidden from the reader (the reviewer in a review dispute, D226).
    file_ids: list[uuid.UUID] | None
    offers: list[OfferOut]
    offer_outcomes: list[OutcomeName]
    split_members: list[SplitMember]
    questions: list[InfoRequestOut]  # addressed to the reader
    decisions: list[DecisionOut]
    appeals: list[AppealOut]
    accepted_by: list[str]
    you_accepted: bool
    waiting_to_run: bool  # the decision is carried out after the appeal window or the appeal
    can_offer: bool
    can_escalate: bool
    can_accept: bool
    can_appeal: bool
    closed_at: datetime | None
    closing_note: str | None


class CaseView(DisputeView):
    process: CaseProcess | None


class CasePerson(BaseModel):
    user_id: uuid.UUID
    name: str
    side: str
    is_client: bool


class NamedAdmin(BaseModel):
    user_id: uuid.UUID
    name: str
    senior: bool


class PolicySectionRef(BaseModel):
    id: str
    heading: str


class AgreementTermRef(BaseModel):
    """What a decision or a statement can cite: a term of the agreement by its key, or a
    deliverable or criterion as `m<milestone>.<id>`."""

    key: str
    text: str


class AdminCaseProcess(BaseModel):
    events: list[CaseEvent]
    requested_text: str | None
    file_ids: list[uuid.UUID]
    offers: list[OfferOut]
    questions: list[InfoRequestOut]
    decisions: list[DecisionOut]
    sanctions: list[CaseSanction]  # active ones of this case, the protective ones included
    can_ban: bool
    appeals: list[AppealOut]
    accepted_by: list[str]
    notes: list[NoteOut]
    assignments: list[AssignmentOut]
    assigned_to: NamedAdmin | None
    assigned_to_me: bool
    you_are_senior: bool
    senior_review: bool
    conflict: str | None  # why this admin can't take, decide or review the case
    eligible_admins: list[NamedAdmin]  # for a senior admin who assigns
    people: list[CasePerson]
    policy_sections: list[PolicySectionRef]
    agreement_terms: list[AgreementTermRef]
    linked_dispute_id: uuid.UUID | None
    linked_cases: list[uuid.UUID]
    held_until: datetime | None
    waiting_to_run: bool
    final_decision: bool  # an appeal sent the case back: the next decision can't be appealed
    closing_blocked_by: list[str]
    can_claim: bool
    can_assign: bool
    can_investigate: bool
    can_decide_now: bool
    can_close: bool
    can_claim_appeal: bool
    can_decide_appeal: bool
    closed_at: datetime | None
    closing_note: str | None


class AdminCaseDetail(AdminDisputeDetail):
    process: AdminCaseProcess | None


class DisputeOverview(BaseModel):
    """`GET /admin/disputes/overview` (§25.6.7), computed on read."""

    total: int = Field(ge=0)
    open: int = Field(ge=0)
    pending_responses: int = Field(ge=0)
    under_investigation: int = Field(ge=0)
    awaiting_appeal: int = Field(ge=0)
    resolved_30_days: int = Field(ge=0)
    resolved_total: int = Field(ge=0)
    average_days: float | None  # opening to the end, over the last 90 days
    median_days: float | None
    unassigned: int = Field(ge=0)
    senior_review: int = Field(ge=0)
    overdue: int = Field(ge=0)
    mine: int = Field(ge=0)


class TemplateOut(BaseModel):
    key: str
    situation: str
    finding: str
    decision: str
    reason: str


class TemplateList(BaseModel):
    items: list[TemplateOut]


class AppealQueueItem(BaseModel):
    id: uuid.UUID
    dispute_id: uuid.UUID
    project_title: str
    category: str
    appellant: str
    status: str
    amount_paisa: Paisa | None
    reviewer: str | None
    conflict: str | None
    created_at: datetime


class AppealQueue(BaseModel):
    items: list[AppealQueueItem]
    total: int = Field(ge=0)
    next_cursor: str | None


class OfferList(BaseModel):
    items: list[OfferOut]


class AppealList(BaseModel):
    items: list[AppealOut]


class NoteList(BaseModel):
    items: list[NoteOut]
