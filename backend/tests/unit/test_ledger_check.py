"""`scripts/ledger_check.py`: a dispute decision's member shares count as payments (D222).

A dispute decision (`payouts.dispute_partial`) pays members straight from escrow with no `payouts`
row, so the gate's money check must count them, as `ledger.verify` does, or a correctly settled
dispute looks like missing money. The client's share stays a refund; other kinds never count.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.money_types import LedgerKind
from scripts.ledger_check import Posting, dispute_shares

pytestmark = pytest.mark.unit

M, CLIENT, DEV1, DEV2, TXN = (uuid.uuid4() for _ in range(5))


def _row(kind: LedgerKind, owner_type: str, owner: uuid.UUID | None, amount: int) -> Posting:
    return (M, kind, owner_type, owner, TXN, amount)


def test_members_shares_of_a_dispute_decision_are_payments() -> None:
    # The shape `payouts.dispute_partial` posts: escrow out, two members, the client's refund.
    rows = [
        _row(LedgerKind.DISPUTE_PARTIAL, "ESCROW", None, -2_280_000),
        _row(LedgerKind.DISPUTE_PARTIAL, "USER", DEV1, 820_800),
        _row(LedgerKind.DISPUTE_PARTIAL, "USER", DEV2, 547_200),
        _row(LedgerKind.DISPUTE_PARTIAL, "USER", CLIENT, 912_000),
    ]
    assert dispute_shares(rows, CLIENT) == 1_368_000


@pytest.mark.parametrize(
    "row",
    [
        _row(LedgerKind.DISPUTE_PARTIAL, "USER", CLIENT, 912_000),  # the client's refund
        _row(LedgerKind.RELEASE, "USER", DEV1, 500_000),  # counted through its payouts row
        _row(LedgerKind.REFUND, "USER", DEV1, 1),
        _row(LedgerKind.DISPUTE_PARTIAL, "PLATFORM", None, 1),
        _row(LedgerKind.DISPUTE_PARTIAL, "ESCROW", None, -1),
    ],
)
def test_nothing_else_counts_as_a_dispute_share(row: Posting) -> None:
    assert dispute_shares([row], CLIENT) == 0
