"""The Gini coefficient of selection counts (spec §19 E3, screens 43 and 52; D280): known
values, bounds, invariance under order and scale, and refusal of negative counts."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.algorithms.fairness import gini

pytestmark = pytest.mark.unit
COUNTS = st.lists(st.integers(min_value=0, max_value=1000), max_size=60)


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], 0.0),
        ([0, 0, 0], 0.0),
        ([5], 0.0),
        ([3, 3, 3, 3], 0.0),
        ([0, 1], 0.5),
        ([0, 0, 0, 1], 0.75),  # one of four has everything: (n − 1) / n
        ([1, 2, 3, 4], 0.25),
    ],
)
def test_known_values(values: list[int], expected: float) -> None:
    assert gini(values) == pytest.approx(expected)


@given(COUNTS)
def test_it_stays_in_zero_to_one(values: list[int]) -> None:
    assert 0.0 <= gini(values) <= 1.0


@given(COUNTS, st.randoms(use_true_random=False))
def test_order_does_not_matter(values: list[int], rnd: object) -> None:
    shuffled = list(values)
    rnd.shuffle(shuffled)  # type: ignore[attr-defined]
    assert gini(shuffled) == pytest.approx(gini(values))


@given(COUNTS, st.integers(min_value=1, max_value=50))
def test_scaling_every_count_changes_nothing(values: list[int], k: int) -> None:
    assert gini([v * k for v in values]) == pytest.approx(gini(values))


@given(st.integers(min_value=1, max_value=200), st.integers(min_value=0, max_value=500))
def test_equal_counts_are_zero(n: int, value: int) -> None:
    assert gini([value] * n) == 0.0


def test_negative_counts_are_refused() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        gini([1, -1])
