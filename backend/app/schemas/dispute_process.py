"""Settlement offers, the investigation, decisions and appeals (spec §25.6.3–25.6.6; D381–D385)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.core.fair_work_types import (
    AppealPart,
    AppealResult,
    FindingAgainst,
    SanctionKind,
    SanctionScope,
    SanctionStatus,
)
from app.schemas.common import StrictRequest
from app.schemas.disputes import OutcomeIn, Paisa, TermKey
from app.schemas.sanctions import DecisionSanctionIn

AGREED_WORDS_MIN = 20
HASH = r"^[0-9a-f]{64}$"
Hash = Annotated[str, StringConstraints(pattern=HASH, min_length=64, max_length=64)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=500)]
# Policy 9.4's nine checks; a decision needs all of them.
CHECKS = (
    "agreement", "deliverables", "task_history", "messages", "payments",
    "revisions_and_approvals", "party_evidence", "policy_provisions", "reasoning",
)  # fmt: skip
SectionId = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,2}(\.[0-9]{1,2}){0,2}$")]


# --------------------------------------------------------------------------- offers


class NamedShare(BaseModel):
    name: str
    share_bp: int


class ListedCriterion(BaseModel):
    criterion_id: str
    explanation: str


class CaseSanction(BaseModel):
    """A sanction as a decision recorded it. A party reads only their own; admins read all."""

    id: uuid.UUID
    name: str
    kind: SanctionKind
    scopes: list[SanctionScope]
    ends_at: datetime | None
    status: SanctionStatus | None = None
    protective: bool = False


class OutcomeFacts(BaseModel):
    """What an offer or a decision does, in the reader's terms: another member's pay stays between
    that member and the team (D220)."""

    kind: str  # an outcome's key, or RETURNED for a case an appeal sent back
    release_bp: int | None = None
    extra_days: int | None = None
    due_date: str | None = None
    released_paisa: Paisa = 0
    refund_paisa: Paisa = 0
    your_amount_paisa: Paisa | None = None
    shares: list[NamedShare] = Field(default_factory=list)
    unmet_criteria: list[ListedCriterion] = Field(default_factory=list)


class OfferPreviewIn(StrictRequest):
    outcome: OutcomeIn


class OfferIn(StrictRequest):
    """A settlement one side offers the other. `preview_hash` from the preview: what is offered is
    what was shown."""

    outcome: OutcomeIn
    message: str = Field(default="", max_length=1000)
    preview_hash: Hash

    @model_validator(mode="after")
    def _words(self) -> OfferIn:
        if self.outcome.kind == "NO_ACTION" and len(self.message.strip()) < AGREED_WORDS_MIN:
            raise ValueError("Say what you both agree on, in at least 20 characters.")
        return self


class OfferOut(BaseModel):
    id: uuid.UUID
    offered_by: str
    mine: bool
    outcome: OutcomeFacts
    message: str
    status: Literal["OPEN", "ACCEPTED", "DECLINED", "WITHDRAWN", "LAPSED"]
    created_at: datetime
    responded_at: datetime | None


# --------------------------------------------------------------------------- investigation


class ClaimIn(StrictRequest):
    """§25.6.3: "I have no personal relationship with either party, no financial interest in the
    outcome, did not take part in this project and have no other conflict of interest"."""

    no_conflict: Literal[True]


class AssignIn(StrictRequest):
    admin_id: uuid.UUID


class CaseReasonIn(StrictRequest):
    reason: Reason


class InfoRequestIn(StrictRequest):
    addressed_to: uuid.UUID
    question: str = Field(min_length=20, max_length=1000)


class InfoRequestOut(BaseModel):
    id: uuid.UUID
    addressed_to: uuid.UUID
    addressed_name: str
    question: str
    due_at: datetime
    status: Literal["OPEN", "ANSWERED", "LAPSED"]
    answered_statement_id: uuid.UUID | None
    created_at: datetime


class NoteIn(StrictRequest):
    body: str = Field(min_length=1, max_length=4000)


class NoteOut(BaseModel):
    id: uuid.UUID
    author: str
    body: str
    created_at: datetime


class AssignmentOut(BaseModel):
    admin: str
    action: Literal["CLAIMED", "ASSIGNED", "RECUSED", "RELEASED"]
    reason: str | None
    at: datetime


class CloseIn(StrictRequest):
    note: str = Field(min_length=1, max_length=200)


class EvidenceRef(StrictRequest):
    """One item the decision weighed: a snapshot tab, a statement or a file of this case."""

    kind: Literal["SNAPSHOT", "STATEMENT", "FILE"]
    ref: str = Field(min_length=1, max_length=64)
    note: str = Field(default="", max_length=300)


class MisconductIn(StrictRequest):
    """An item judged fabricated opens a separate case against the person who submitted it."""

    respondent_id: uuid.UUID
    item: EvidenceRef
    description: str = Field(min_length=50, max_length=2000)


# --------------------------------------------------------------------------- decisions


class RecordIn(StrictRequest):
    """The parts every decision record has (policy 9.5)."""

    template_key: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,60}$", max_length=60)
    summary: str = Field(min_length=20, max_length=2000)
    terms_cited: list[TermKey] = Field(default_factory=list, max_length=50)
    evidence_considered: list[EvidenceRef] = Field(min_length=1, max_length=50)
    policy_sections: list[SectionId] = Field(min_length=1, max_length=50)
    checklist: dict[str, bool] = Field(max_length=len(CHECKS))
    findings: str = Field(min_length=20, max_length=4000)
    finding_against: FindingAgainst
    finding_subjects: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    explanation: str = Field(min_length=50, max_length=4000)

    @model_validator(mode="after")
    def _complete(self) -> RecordIn:
        if set(self.checklist) != set(CHECKS) or not all(self.checklist.values()):
            raise ValueError("Go through all nine checks before deciding.")
        if (self.finding_against is FindingAgainst.NONE) != (not self.finding_subjects):
            raise ValueError("Name who the finding is about, or choose nobody.")
        return self


def _one_each(sanctions: list[DecisionSanctionIn], subjects: list[uuid.UUID]) -> None:
    people = [s.user_id for s in sanctions]
    if len(set(people)) != len(people):
        raise ValueError("Give each person one sanction.")
    if not set(people) <= set(subjects):
        raise ValueError("Only someone the finding is about can be sanctioned.")


class CaseDecisionIn(RecordIn):
    outcome: OutcomeIn
    preview_hash: Hash
    sanctions: list[DecisionSanctionIn] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _sanctioned(self) -> CaseDecisionIn:
        _one_each(self.sanctions, self.finding_subjects)
        return self


class DecisionPreviewIn(StrictRequest):
    outcome: OutcomeIn


class AppealIn(StrictRequest):
    parts: list[AppealPart] = Field(min_length=1, max_length=4)
    grounds: str = Field(min_length=50, max_length=4000)
    overlooked_evidence: str | None = Field(default=None, min_length=1, max_length=2000)
    procedural_issue: str | None = Field(default=None, min_length=1, max_length=2000)
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


class AppealDecisionIn(RecordIn):
    """CONFIRMED keeps the decision; MODIFIED and REVERSED carry a new outcome, previewed, or
    change only its sanctions; RETURNED sends the case to a different investigator, once. REVERSED
    and RETURNED end every sanction of the decision; MODIFIED ends those it names."""

    result: AppealResult
    outcome: OutcomeIn | None = None
    preview_hash: Hash | None = None
    sanctions: list[DecisionSanctionIn] = Field(default_factory=list, max_length=10)
    overturn_sanctions: list[uuid.UUID] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _new_outcome(self) -> AppealDecisionIn:
        changes = self.result in (AppealResult.MODIFIED, AppealResult.REVERSED)
        if (self.outcome is not None) != (self.preview_hash is not None):
            raise ValueError("A new result goes with its preview.")
        measures = bool(self.sanctions or self.overturn_sanctions)
        if not changes and (self.outcome is not None or measures):
            raise ValueError("Only a changed or reversed decision has a new result.")
        only_sanctions = self.result is AppealResult.MODIFIED and measures
        if changes and self.outcome is None and not only_sanctions:
            raise ValueError("A changed or reversed decision needs its new result and preview.")
        _one_each(self.sanctions, self.finding_subjects)
        return self


class DecisionOut(BaseModel):
    id: uuid.UUID
    kind: Literal["DECISION", "APPEAL"]
    decided_by: str | None  # admins only
    summary: str
    terms_cited: list[str]
    evidence_considered: list[EvidenceRef]
    policy_sections: list[str]
    findings: str
    finding_against: FindingAgainst
    finding_subjects: list[str]
    outcome: OutcomeFacts
    sanctions: list[CaseSanction]
    explanation: str
    appeal_result: AppealResult | None
    sha256: str
    created_at: datetime


class AppealOut(BaseModel):
    id: uuid.UUID
    dispute_id: uuid.UUID | None
    appellant: str
    mine: bool
    parts: list[AppealPart]
    grounds: str
    overlooked_evidence: str | None
    procedural_issue: str | None
    file_ids: list[uuid.UUID] | None  # None when hidden from the reader (D226)
    status: Literal["FILED", "UNDER_REVIEW", "DECIDED", "WITHDRAWN"]
    result: AppealResult | None
    created_at: datetime
    decided_at: datetime | None
