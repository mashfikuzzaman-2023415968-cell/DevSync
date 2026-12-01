"""The words people see for money states (D199), on the server side: emails, notifications,
the earnings CSV, activity sentences and `make ledger-report`. The frontend's
`features/payments/labels.ts` holds the identical table; both are tested against every value.

The server sends enums; every layer maps them through one table, so a milestone never reads
"In review" on one screen and "Submitted" in an email. Keys are the enum values (StrEnum members
compare equal to them), which keeps this module free of model imports (layer rule).
"""

from __future__ import annotations

from app.core.money_types import (
    EscrowStatus,
    LedgerKind,
    PaymentStage,
    PayoutCase,
    SplitStatus,
    SubmissionDecision,
)

# §8 Milestone states (the enum lives in app/models/projects.py).
MILESTONE_LABELS: dict[str, str] = {
    "PLANNED": "Not started",
    "FUNDED": "Funded",
    "ACTIVE": "In progress",
    "SUBMITTED": "In review",
    "CHANGES_REQUESTED": "Changes requested",
    "APPROVED": "Approved",
    "AUTO_APPROVED": "Approved automatically",
    "PAID": "Paid",
    "DISPUTED": "In dispute",
    "REFUNDED": "Refunded",
}
# A PLANNED milestone whose predecessors are done but which nobody funded yet (D184).
WAITING_FOR_FUNDING = "Waiting for funding"

ESCROW_LABELS: dict[str, str] = {
    EscrowStatus.UNFUNDED: "Not funded",
    EscrowStatus.FUNDED: "Funded",
    EscrowStatus.FROZEN: "Frozen",
    EscrowStatus.RELEASED: "Paid out",
    EscrowStatus.PARTIALLY_RELEASED: "Paid out, part refunded",
    EscrowStatus.REFUNDED: "Refunded",
}

SUBMISSION_LABELS: dict[str, str] = {
    SubmissionDecision.PENDING: "Waiting for review",
    SubmissionDecision.APPROVED: "Approved",
    SubmissionDecision.CHANGES: "Changes requested",
    SubmissionDecision.AUTO_APPROVED: "Approved automatically",
    SubmissionDecision.DISPUTED: "In dispute",
}

SPLIT_LABELS: dict[str, str] = {
    SplitStatus.PROPOSED: "Waiting for agreement",
    SplitStatus.AGREED: "Agreed",
    SplitStatus.DISPUTED: "Objected",
    SplitStatus.DEFAULT_APPLIED: "Suggested split used",
    SplitStatus.WITHDRAWN: "Withdrawn",
    SplitStatus.OVERRIDDEN: "Decided by an admin",
}

PAYOUT_CASE_LABELS: dict[str, str] = {
    PayoutCase.REWARD: "Paid with a reward",
    PayoutCase.BASE: "Paid in full",
    PayoutCase.PENALTY: "Paid less (quality)",
}

PAYMENT_STAGE_LABELS: dict[str, str] = {
    PaymentStage.NOT_FUNDED: "Not funded",
    PaymentStage.FUNDED: "Funded",
    PaymentStage.IN_REVIEW: "In review",
    PaymentStage.PAID: "Paid",
    PaymentStage.FROZEN: "Frozen",
    PaymentStage.REFUNDED: "Refunded",
}


REDUCED_PAYMENT_REFUND = "Refund after a reduced payment"
# `{name}` is the milestone in curly quotes, or "a milestone".
WALLET_LINE_LABELS: dict[str, str] = {
    LedgerKind.DEPOSIT: "Money added",
    LedgerKind.ESCROW_FUND: "Escrow funded",
    LedgerKind.BONUS_FUND: "Bonus pool reserved",
    LedgerKind.RELEASE: "Payment for {name}",
    LedgerKind.REWARD: "Reward for {name}",
    LedgerKind.BONUS_RETURN: "Bonus pool returned",
    LedgerKind.REFUND: "Refund",
    LedgerKind.DISPUTE_PARTIAL: "Dispute decision",
    LedgerKind.FEE: "Platform fee",  # never posted on its own (D182); kept for completeness
    LedgerKind.PENALTY_REFUND: REDUCED_PAYMENT_REFUND,  # never posted on its own (D200)
}


def wallet_line_label(kind: str, *, milestone: str | None = None, to_client: bool = False) -> str:
    """How one of the user's own wallet entries reads (D199). A RELEASE is a payment to a member
    and, for the client, the refund after a reduced (penalised) payment."""
    template = WALLET_LINE_LABELS.get(kind)
    if template is None:
        raise ValueError(f"unknown ledger kind: {kind}")
    if kind == LedgerKind.RELEASE and to_client:
        return REDUCED_PAYMENT_REFUND
    return template.format(name=f"“{milestone}”" if milestone else "a milestone")
