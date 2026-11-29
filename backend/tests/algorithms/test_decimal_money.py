"""D208: the pure algorithms' money arithmetic is `app/core/money.py`'s, unchanged (the layer rule
keeps `app/algorithms/` from importing core): the same context, the same flooring, the same basis
points, floats refused."""

from __future__ import annotations

from decimal import ROUND_FLOOR, Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.algorithms import decimal_money as dm
from app.core import money

pytestmark = pytest.mark.unit


def test_the_same_context_as_core_money() -> None:
    assert dm.MONEY_CONTEXT.prec == money.MONEY_CONTEXT.prec == 28
    assert dm.MONEY_CONTEXT.rounding == money.MONEY_CONTEXT.rounding
    assert dm.BASIS_POINTS == money.BASIS_POINTS


@given(
    amount=st.integers(min_value=0, max_value=20_000_000_000),
    bp=st.integers(min_value=0, max_value=10_000),
)
def test_basis_points_agree_with_core(amount: int, bp: int) -> None:
    assert dm.apply_bp(amount, bp) == money.apply_basis_points(amount, bp)


@pytest.mark.parametrize("value", ["0", "0.999", "75854.81", "-0.5", "1147787.0000001", "-12.000"])
def test_flooring_agrees_with_core(value: str) -> None:
    d = Decimal(value)
    assert dm.floor_paisa(d) == money.to_paisa(d, ROUND_FLOOR)


@pytest.mark.parametrize("bad", [1.5, True, None, [1]])
def test_floats_and_other_types_are_refused(bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        dm.dec(bad)  # type: ignore[arg-type]


def test_bad_amounts_and_points_are_refused() -> None:
    for amount, bp in ((-1, 10), (10, -1), (10, 10_001), (True, 10), (10, 1.5)):
        with pytest.raises(ValueError, match="must be"):
            dm.apply_bp(amount, bp)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        dm.floor_paisa(1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="finite"):
        dm.dec("NaN")
