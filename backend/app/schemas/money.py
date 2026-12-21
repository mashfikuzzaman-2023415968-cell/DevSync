"""Money request and response models (spec §10.1, §10.2 Money, Milestones; D181–D199).

Every amount is an integer number of paisa in a field ending `_paisa` (OpenAPI `integer`,
`int64`); money request fields are `StrictInt`, so a float or a string is a 422 (D179, §16.4
"malicious client"). Request bodies are `StrictRequest`: an unknown field (`balance_paisa`, a
`status`, …) is a 422 (mass assignment, §14.5).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt, model_validator

from app.core.money_types import (
    DEPOSIT_MAX_PAISA,
    DEPOSIT_MIN_PAISA,
    DisputeCategory,
    DisputeStatus,
)
from app.schemas.common import StrictRequest

Paisa = Annotated[int, Field(json_schema_extra={"format": "int64"})]

LedgerKindName = Literal[
    "DEPOSIT", "ESCROW_FUND", "FEE", "RELEASE", "REWARD", "PENALTY_REFUND", "REFUND",
    "DISPUTE_PARTIAL", "BONUS_FUND", "BONUS_RETURN",
]  # fmt: skip


# --------------------------------------------------------------------------- wallet (D183)


class Wallet(BaseModel):
    """Your simulated wallet: the balance, and whether you may add money (clients only)."""

    balance_paisa: Paisa = Field(ge=0)
    can_deposit: bool


class WalletLine(BaseModel):
    """One of your own wallet entries (D183, D199). `amount_paisa` is signed: money in is
    positive. `is_refund` marks a RELEASE that reached you as the client (the rest after a
    reduced payment), so the label can say "Refund after a reduced payment"."""

    id: uuid.UUID
    kind: LedgerKindName
    amount_paisa: Paisa
    is_refund: bool
    project_id: uuid.UUID | None
    project_title: str | None
    milestone_id: uuid.UUID | None
    milestone_name: str | None
    at: datetime


class DepositIn(StrictRequest):
    """Add simulated money to your wallet: ৳100 to ৳10,00,000 per deposit (D183)."""

    amount_paisa: StrictInt = Field(
        ge=DEPOSIT_MIN_PAISA,
        le=DEPOSIT_MAX_PAISA,
        json_schema_extra={"format": "int64"},
        description="Paisa: 10,000 (৳100) to 100,000,000 (৳10,00,000).",
    )


EX_WALLET = {"balance_paisa": 5_000_000, "can_deposit": True}
EX_WALLET_LINE = {
    "id": "6a3d1c2e-0b4f-4f6e-9a1d-2c3b4a5d6e7f",
    "kind": "RELEASE",
    "amount_paisa": 1_368_000,
    "is_refund": False,
    "project_id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
    "project_title": "Inventory dashboard",
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "milestone_name": "UI design",
    "at": "2026-11-29T06:00:00Z",
}
EX_WALLET_PAGE = {"items": [EX_WALLET_LINE], "next_cursor": None}
EX_DEPOSIT = {"amount_paisa": 5_000_000}


# --------------------------------------------------------------------------- funding (D184)

MAX_TOTAL_PAISA = 30_000_000_000  # the largest budget (D127) with its pool, with room to spare

MilestoneStatusName = Literal[
    "PLANNED", "FUNDED", "ACTIVE", "SUBMITTED", "CHANGES_REQUESTED", "APPROVED",
    "AUTO_APPROVED", "PAID", "DISPUTED", "REFUNDED",
]  # fmt: skip
EscrowStatusName = Literal[
    "UNFUNDED", "FUNDED", "FROZEN", "RELEASED", "PARTIALLY_RELEASED", "REFUNDED"
]
PaymentStageName = Literal["NOT_FUNDED", "FUNDED", "IN_REVIEW", "PAID", "FROZEN", "REFUNDED"]


class StartIn(StrictRequest):
    """ "Start project" with its funding (D184): the total the dialog showed, and whether to fund
    the bonus pool (only possible now). A different total is 409 AMOUNT_CHANGED."""

    expected_total_paisa: StrictInt = Field(
        ge=0, le=MAX_TOTAL_PAISA, json_schema_extra={"format": "int64"}
    )
    bonus_pool: bool = False


class FundIn(StrictRequest):
    """Fund one milestone: the gross amount (G) the dialog showed (D184, D199)."""

    expected_gross_paisa: StrictInt = Field(
        ge=0, le=MAX_TOTAL_PAISA, json_schema_extra={"format": "int64"}
    )


class EscrowOut(BaseModel):
    """A milestone's escrow after funding: G, F and A as funded, and the stage (D199, D206)."""

    milestone_id: uuid.UUID
    milestone_status: MilestoneStatusName
    escrow_status: EscrowStatusName
    payment_stage: PaymentStageName
    gross_paisa: Paisa = Field(ge=0)
    fee_paisa: Paisa = Field(ge=0)
    amount_paisa: Paisa = Field(ge=0)
    funded_at: datetime | None


class QuoteLine(BaseModel):
    """What funding one milestone charges: G = F + A."""

    milestone_id: uuid.UUID
    name: str
    gross_paisa: Paisa = Field(ge=0)
    fee_paisa: Paisa = Field(ge=0)
    amount_paisa: Paisa = Field(ge=0)


class StartQuote(BaseModel):
    """The start's charge for a TEAM_PENDING project (client only, D199): the first milestones,
    the bonus pool and both totals, so the dialog never computes an amount itself."""

    milestones: list[QuoteLine]
    bonus_pool_paisa: Paisa = Field(ge=0)
    total_without_pool_paisa: Paisa = Field(ge=0)
    total_with_pool_paisa: Paisa = Field(ge=0)
    fee_bp: int = Field(ge=0, le=10_000)


class PendingSubmissionOut(BaseModel):
    """The round waiting for the client's review, with its automatic approval time."""

    id: uuid.UUID
    round: int
    submitted_at: datetime
    auto_approve_at: datetime | None


class MilestoneMoneyOut(BaseModel):
    """One milestone's money (visible to every participant, D181). While unfunded the amounts are
    what funding would charge now (`is_quote`); once funded, what it was funded with (D206)."""

    milestone_id: uuid.UUID
    name: str
    position: int
    share_bp: int = Field(ge=0, le=10_000)
    status: MilestoneStatusName
    escrow_status: EscrowStatusName
    payment_stage: PaymentStageName
    waiting_for_funding: bool
    gross_paisa: Paisa = Field(ge=0)
    fee_paisa: Paisa = Field(ge=0)
    amount_paisa: Paisa = Field(ge=0)
    is_quote: bool
    funded_at: datetime | None
    released_at: datetime | None
    frozen_reason: str | None = None
    revision_count: int = Field(default=0, ge=0)
    revisions_included: int = Field(default=2, ge=0)
    change_order: bool = False
    submission: PendingSubmissionOut | None = None
    can_fund: bool
    can_submit: bool = False
    can_review: bool = False
    can_request_changes: bool = False  # false once every included revision is used (§25.5.3)
    can_open_dispute: bool = False


class BonusPoolOut(BaseModel):
    """The project's bonus pool: funded once at the start, used by rewards, returned at the end.
    Members see the funded amount only (D220): with one rewarded teammate, the rewards total, or
    what remains, would be that teammate's reward."""

    funded_paisa: Paisa = Field(ge=0)
    rewards_paisa: Paisa | None = Field(default=None, ge=0)
    returned_paisa: Paisa | None = Field(default=None, ge=0)
    remaining_paisa: Paisa | None = Field(default=None, ge=0)


class PaymentsForMember(BaseModel):
    """The project's money as a member sees it (D181)."""

    project_id: uuid.UUID
    project_status: str
    budget_paisa: Paisa = Field(ge=0)
    fee_bp: int = Field(ge=0, le=10_000)
    milestones: list[MilestoneMoneyOut]
    bonus_pool: BonusPoolOut
    payouts: list[PayoutForMember] = Field(
        default_factory=list,
        description="Paid milestones' payouts: yours in full, a teammate's share, base and case",
    )
    server_time: datetime


class PaymentsForClient(PaymentsForMember):
    """The client's (and an admin's) view: also the wallet, and the start quote while the project
    waits to start (D199)."""

    wallet_paisa: Paisa | None
    start_quote: StartQuote | None
    payouts: list[PayoutForClient] = Field(default_factory=list)  # type: ignore[assignment]


EX_ESCROW = {
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "milestone_status": "FUNDED",
    "escrow_status": "FUNDED",
    "payment_stage": "FUNDED",
    "gross_paisa": 2_400_000,
    "fee_paisa": 120_000,
    "amount_paisa": 2_280_000,
    "funded_at": "2026-11-29T06:00:00Z",
}
EX_FUND = {"expected_gross_paisa": 2_400_000}
EX_START = {"expected_total_paisa": 3_600_000, "bonus_pool": True}
EX_MILESTONE_MONEY = {
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "name": "UI design",
    "position": 1,
    "share_bp": 2000,
    "status": "ACTIVE",
    "escrow_status": "FUNDED",
    "payment_stage": "FUNDED",
    "waiting_for_funding": False,
    "gross_paisa": 2_400_000,
    "fee_paisa": 120_000,
    "amount_paisa": 2_280_000,
    "is_quote": False,
    "funded_at": "2026-11-29T06:00:00Z",
    "released_at": None,
    "frozen_reason": None,
    "revision_count": 0,
    "submission": None,
    "can_fund": False,
    "can_submit": True,
    "can_review": False,
    "can_open_dispute": False,
}
EX_PAYMENTS = {
    "project_id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
    "project_status": "IN_PROGRESS",
    "budget_paisa": 12_000_000,
    "fee_bp": 500,
    "milestones": [EX_MILESTONE_MONEY],
    "bonus_pool": {
        "funded_paisa": 1_200_000,
        "rewards_paisa": 75_854,
        "returned_paisa": 0,
        "remaining_paisa": 1_124_146,
    },
    "server_time": "2026-11-29T06:00:00Z",
    "wallet_paisa": 5_000_000,
    "start_quote": None,
}


# --------------------------------------------------------------------------- review (D185)

ChangesReasonName = Literal[
    "MISUNDERSTOOD_REQUIREMENTS", "BUGS", "INCOMPLETE", "DESIGN_QUALITY", "OTHER"
]
SubmissionDecisionName = Literal["PENDING", "APPROVED", "CHANGES", "DISPUTED", "AUTO_APPROVED"]
PayoutCaseName = Literal["REWARD", "BASE", "PENALTY"]
# An Earnings line is a payout (its case) or a member's share of a dispute decision (D268).
EarningCaseName = Literal["REWARD", "BASE", "PENALTY", "DISPUTE"]


class SubmitIn(StrictRequest):
    """Submit a milestone (the lead): what was delivered, and evidence from this project's tasks
    or files (D173). Unfinished tasks don't block it."""

    description: str = Field(min_length=1, max_length=4000)
    evidence_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    third_party_components: str | None = Field(
        default=None,
        min_length=1,
        max_length=2000,
        description="Third-party components and their licences; needed with the last milestone.",
    )


class ApproveIn(StrictRequest):
    """Approve and release payment (the client): a rating of 1 to 5 stars and an optional note."""

    rating: StrictInt = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)


class UnmetCriterion(StrictRequest):
    """One acceptance criterion the work doesn't meet yet, and how (§25.5.3)."""

    criterion_id: str = Field(pattern=r"^c[1-9][0-9]{0,3}$")
    explanation: str = Field(min_length=20, max_length=500)


class ChangesIn(StrictRequest):
    """Request changes (the client): why, which agreed criteria aren't met, and what to change."""

    reason: ChangesReasonName
    comment: str = Field(min_length=1, max_length=2000)
    unmet_criteria: list[UnmetCriterion] = Field(min_length=1, max_length=10)


class SubmissionOut(BaseModel):
    """One round of a milestone's submission and its decision. `server_time` lets the
    countdown run on the server's clock (D186, D199)."""

    id: uuid.UUID
    milestone_id: uuid.UUID
    round: int
    description: str
    evidence_ids: list[uuid.UUID]
    decision: SubmissionDecisionName
    rating: int | None
    reason: ChangesReasonName | None
    comment: str | None
    third_party_components: str | None
    unmet_criteria: list[UnmetCriterion]
    submitted_at: datetime
    auto_approve_at: datetime | None
    decided_at: datetime | None
    auto: bool
    unfinished_tasks: int = Field(ge=0)
    server_time: datetime


class PolicyOut(BaseModel):
    """The payment policy's details for one payout ("Policy details", §13.10): decimal strings."""

    q: str
    branch: int
    case: PayoutCaseName
    reason: str
    u: str
    epsilon: str | None
    v_paisa: Paisa | None
    c_reward_paisa: Paisa | None
    on_time: bool
    rating: int
    revisions: int
    scaled: bool


class PayoutForClient(BaseModel):
    """A member's payout as the client and admins see it (everything, D181)."""

    milestone_id: uuid.UUID
    member_id: uuid.UUID
    developer_id: uuid.UUID
    name: str
    share_bp: int = Field(ge=0, le=10_000)
    base_paisa: Paisa = Field(ge=0)
    paid_paisa: Paisa = Field(ge=0)
    reward_paisa: Paisa = Field(ge=0)
    adjustment_paisa: Paisa
    case: PayoutCaseName
    policy: PolicyOut


class PayoutForMember(BaseModel):
    """A payout as a member sees it (D181): their own in full; a teammate's share, base and case
    only — never a teammate's reward, V or claimed cost (sealed bid prices, D130)."""

    milestone_id: uuid.UUID
    member_id: uuid.UUID
    name: str
    is_you: bool
    share_bp: int = Field(ge=0, le=10_000)
    base_paisa: Paisa = Field(ge=0)
    case: PayoutCaseName
    paid_paisa: Paisa | None = None
    reward_paisa: Paisa | None = None
    adjustment_paisa: Paisa | None = None
    policy: PolicyOut | None = None


class ApprovalOut(BaseModel):
    """The result of an approval: the milestone's state and, when released, the payouts."""

    milestone_id: uuid.UUID
    milestone_status: MilestoneStatusName
    payment_stage: PaymentStageName
    project_status: str
    held: bool = Field(description="True when the split is disputed: nothing was released")
    payouts: list[PayoutForClient]
    refund_paisa: Paisa = Field(ge=0)
    rewards_paisa: Paisa = Field(ge=0)
    rewards_scaled: bool


EX_SUBMIT = {"description": "Dashboard screens and the low-stock alert, as agreed.",
             "evidence_ids": []}  # fmt: skip
EX_SUBMISSION = {
    "id": "5d4c3b2a-1f0e-4d9c-8b7a-6f5e4d3c2b1a",
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "round": 1,
    "description": "Dashboard screens and the low-stock alert, as agreed.",
    "evidence_ids": [],
    "decision": "PENDING",
    "rating": None,
    "reason": None,
    "comment": None,
    "submitted_at": "2026-11-29T06:00:00Z",
    "auto_approve_at": "2026-12-06T06:00:00Z",
    "decided_at": None,
    "auto": False,
    "unfinished_tasks": 0,
    "server_time": "2026-11-29T06:00:00Z",
}
EX_APPROVE = {"rating": 5, "comment": "Clean work, thank you."}
EX_CHANGES = {"reason": "BUGS", "comment": "The stock count doesn't update after a sale."}
EX_POLICY = {
    "q": "0", "branch": 1, "case": "REWARD", "reason": "REWARD",
    "u": "75854.4670594269214085371475", "epsilon": None, "v_paisa": 840_000,
    "c_reward_paisa": 720_000, "on_time": True, "rating": 5, "revisions": 0, "scaled": False,
}  # fmt: skip
EX_APPROVAL = {
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "milestone_status": "PAID",
    "payment_stage": "PAID",
    "project_status": "IN_PROGRESS",
    "held": False,
    "payouts": [
        {
            "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
            "member_id": "7b6a5d4c-3e2f-4a1b-9c8d-7e6f5a4b3c2d",
            "developer_id": "2c3d4e5f-6a7b-4c8d-9e0f-1a2b3c4d5e6f",
            "name": "Arif Hossain",
            "share_bp": 6000,
            "base_paisa": 1_368_000,
            "paid_paisa": 1_368_000,
            "reward_paisa": 75_854,
            "adjustment_paisa": 75_854,
            "case": "REWARD",
            "policy": EX_POLICY,
        }
    ],
    "refund_paisa": 0,
    "rewards_paisa": 75_854,
    "rewards_scaled": False,
}


# --------------------------------------------------------------------------- splits (D187)

SplitStatusName = Literal[
    "PROPOSED", "AGREED", "DISPUTED", "DEFAULT_APPLIED", "WITHDRAWN", "OVERRIDDEN"
]
DisputeCategoryName = Literal[
    "MILESTONE_QUALITY", "PAYMENT_SPLIT", "UNFAIR_REVIEW", "MEMBER_LEFT", "OTHER"
]


class ShareIn(StrictRequest):
    """One member's share in basis points (1 bp = 0.01 %)."""

    member_id: uuid.UUID
    share_bp: StrictInt = Field(ge=0, le=10_000)


class SplitIn(StrictRequest):
    """A proposed split (the lead): shares for exactly the split's members, summing to 10000
    (100.00 %). A list of objects, never a free-form map (D199)."""

    shares: list[ShareIn] = Field(min_length=1, max_length=50)


class ObjectIn(StrictRequest):
    """An objection: why (it becomes the dispute's claim, D187, D189)."""

    reason: str = Field(min_length=20, max_length=1000)


class SplitShareOut(BaseModel):
    """One member of the split: the proposal, the suggestion beside it, and whether they agreed.
    Shares are visible to every member (they agree to them, D181)."""

    member_id: uuid.UUID
    name: str
    is_lead: bool
    is_you: bool
    share_bp: int | None = Field(default=None, ge=0, le=10_000)
    suggested_bp: int = Field(ge=0, le=10_000)
    agreed: bool


class SplitOut(BaseModel):
    """A milestone's split with the suggestion beside it, and what you may do (D199)."""

    milestone_id: uuid.UUID
    split_id: uuid.UUID | None
    status: SplitStatusName | None
    version: int | None
    members: list[SplitShareOut]
    suggestion_uses_prs: bool = Field(
        description="70 % finished tasks and 30 % merged pull requests, instead of tasks alone"
    )
    deadline_at: datetime | None
    proposals: int = Field(ge=0)
    proposals_left: int = Field(ge=0)
    can_propose: bool
    can_agree: bool
    can_object: bool
    server_time: datetime


REVIEW_CLAIM_MAX = 2000


class DisputeIn(StrictRequest):
    """Open a dispute (D266): MILESTONE_QUALITY (the client, a submitted milestone), PAYMENT_SPLIT
    (a member objects to the milestone's split), UNFAIR_REVIEW (the reviewee, a revealed review),
    MEMBER_LEFT (the client or lead, about a member who left) and OTHER (the client or a member,
    with or without a milestone). The project comes from the milestone or the review when one is
    named, else `project_id` is required."""

    category: DisputeCategoryName
    milestone_id: uuid.UUID | None = None
    review_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    subject_user_id: uuid.UUID | None = None
    claim: str = Field(min_length=20, max_length=4000)
    requested_outcome: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def _target(self) -> DisputeIn:
        if self.category in ("MILESTONE_QUALITY", "PAYMENT_SPLIT") and self.milestone_id is None:
            raise ValueError("Name the milestone.")
        if self.category == "UNFAIR_REVIEW":
            if self.review_id is None:
                raise ValueError("Name the review.")
            if len(self.claim) > REVIEW_CLAIM_MAX:  # D269: the claim is the contest's reason
                raise ValueError("A review dispute's claim is at most 2000 characters.")
        elif self.review_id is not None:
            raise ValueError("Only a review dispute names a review.")
        if self.category == "MEMBER_LEFT" and self.subject_user_id is None:
            raise ValueError("Name the member who left.")
        if self.category in ("MILESTONE_QUALITY", "PAYMENT_SPLIT", "UNFAIR_REVIEW") and (
            self.subject_user_id is not None
        ):
            raise ValueError("This kind of dispute isn't about a named member.")
        if self.milestone_id is None and self.review_id is None and self.project_id is None:
            raise ValueError("Name the project.")
        return self


class DisputeOut(BaseModel):
    """A dispute as its parties and admins see it (Phase 12 adds statements and the decision)."""

    id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID | None
    category: DisputeCategory
    status: DisputeStatus
    claim: str
    requested_outcome: str
    opened_by_you: bool
    evidence_deadline: datetime | None = None
    created_at: datetime


EX_SPLIT_IN = {
    "shares": [
        {"member_id": "7b6a5d4c-3e2f-4a1b-9c8d-7e6f5a4b3c2d", "share_bp": 6000},
        {"member_id": "8c7b6a5d-4e3f-4b2c-8d9e-0f1a2b3c4d5e", "share_bp": 4000},
    ]
}
EX_SPLIT = {
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "split_id": "9d8c7b6a-5f4e-4d3c-9b2a-1f0e9d8c7b6a",
    "status": "PROPOSED",
    "version": 1,
    "members": [
        {"member_id": "7b6a5d4c-3e2f-4a1b-9c8d-7e6f5a4b3c2d", "name": "Arif Hossain",
         "is_lead": True, "is_you": True, "share_bp": 6000, "suggested_bp": 5000, "agreed": True},
        {"member_id": "8c7b6a5d-4e3f-4b2c-8d9e-0f1a2b3c4d5e", "name": "Nusrat Jahan",
         "is_lead": False, "is_you": False, "share_bp": 4000, "suggested_bp": 5000,
         "agreed": False},
    ],
    "suggestion_uses_prs": False,
    "deadline_at": "2026-12-02T06:00:00Z",
    "proposals": 1,
    "proposals_left": 4,
    "can_propose": True,
    "can_agree": False,
    "can_object": False,
    "server_time": "2026-11-29T06:00:00Z",
}  # fmt: skip
EX_OBJECT = {"reason": "I built the stock screens; the split gives me far too little."}
EX_DISPUTE_IN = {
    "category": "MILESTONE_QUALITY",
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "claim": "The delivered screens don't match the agreed designs at all.",
    "requested_outcome": "Rework or a partial refund",
}
EX_DISPUTE = {
    "id": "3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b",
    "project_id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "category": "MILESTONE_QUALITY",
    "status": "EVIDENCE",
    "claim": "The delivered screens don't match the agreed designs at all.",
    "requested_outcome": "Rework or a partial refund",
    "opened_by_you": True,
    "evidence_deadline": "2026-12-02T06:00:00Z",
    "created_at": "2026-11-29T06:00:00Z",
}


# --------------------------------------------------------------------------- earnings (D191)


class EarningLine(BaseModel):
    """One of your payments for a milestone: what was paid and any reward (your own only)."""

    id: uuid.UUID
    project_id: uuid.UUID
    project_title: str
    milestone_id: uuid.UUID
    milestone_name: str
    case: EarningCaseName
    paid_paisa: Paisa = Field(ge=0)
    reward_paisa: Paisa = Field(ge=0)
    total_paisa: Paisa = Field(ge=0)
    at: datetime


class Earnings(BaseModel):
    """Your earnings (D191): what is in your wallet, an estimate of what funded milestones will
    pay you (by the agreed split or the suggestion, before any reward or reduction), this
    Asia/Dhaka month's total, and your payments, newest first."""

    available_paisa: Paisa = Field(ge=0)
    pending_paisa: Paisa = Field(ge=0)
    pending_is_estimate: bool = True
    month_paisa: Paisa = Field(ge=0)
    history: list[EarningLine]
    next_cursor: str | None = None


class AwaitingItem(BaseModel):
    """A submitted milestone waiting for your review, with its automatic approval time."""

    project_id: uuid.UUID
    project_title: str
    milestone_id: uuid.UUID
    milestone_name: str
    round: int
    auto_approve_at: datetime


class AwaitingApproval(BaseModel):
    """Your milestones in review, soonest automatic approval first (D193 "Awaiting your
    approval"); `server_time` drives the countdowns (D199)."""

    items: list[AwaitingItem]
    server_time: datetime


EX_EARNING_LINE = {
    "id": "5c4b3a29-1807-4f6e-9d5c-4b3a29180f6e",
    "project_id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
    "project_title": "Inventory tracker for a pharmacy",
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "milestone_name": "Requirements",
    "case": "REWARD",
    "paid_paisa": 1_140_000,
    "reward_paisa": 75_854,
    "total_paisa": 1_215_854,
    "at": "2026-11-29T06:00:00Z",
}
EX_EARNINGS = {
    "available_paisa": 1_215_854,
    "pending_paisa": 912_000,
    "pending_is_estimate": True,
    "month_paisa": 1_215_854,
    "history": [EX_EARNING_LINE],
    "next_cursor": None,
}
EX_AWAITING = {
    "items": [
        {"project_id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
         "project_title": "Inventory tracker for a pharmacy",
         "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d", "milestone_name": "UI design",
         "round": 1, "auto_approve_at": "2026-12-06T06:00:00Z"},
    ],
    "server_time": "2026-11-29T06:00:00Z",
}  # fmt: skip
