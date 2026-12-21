"""Disputes for their parties and for admins (spec §10.2 Disputes and Admin, §13.5 screens 27, 42,
49; D266–D269, D284, D291–D293).

Role-shaped (the D130 pattern): a **party** (the opener, the other side, the member the case is
about) reads the claim, the statements and the reduced evidence; an **observer** (another
participant of the project) reads only that a dispute exists, its category and state, and the
outcome with the admin's reason; an **admin** reads everything, through `/admin/disputes`.
Every text limit is declared with `max_length` so it is refused as sent (D222 item 10).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StrictInt, model_validator

from app.core.money_types import DisputeCategory, DisputeStatus
from app.schemas.common import StrictRequest

OutcomeName = Literal[
    "RELEASE_FULL", "PARTIAL", "REFUND", "REQUEST_REVISION", "NEW_SPLIT", "REMOVE_REVIEW",
    "KEEP_REVIEW", "CLAIM_REJECTED", "NO_ACTION",
]  # fmt: skip
# `money_types.EvidenceKind`, spelled out: a task's evidence has an enum of the same name and the
# API document would rename both. A unit test compares the two.
EvidenceKindName = Literal[
    "REQUIREMENTS", "SUBMISSIONS", "REVISIONS", "DISCUSSION", "APPROVALS", "TASK_BOARD",
    "CHECKINS", "SPLIT", "REVIEW", "GITHUB", "AGREEMENT", "PAYMENTS",
]  # fmt: skip
Side = Literal["OPENER", "RESPONDENT", "SUBJECT"]
Paisa = Annotated[int, Field(json_schema_extra={"format": "int64"})]
DecisionReason = Annotated[str, Field(min_length=20, max_length=2000)]
BP_TOTAL = 10_000


class StatementIn(StrictRequest):
    """A party's statement during the evidence window (D266): text and up to ten files already
    in the project (uploaded in the workspace's Files tab while the project is in progress)."""

    body: str = Field(min_length=1, max_length=4000)
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


class StatementOut(BaseModel):
    id: uuid.UUID
    author: str
    side: Side | None  # None: an admin's note never appears here; kept for the schema's clarity
    mine: bool
    body: str
    # None when hidden from the reader (the reviewer of an UNFAIR_REVIEW case, D226).
    file_ids: list[uuid.UUID] | None
    created_at: datetime


class EvidenceTab(BaseModel):
    kind: EvidenceKindName
    captured: bool
    total: int = Field(ge=0)
    truncated: bool


class DisputeEvidenceOut(BaseModel):
    """One evidence snapshot (D293): items as captured at opening, reduced for parties."""

    kind: EvidenceKindName
    as_of: datetime | None
    source: Literal["OPENING", "MIGRATION"] | None
    total: int = Field(ge=0)
    truncated: bool
    note: str | None
    items: list[dict[str, Any]]


class OutcomeOut(BaseModel):
    """The decision as every participant reads it: what, the share released and the reason."""

    kind: OutcomeName
    release_bp: int | None = Field(default=None, ge=0, le=10_000)
    reason: str
    decided_at: datetime


class DisputeView(BaseModel):
    """`GET /disputes/{id}`: a party's view, or an observer's (no claim, statements or
    evidence)."""

    view: Literal["PARTY", "OBSERVER"]
    id: uuid.UUID
    project_id: uuid.UUID
    project_title: str
    milestone_id: uuid.UUID | None
    milestone_name: str | None
    review_id: uuid.UUID | None
    category: DisputeCategory
    status: DisputeStatus
    origin: Literal["PARTY", "CANCELLATION"]
    side: Side | None
    opener: str
    respondent: str
    subject: str | None
    claim: str | None
    requested_outcome: str | None
    evidence_deadline: datetime | None
    statements: list[StatementOut]
    statements_left: int = Field(ge=0)
    evidence: list[EvidenceTab]
    outcome: OutcomeOut | None
    your_amount_paisa: Paisa | None  # a party's own share of a money decision
    blocks_project: bool
    can_post_statement: bool
    can_withdraw: bool
    created_at: datetime
    server_time: datetime


class DisputeListItem(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_title: str
    milestone_name: str | None
    category: DisputeCategory
    status: DisputeStatus
    side: Side | None
    evidence_deadline: datetime | None
    created_at: datetime
    resolved_at: datetime | None


class DisputeList(BaseModel):
    items: list[DisputeListItem]
    open_count: int = Field(ge=0)
    next_cursor: str | None


# --------------------------------------------------------------------------- admins


class DecisionShareIn(StrictRequest):
    member_id: uuid.UUID
    share_bp: StrictInt = Field(ge=0, le=10_000)


class ResolveIn(StrictRequest):
    """An admin's decision (§13.5 screen 49, D268). `release_bp` for PARTIAL (1–9 999); `shares`
    for NEW_SPLIT, or with RELEASE_FULL / PARTIAL as a MEMBER_LEFT case's new split (Σ 10 000);
    `preview_hash` from `POST /admin/disputes/{id}/preview` (D291), required to resolve."""

    outcome: OutcomeName
    release_bp: StrictInt | None = Field(default=None, ge=1, le=9_999)
    shares: list[DecisionShareIn] | None = Field(default=None, min_length=1, max_length=20)
    reason: DecisionReason
    preview_hash: str | None = Field(default=None, min_length=64, max_length=64,
                                     pattern=r"^[0-9a-f]{64}$")  # fmt: skip

    @model_validator(mode="after")
    def _parameters(self) -> ResolveIn:
        if self.outcome == "PARTIAL" and self.release_bp is None:
            raise ValueError("A partial release needs its percentage (release_bp).")
        if self.outcome != "PARTIAL" and self.release_bp is not None:
            raise ValueError("Only a partial release takes a percentage.")
        if self.outcome == "NEW_SPLIT" and not self.shares:
            raise ValueError("A new split needs the members' shares.")
        if self.shares is not None:
            if self.outcome not in ("NEW_SPLIT", "RELEASE_FULL", "PARTIAL"):
                raise ValueError("Shares go with a new split only.")
            if sum(s.share_bp for s in self.shares) != BP_TOTAL:
                raise ValueError("The shares must add up to 100 %.")
            if len({s.member_id for s in self.shares}) != len(self.shares):
                raise ValueError("Each member appears once.")
        return self


class Posting(BaseModel):
    """One ledger entry the decision would write (account, who, paisa)."""

    account: Literal["ESCROW", "MEMBER", "CLIENT"]
    user_id: uuid.UUID | None
    name: str
    amount_paisa: Paisa


class StateChange(BaseModel):
    entity: Literal["DISPUTE", "MILESTONE", "ESCROW", "SUBMISSION", "SPLIT", "REVIEW", "PROJECT"]
    before: str
    after: str


class PreviewOut(BaseModel):
    outcome: OutcomeName
    postings: list[Posting]
    changes: list[StateChange]
    released_paisa: Paisa
    refund_paisa: Paisa
    preview_hash: str


class AdminDisputeItem(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_title: str
    milestone_name: str | None
    category: DisputeCategory
    status: DisputeStatus
    origin: Literal["PARTY", "CANCELLATION"]
    opener: str
    amount_paisa: Paisa | None
    evidence_deadline: datetime | None
    created_at: datetime


class AdminDisputeList(BaseModel):
    items: list[AdminDisputeItem]
    total: int = Field(ge=0)
    next_cursor: str | None


class SplitMember(BaseModel):
    member_id: uuid.UUID
    name: str
    proposed_share_bp: int | None


class AdminStatement(BaseModel):
    id: uuid.UUID
    author: str
    side: Side | None
    body: str
    file_ids: list[uuid.UUID]
    created_at: datetime


class AdminDisputeDetail(BaseModel):
    """`GET /admin/disputes/{id}`: the whole case for the decision (screen 49)."""

    id: uuid.UUID
    project_id: uuid.UUID
    project_title: str
    project_status: str
    milestone_id: uuid.UUID | None
    milestone_name: str | None
    milestone_status: str | None
    review_id: uuid.UUID | None
    category: DisputeCategory
    status: DisputeStatus
    origin: Literal["PARTY", "CANCELLATION"]
    opener: str
    respondent: str
    subject: str | None
    claim: str
    requested_outcome: str
    amount_paisa: Paisa | None
    escrow_status: str | None
    evidence_deadline: datetime | None
    statements: list[AdminStatement]
    evidence: list[EvidenceTab]
    allowed_outcomes: list[OutcomeName]
    split_members: list[SplitMember]
    new_split_note: str | None
    outcome: OutcomeOut | None
    can_decide: bool
    cannot_decide_reason: str | None
    created_at: datetime
    server_time: datetime


EX_STATEMENT_IN = {"body": "The screens match the approved designs; see the review notes.",
                   "file_ids": []}  # fmt: skip
EX_RESOLVE_IN = {
    "outcome": "PARTIAL",
    "release_bp": 6000,
    "reason": "Most of the agreed screens were delivered; two were missing their filters.",
    "preview_hash": "0" * 64,
}
