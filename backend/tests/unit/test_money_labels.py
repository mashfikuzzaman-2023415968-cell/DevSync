"""The money vocabulary (D199): every enum value has exactly one label, the words match the
decided table (the frontend's `features/payments/labels.ts` repeats it), wallet lines read by
kind and side, and the shared types are the very objects the models use."""

from __future__ import annotations

import pytest

from app.core import money_labels as labels
from app.core import money_types as mt
from app.models import money as models
from app.models.projects import MilestoneStatus

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("table", "enum"),
    [
        (labels.MILESTONE_LABELS, MilestoneStatus),
        (labels.ESCROW_LABELS, mt.EscrowStatus),
        (labels.SUBMISSION_LABELS, mt.SubmissionDecision),
        (labels.SPLIT_LABELS, mt.SplitStatus),
        (labels.PAYOUT_CASE_LABELS, mt.PayoutCase),
        (labels.PAYMENT_STAGE_LABELS, mt.PaymentStage),
    ],
)
def test_every_value_has_exactly_one_label(table: dict[str, str], enum: type) -> None:
    assert set(table) == {m.value for m in enum}
    assert all(text and text[0].isupper() and not text.isupper() for text in table.values())


def test_the_decided_words() -> None:
    assert labels.MILESTONE_LABELS["SUBMITTED"] == "In review"
    assert labels.MILESTONE_LABELS["AUTO_APPROVED"] == "Approved automatically"
    assert labels.WAITING_FOR_FUNDING == "Waiting for funding"
    assert labels.ESCROW_LABELS["PARTIALLY_RELEASED"] == "Paid out, part refunded"
    assert labels.SUBMISSION_LABELS["PENDING"] == "Waiting for review"
    assert labels.SPLIT_LABELS["DEFAULT_APPLIED"] == "Suggested split used"
    assert labels.PAYOUT_CASE_LABELS["PENALTY"] == "Paid less (quality)"
    assert labels.PAYMENT_STAGE_LABELS["IN_REVIEW"] == "In review"


@pytest.mark.parametrize(
    ("kind", "to_client", "text"),
    [
        ("DEPOSIT", False, "Money added"),
        ("ESCROW_FUND", True, "Escrow funded"),
        ("BONUS_FUND", True, "Bonus pool reserved"),
        ("RELEASE", False, "Payment for “UI design”"),
        ("RELEASE", True, "Refund after a reduced payment"),
        ("REWARD", False, "Reward for “UI design”"),
        ("BONUS_RETURN", True, "Bonus pool returned"),
        ("REFUND", True, "Refund"),
        ("DISPUTE_PARTIAL", False, "Dispute decision"),
        ("FEE", True, "Platform fee"),
        ("PENALTY_REFUND", True, "Refund after a reduced payment"),
    ],
)
def test_wallet_lines_read_by_kind_and_side(kind: str, to_client: bool, text: str) -> None:
    assert labels.wallet_line_label(kind, milestone="UI design", to_client=to_client) == text


def test_every_ledger_kind_has_a_wallet_line_and_unknown_kinds_fail() -> None:
    for kind in mt.LedgerKind:
        assert labels.wallet_line_label(kind)
    assert labels.wallet_line_label("RELEASE") == "Payment for a milestone"
    with pytest.raises(ValueError, match="unknown ledger kind"):
        labels.wallet_line_label("GIFT")


def test_the_models_use_the_shared_types_and_limits() -> None:
    for name in ("AccountOwnerType", "LedgerKind", "EscrowStatus", "SubmissionDecision",
                 "SplitStatus", "PayoutCase", "DisputeCategory", "DisputeStatus"):  # fmt: skip
        assert getattr(models, name) is getattr(mt, name), name
    assert {mt.LedgerKind.FEE, mt.LedgerKind.PENALTY_REFUND} == mt.NEVER_POSTED
    disputes = {mt.DisputeCategory.MILESTONE_QUALITY, mt.DisputeCategory.PAYMENT_SPLIT}
    assert disputes == mt.PHASE10_DISPUTES
    settled = {mt.SplitStatus.AGREED, mt.SplitStatus.DEFAULT_APPLIED, mt.SplitStatus.OVERRIDDEN}
    assert settled == mt.SETTLED_SPLITS
    # D183: one deposit is ৳100 to ৳10,00,000, at most 20 a day, a wallet holds at most the
    # largest budget (D127: 10,000,000,000) with room to spare.
    assert (mt.DEPOSIT_MIN_PAISA, mt.DEPOSIT_MAX_PAISA) == (10_000, 100_000_000)
    assert mt.DEPOSITS_PER_DAY == 20
    assert mt.WALLET_MAX_PAISA == 2 * 10_000_000_000
    assert mt.MAX_SPLIT_PROPOSALS == 5
    assert mt.AUTO_APPROVAL_RATING == 4
    assert [s.value for s in mt.PaymentStage] == [
        "NOT_FUNDED", "FUNDED", "IN_REVIEW", "PAID", "FROZEN", "REFUNDED",
    ]  # fmt: skip
