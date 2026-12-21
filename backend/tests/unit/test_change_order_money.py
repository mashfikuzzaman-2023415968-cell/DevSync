"""Change orders in money and progress (D396, D397).

Covered: the start prompt's example (a 25 % milestone keeps its ৳30,000 after a ৳15,000 order); the
bounds; weights that always sum to 10 000 and equal the shares without a change order; a change
order is paid at its price whatever the rating, with no reward, no penalty and nothing refunded.

Modules driven: `app/core/money.py`, `app/algorithms/payment_policy.py` (`fixed_price`).
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.algorithms.payment_policy import (
    MemberIn,
    MilestoneIn,
    PolicyParams,
    evaluate,
    fixed_price,
)
from app.core.money import apply_basis_points, gross_weights_bp, milestone_gross

pytestmark = pytest.mark.unit


def test_a_change_order_leaves_the_other_milestones_alone() -> None:
    assert milestone_gross(12_000_000, 0, 2500, None) == 3_000_000
    assert milestone_gross(13_500_000, 1_500_000, 2500, None) == 3_000_000
    assert milestone_gross(13_500_000, 1_500_000, 0, 1_500_000) == 1_500_000
    with pytest.raises(ValueError, match="part of the budget"):
        milestone_gross(100, 101, 2500, None)


@given(st.lists(st.integers(0, 10**10), min_size=1, max_size=40))
def test_weights_sum_to_the_whole(grosses: list[int]) -> None:
    weights = gross_weights_bp(grosses)
    assert sum(weights) == (10_000 if sum(grosses) else 0)
    assert all(w >= 0 for w in weights)
    assert all(w <= 1 for g, w in zip(grosses, weights, strict=True) if g == 0)


def test_weights_equal_the_shares_without_a_change_order() -> None:
    shares = [1000, 1500, 2000, 2500, 1500, 1500]
    assert gross_weights_bp([apply_basis_points(12_000_000, s) for s in shares]) == shares


@pytest.mark.parametrize("rating", [1, 3, 5])
@pytest.mark.parametrize("on_time", [True, False])
def test_a_change_order_is_paid_as_agreed(rating: int, on_time: bool) -> None:
    members = (
        MemberIn("a", 6000, price_paisa=3_000_000, slot_median_paisa=4_000_000),
        MemberIn("b", 4000, price_paisa=3_000_000, slot_median_paisa=4_000_000),
    )
    params = PolicyParams(q_max=Decimal("0.2"), theta1=Decimal(3), theta2=Decimal(1))
    out = fixed_price(
        evaluate(MilestoneIn(1_425_001, 0, rating, 2, on_time, "a", members, 500_000), params)
    )
    assert sum(m.paid_paisa for m in out.members) == 1_425_001
    assert (out.refund_paisa, out.rewards_paisa, out.scaled) == (0, 0, False)
    assert {(m.case, m.reason, m.adjustment_paisa) for m in out.members} == {
        ("BASE", "FIXED_PRICE", 0)
    }
