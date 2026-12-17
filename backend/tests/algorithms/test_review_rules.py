"""§9.14's review rules 2–7 at their boundaries (D229, D255, D256; FR-REV-2).

Rule 2's 365 days ± a day; rule 3 at 0.4 and 0.6 ± a hair, with and without an extreme rating
and without payouts; rule 4 at 0.4 ± a hair, with a comment, on even and odd teams; rule 5 with
4 vs 5 values and the "at least one each" floor; rule 6 zeroes; rule 7 shrinks towards μ and is
never asked of the engine. Properties: weights stay in [0, 1]; a trimmed mean stays between the
smallest and largest value. Module: `app.algorithms.review_rules`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.algorithms import review_rules as rr

pytestmark = pytest.mark.unit
D = Decimal
HAIR = D("0.0001")
NOW = datetime(2026, 12, 1, tzinfo=UTC)
THRESHOLD = D("0.4")


@pytest.mark.parametrize(("stars", "value"), [(1, "0"), (2, "0.25"), (3, "0.5"), (5, "1")])
def test_normalize(stars: int, value: str) -> None:
    assert rr.normalize(stars) == D(value)


@pytest.mark.parametrize("stars", [0, 6, -1, True])
def test_normalize_refuses_outside_the_scale(stars: int) -> None:
    with pytest.raises(ValueError, match="1 to 5"):
        rr.normalize(stars)


# --------------------------------------------------------------------------- rule 2


@pytest.mark.parametrize(("age_days", "counted"), [(364, True), (365, True), (366, False)])
def test_rule2_the_12_month_window(age_days: int, counted: bool) -> None:
    old = rr.DatedRating(NOW - timedelta(days=age_days), D(0), D(1))
    new = rr.DatedRating(NOW, D(1), D(1))
    mean = rr.one_voice([old, new], NOW)
    assert mean == (D("0.5") if counted else D(1))


def test_rule2_collapses_to_the_trust_weighted_mean() -> None:
    ratings = [rr.DatedRating(NOW - timedelta(days=d), v, w)
               for d, v, w in ((10, D(1), D("0.8")), (40, D("0.5"), D("0.2")))]  # fmt: skip
    assert rr.one_voice(ratings, NOW) == D("0.9")
    assert rr.one_voice([], NOW) is None
    assert rr.one_voice([rr.DatedRating(NOW, D(1), D(0))], NOW) is None
    assert rr.one_voice([rr.DatedRating(NOW + timedelta(days=1), D(1), D(1))], NOW) is None


# --------------------------------------------------------------------------- rule 3


def _check(t_stars: int, measured: Decimal, *, q_stars: int = 3, pi: Decimal | None = None,
           threshold: Decimal = THRESHOLD) -> rr.Consistency:  # fmt: skip
    return rr.consistency(timeliness_stars=t_stars, quality_stars=q_stars, measured_t=measured,
                          pi_hat=pi, threshold=threshold)  # fmt: skip


@pytest.mark.parametrize(
    ("measured", "inconsistent"),
    [(D("0.6"), False), (D("0.6") - HAIR, True), (D("0.6") + HAIR, False)],
)
def test_rule3_at_the_threshold(measured: Decimal, inconsistent: bool) -> None:
    # 5 stars = 1.0; the gap is 1 − measured: exactly 0.4 is not "more than".
    assert _check(5, measured).inconsistent is inconsistent


@pytest.mark.parametrize(
    ("stars", "measured", "flag"),
    [(5, D("0.4"), False), (5, D("0.4") - HAIR, True), (4, D("0.15") - HAIR, False),
     (1, D("0.6"), False), (1, D("0.6") + HAIR, True)],
)  # fmt: skip
def test_rule3_raises_a_flag_above_0_6_with_an_extreme_rating(
    stars: int, measured: Decimal, flag: bool
) -> None:
    result = _check(stars, measured)
    assert result.raise_flag is flag
    assert result.inconsistent  # every case is beyond 0.4


def test_rule3_compares_quality_with_pi_hat_and_takes_the_larger_gap() -> None:
    # Timeliness matches; quality 5 stars against Π̂ = 0.2 is a 0.8 gap → flag.
    result = _check(3, D("0.5"), q_stars=5, pi=D("0.2"))
    assert (result.diff, result.inconsistent, result.raise_flag) == (D("0.8"), True, True)
    # Without payouts quality isn't compared.
    assert _check(3, D("0.5"), q_stars=5, pi=None).diff == 0


def test_rule3_evidence_helpers() -> None:
    assert rr.eq11_term(5, 10) == D("0.5")
    assert rr.eq11_term(15, 10) == 0  # A2: late work contributes 0
    assert rr.pi_hat([]) is None
    assert rr.pi_hat([D("0.1"), D("0.3")]) == D("0.8")
    with pytest.raises(ValueError, match="deadline"):
        rr.eq11_term(1, 0)


# --------------------------------------------------------------------------- rule 4


@pytest.mark.parametrize(
    ("value", "outlier"),
    [(D("0.35"), False), (D("0.35") - HAIR, True), (D("0.35") + HAIR, False)],
)
def test_rule4_at_0_4_from_the_median(value: Decimal, outlier: bool) -> None:
    team = [D("0.75"), D("0.75"), D("0.75"), value]  # median 0.75
    assert rr.is_outlier(value, team, has_comment=False) is outlier


def test_rule4_a_comment_explains_it_and_even_teams_use_the_middle_pair() -> None:
    assert not rr.is_outlier(D(0), [D(0), D(1), D(1)], has_comment=True)
    assert rr.is_outlier(D(0), [D(0), D(1), D(1)], has_comment=False)
    assert rr.is_outlier(D(0), [D(0), D(1)], has_comment=False)  # median 0.5: a 0.5 gap
    assert not rr.is_outlier(D("0.25"), [D("0.25"), D("0.75")], has_comment=False)
    assert not rr.is_outlier(D(1), [], has_comment=False)


# --------------------------------------------------------------------------- rules 3, 4, 6


def test_final_weight() -> None:
    assert rr.final_weight(D("0.8")) == rr.Weighed(D("0.8"), ())
    both = rr.final_weight(D("0.8"), inconsistent=True, outlier=True)
    assert both == rr.Weighed(D("0.2"), (rr.INCONSISTENT, rr.OUTLIER))
    assert rr.final_weight(D("0.8"), contested=True).weight == 0
    assert rr.final_weight(D("0.8"), flagged=True).flags == (rr.FLAGGED,)
    with pytest.raises(ValueError, match="trust"):
        rr.final_weight(D("1.2"))


# --------------------------------------------------------------------------- rule 5


def test_rule5_four_values_are_not_trimmed_five_are() -> None:
    four = [D(0), D("0.5"), D("0.5"), D(1)]
    assert rr.trimmed_mean(four, [D(1)] * 4) == D("0.5")
    assert rr.trimmed_mean([D(0), D(0), D("0.5"), D(1), D(1)], [D(1)] * 5) == D("0.5")
    # 5 values: one dropped each side even though 10 % of 5 is 0.5.
    assert rr.trimmed_mean([D(0), D("0.25"), D("0.5"), D("0.75"), D(1)], [D(1)] * 5) == D("0.5")
    # 20 values: two dropped each side.
    vals = [D(0)] * 2 + [D("0.5")] * 16 + [D(1)] * 2
    assert rr.trimmed_mean(vals, [D(1)] * 20) == D("0.5")


def test_rule5_ignores_zero_weights_and_returns_none_when_nothing_counts() -> None:
    assert rr.trimmed_mean([D(0), D(1)], [D(0), D(1)]) == 1
    assert rr.trimmed_mean([D(1)], [D(0)]) is None
    assert rr.trimmed_mean([], []) is None
    with pytest.raises(ValueError, match="same length"):
        rr.trimmed_mean([D(1)], [])


# --------------------------------------------------------------------------- rule 7


def test_rule7_bayes_display() -> None:
    assert rr.bayes_display([], [], m=3, mu=D("0.6")) == D("0.6")
    one = rr.bayes_display([D(1)], [D(1)], m=3, mu=D("0.6"))
    assert one == D("0.7")
    assert rr.bayes_display([D(1)], [D(1)], m=0, mu=D("0.6")) == 1
    assert rr.bayes_display([], [], m=0, mu=D("0.6")) is None
    with pytest.raises(ValueError, match="negative"):
        rr.bayes_display([D(1)], [D(-1)], m=3, mu=D("0.5"))


def test_rule7_is_not_used_by_the_reputation_engine() -> None:
    import app.algorithms.reputation as engine  # noqa: PLC0415

    source = open(engine.__file__, encoding="utf-8").read()  # noqa: SIM115
    assert "bayes" not in source.lower()


units = st.decimals(min_value=0, max_value=1, places=4)


@pytest.mark.property
@given(values=st.lists(units, min_size=1, max_size=30), data=st.data())
def test_trimmed_mean_stays_within_the_values(values: list[Decimal], data: st.DataObject) -> None:
    weights = data.draw(st.lists(units, min_size=len(values), max_size=len(values)))
    mean = rr.trimmed_mean(values, weights)
    counted = [v for v, w in zip(values, weights, strict=True) if w > 0]
    if mean is None:
        assert not counted
    else:
        assert min(counted) <= mean <= max(counted)


@pytest.mark.property
@given(trust=units, a=st.booleans(), b=st.booleans(), c=st.booleans(), d=st.booleans())
def test_final_weight_stays_in_range(trust: Decimal, a: bool, b: bool, c: bool, d: bool) -> None:
    w = rr.final_weight(trust, inconsistent=a, outlier=b, contested=c, flagged=d).weight
    assert D(0) <= w <= trust
