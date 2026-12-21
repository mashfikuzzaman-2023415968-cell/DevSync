"""One vocabulary for disputes, from the database to the screen (spec §13.10; the D199 rule,
D284). `frontend/src/features/disputes/labels.ts` repeats these tables word for word; a test
checks both against every enum value. A dispute payment is "Dispute decision" everywhere, and
that label belongs to `money_labels.WALLET_LINE_LABELS` (one owner, D268)."""

from __future__ import annotations

from app.core.dispute_cases import Wish
from app.core.fair_work_types import StatementKind
from app.core.money_types import (
    DisputeCategory,
    DisputeOrigin,
    DisputeOutcome,
    DisputeStatus,
    EvidenceKind,
)

STATUS_LABELS: dict[DisputeStatus, str] = {
    DisputeStatus.OPEN: "Opening",
    DisputeStatus.EVIDENCE: "Formal case",
    DisputeStatus.UNDER_REVIEW: "Under investigation",
    DisputeStatus.RESOLVED: "Decided",
    DisputeStatus.WITHDRAWN: "Withdrawn",
    DisputeStatus.NEGOTIATION: "Direct resolution",
    DisputeStatus.SETTLED: "Settled",
    DisputeStatus.APPEAL_WINDOW: "Decided, can be appealed",
    DisputeStatus.APPEALED: "Appeal in progress",
    DisputeStatus.CLOSED: "Closed",
}

CATEGORY_LABELS: dict[DisputeCategory, str] = {
    DisputeCategory.MILESTONE_QUALITY: "Deliverable",
    DisputeCategory.PAYMENT_SPLIT: "Payment split",
    DisputeCategory.UNFAIR_REVIEW: "Unfair review",
    DisputeCategory.MEMBER_LEFT: "A member left",
    DisputeCategory.OTHER: "Something else",
    DisputeCategory.PAYMENT: "Payment",
    DisputeCategory.SCOPE: "Scope of work",
    DisputeCategory.DEADLINE: "Deadline",
    DisputeCategory.COMMUNICATION: "Communication",
    DisputeCategory.ABANDONMENT: "Abandoned project",
    DisputeCategory.INTELLECTUAL_PROPERTY: "Intellectual property",
    DisputeCategory.CONFIDENTIALITY: "Confidentiality",
    DisputeCategory.MISCONDUCT: "Misconduct",
}

OUTCOME_LABELS: dict[DisputeOutcome, str] = {
    DisputeOutcome.RELEASE_FULL: "Release the full payment",
    DisputeOutcome.PARTIAL: "Release part, refund the rest",
    DisputeOutcome.REFUND: "Refund the client",
    DisputeOutcome.REQUEST_REVISION: "Revision requested by an admin",
    DisputeOutcome.NEW_SPLIT: "Set a new split",
    DisputeOutcome.REMOVE_REVIEW: "Remove the review",
    DisputeOutcome.KEEP_REVIEW: "Keep the review",
    DisputeOutcome.CLAIM_REJECTED: "Claim rejected",
    DisputeOutcome.NO_ACTION: "No action",
    DisputeOutcome.UPHOLD_CHANGES: "Uphold the change request",
    DisputeOutcome.EXTENSION: "More time",
    DisputeOutcome.REVISED_SCOPE: "Agree the new scope first",
    DisputeOutcome.FUND_BY: "Pay by a set date",
    DisputeOutcome.HANDOVER: "Arrange a handover",
    DisputeOutcome.TERMINATION: "End the project",
}

EVIDENCE_LABELS: dict[EvidenceKind, str] = {
    EvidenceKind.REQUIREMENTS: "Requirements",
    EvidenceKind.SUBMISSIONS: "Submissions and files",
    EvidenceKind.REVISIONS: "Revisions",
    EvidenceKind.DISCUSSION: "Comments and discussion",
    EvidenceKind.APPROVALS: "Approval history",
    EvidenceKind.TASK_BOARD: "Task board",
    EvidenceKind.CHECKINS: "Check-ins",
    EvidenceKind.SPLIT: "Split",
    EvidenceKind.REVIEW: "Review",
    EvidenceKind.GITHUB: "GitHub",
    EvidenceKind.AGREEMENT: "Agreement",
    EvidenceKind.PAYMENTS: "Payments",
}

ORIGIN_LABELS: dict[DisputeOrigin, str] = {
    DisputeOrigin.PARTY: "Opened by a party",
    DisputeOrigin.CANCELLATION: "Opened when the project was cancelled",
    DisputeOrigin.ADMIN: "Opened by an admin",
}

SIDE_LABELS: dict[str, str] = {
    "OPENER": "Opened the dispute",
    "RESPONDENT": "Other side",
    "SUBJECT": "The dispute is about them",
}

if (
    set(STATUS_LABELS) != set(DisputeStatus)
    or set(CATEGORY_LABELS) != set(DisputeCategory)
    or set(OUTCOME_LABELS) != set(DisputeOutcome)
    or set(EVIDENCE_LABELS) != set(EvidenceKind)
    or set(ORIGIN_LABELS) != set(DisputeOrigin)
):  # import-time guard: every value has its words
    raise RuntimeError("a dispute value has no label")

WISH_LABELS: dict[Wish, str] = {
    Wish.DIRECTIONS: "Clear directions for both sides",
    Wish.MEASURE: "A warning or another measure",
    Wish.OTHER: "Something else",
}

STATEMENT_LABELS: dict[StatementKind, str] = {
    StatementKind.NEGOTIATION: "Direct resolution",
    StatementKind.STATEMENT: "Statement",
    StatementKind.INFO_ANSWER: "Answer to a question",
}

if set(WISH_LABELS) != set(Wish) or set(STATEMENT_LABELS) != set(StatementKind):
    raise RuntimeError("a wish or a kind of statement has no label")
