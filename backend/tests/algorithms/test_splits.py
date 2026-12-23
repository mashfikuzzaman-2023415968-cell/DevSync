"""Contribution splits (spec §9.13, §9.12 "remainder to lead"; D187; FR-PAY-5, FR-INV-5): the
suggestion from DONE task hours always sums to exactly 10000 basis points with no negative share,
ties are stable, base amounts always sum to A, and the leftover paisa go to the lead (or, when
the lead isn't in the split, to the largest share)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.algorithms.splits import (
    SplitError,
    remainder_recipient,
    split_amount,
    suggest_shares,
    validate_shares,
)

pytestmark = pytest.mark.unit

MEMBERS = st.lists(st.uuids().map(str), min_size=1, max_size=12, unique=True)
HOURS = st.decimals(min_value=0, max_value=999, places=1, allow_nan=False, allow_infinity=False)


def test_suggestion_follows_done_hours_FR_PAY_5() -> None:  # noqa: N802
    assert suggest_shares(["a", "b"], {"a": Decimal("6.0"), "b": Decimal("4.0")}) == {
        "a": 6000,
        "b": 4000,
    }


def test_no_done_tasks_means_equal_shares_and_ties_go_to_the_smaller_id() -> None:
    assert suggest_shares(["b", "a", "c"], {}) == {"a": 3334, "b": 3333, "c": 3333}
    assert suggest_shares(["x"], {}) == {"x": 10000}


def test_largest_remainder_rounding() -> None:
    # 1 : 1 : 1.5 → 2857.14…, 2857.14…, 4285.71… → floors 2857, 2857, 4285 (+1 to the largest
    # remainder: c, 0.71…).
    shares = suggest_shares(
        ["a", "b", "c"], {"a": Decimal(1), "b": Decimal(1), "c": Decimal("1.5")}
    )
    assert shares == {"a": 2857, "b": 2857, "c": 4286}


def test_a_departed_member_with_done_work_keeps_their_share_FR_INV_5() -> None:  # noqa: N802
    """D187: the split's members include whoever finished work, even after leaving."""
    shares = suggest_shares(["left", "stayed", "new"], {"left": Decimal(3), "stayed": Decimal(1)})
    assert shares == {"left": 7500, "stayed": 2500, "new": 0}


def test_merged_pull_requests_count_for_30_percent() -> None:
    """§9.13's formula, worked by hand (D321)."""
    # a: 0.7 · 10/40 + 0.3 · 3/4 = 0.175 + 0.225 = 0.4; b: 0.7 · 30/40 + 0.3 · 1/4 = 0.6.
    hours = {"a": Decimal(10), "b": Decimal(30)}
    assert suggest_shares(["a", "b"], hours, {"a": 3, "b": 1}) == {"a": 4000, "b": 6000}
    # 0.7/3 + 0.3 = 0.53333…, 0.23333…, 0.23333…: equal remainders, so the smallest id gets 1.
    one = Decimal(1)
    assert suggest_shares(["a", "b", "c"], {"a": one, "b": one, "c": one}, {"a": 1}) == {
        "a": 5334, "b": 2333, "c": 2333,
    }  # fmt: skip
    # No finished hours: equal task shares, and the pull requests still count (D347).
    assert suggest_shares(["a", "b"], {}, {"b": 2}) == {"a": 3500, "b": 6500}


def test_only_the_members_own_pull_requests_count() -> None:
    hours = {"a": Decimal(1), "b": Decimal(3)}
    alone = suggest_shares(["a", "b"], hours)
    for prs in (None, {}, {"a": 0, "b": 0}, {"outsider": 9}):
        assert suggest_shares(["a", "b"], hours, prs) == alone == {"a": 2500, "b": 7500}


@settings(max_examples=300, deadline=None)
@given(members=MEMBERS, data=st.data())
@pytest.mark.property
def test_suggestion_with_pull_requests_always_sums_to_10000(
    members: list[str], data: st.DataObject
) -> None:
    hours = {m: data.draw(HOURS) for m in members}
    prs = {m: data.draw(st.integers(min_value=0, max_value=500)) for m in members}
    shares = suggest_shares(members, hours, prs)
    assert sum(shares.values()) == 10000
    assert set(shares) == set(members)
    assert all(bp >= 0 for bp in shares.values())
    assert suggest_shares(list(reversed(members)), hours, prs) == shares


@settings(max_examples=300, deadline=None)
@given(members=MEMBERS, data=st.data())
@pytest.mark.property
def test_suggestion_always_sums_to_10000(members: list[str], data: st.DataObject) -> None:
    hours = {m: data.draw(HOURS) for m in members}
    shares = suggest_shares(members, hours)
    assert sum(shares.values()) == 10000
    assert set(shares) == set(members)
    assert all(bp >= 0 for bp in shares.values())
    # Stable: the order members are given in never matters.
    assert suggest_shares(list(reversed(members)), hours) == shares


@settings(max_examples=300, deadline=None)
@given(members=MEMBERS, amount=st.integers(min_value=0, max_value=20_000_000_000), data=st.data())
@pytest.mark.property
def test_base_amounts_always_sum_to_A(members: list[str], amount: int, data: st.DataObject) -> None:  # noqa: N802
    hours = {m: data.draw(HOURS) for m in members}
    shares = suggest_shares(members, hours)
    lead = data.draw(st.sampled_from([*members, None]))
    bases = split_amount(amount, shares, lead)
    assert sum(bases.values()) == amount
    receiver = remainder_recipient(shares, lead)
    for m, base in bases.items():
        floor = amount * shares[m] // 10000
        assert base == floor or (m == receiver and base >= floor)


def test_the_remainder_goes_to_the_lead_or_the_largest_share() -> None:
    shares = {"a": 3333, "b": 3333, "c": 3334}
    assert split_amount(100, shares, "a") == {"a": 34, "b": 33, "c": 33}
    assert split_amount(100, shares, None) == {"a": 33, "b": 33, "c": 34}
    assert remainder_recipient({"b": 5000, "a": 5000}, "outsider") == "a"  # tie → smaller id


@pytest.mark.parametrize(
    ("shares", "members"),
    [
        ({"a": 5000, "b": 4999}, ["a", "b"]),
        ({"a": 10001, "b": -1}, ["a", "b"]),
        ({"a": 10000}, ["a", "b"]),
        ({"a": 5000, "c": 5000}, ["a", "b"]),
        ({"a": 5000.0, "b": 5000}, ["a", "b"]),
        ({"a": True, "b": 9999}, ["a", "b"]),
    ],
)
def test_invalid_shares_are_refused(shares: dict[str, object], members: list[str]) -> None:
    with pytest.raises(SplitError):
        validate_shares(shares, members)  # type: ignore[arg-type]


def test_bad_suggestion_inputs_are_refused() -> None:
    with pytest.raises(SplitError):
        suggest_shares([], {})
    with pytest.raises(SplitError):
        suggest_shares(["a", "a"], {})
    with pytest.raises(SplitError):
        suggest_shares(["a"], {"a": Decimal(-1)})
    with pytest.raises(TypeError):
        suggest_shares(["a"], {"a": 1.5})  # type: ignore[dict-item]
    with pytest.raises(SplitError):
        suggest_shares(["a"], {}, {"a": -1})
    for bad in (1.5, True):
        with pytest.raises(TypeError):
            suggest_shares(["a"], {}, {"a": bad})  # type: ignore[dict-item]
