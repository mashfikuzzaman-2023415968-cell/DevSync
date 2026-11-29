"""The [PCS] payment policy with §9.12.1's exact numbers (spec §9.12, §9.12.1, §17 Phase 10;
D188, D199, D209, D210; FR-PAY-3, FR-PAY-4).

§9.12.1's running example: milestone M2 of a ৳120,000 project, share 20 % → G 2,400,000,
F 120,000, A 2,280,000; two members with an agreed 60/40 split (member 1 is the lead); bonus pool
৳12,000. Member 1 bid ৳36,000 against a slot median of ৳42,000; member 2 bid above the median.
Rows 2–5 are alternative outcomes, each from a fresh fixture of rows 0–1 (§9.12.1 "How to read
the table"). Every number below is mandatory and must match to the paisa.
"""

from __future__ import annotations

from decimal import Decimal, localcontext

import pytest

from app.algorithms.decimal_money import MONEY_CONTEXT, apply_bp
from app.algorithms.payment_policy import (
    AUTO_APPROVAL_RATING,
    MemberIn,
    MilestoneIn,
    PolicyParams,
    evaluate,
    is_on_time,
    partial_release,
    policy_record,
    quality,
)

pytestmark = pytest.mark.unit

PARAMS = PolicyParams(q_max=Decimal("0.25"), theta1=Decimal("4"), theta2=Decimal("4"))
BUDGET = 12_000_000
SHARE_BP = 2000
FEE_BP = 500
POOL_BP = 1000
A = 2_280_000
POOL = 1_200_000
M1 = MemberIn("m1", 6000, price_paisa=3_600_000, slot_median_paisa=4_200_000)
M2 = MemberIn("m2", 4000, price_paisa=4_500_000, slot_median_paisa=4_200_000)


def m2(rating: int, revisions: int, *, on_time: bool, pool: int | None = POOL,
       members: tuple[MemberIn, ...] = (M1, M2), amount: int = A) -> MilestoneIn:  # fmt: skip
    return MilestoneIn(
        amount_paisa=amount,
        milestone_share_bp=SHARE_BP,
        rating=rating,
        revisions=revisions,
        on_time=on_time,
        lead_id="m1",
        members=members,
        bonus_available_paisa=pool,
    )


def by_id(release: object) -> dict[str, object]:
    return {m.member_id: m for m in release.members}  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- setup rows 0 and 1


def test_bonus_fund_row0_FR_PAY_2() -> None:  # noqa: N802
    assert apply_bp(BUDGET, POOL_BP) == POOL == 1_200_000


def test_escrow_fund_row1_FR_PAY_2() -> None:  # noqa: N802
    g = apply_bp(BUDGET, SHARE_BP)
    f = apply_bp(g, FEE_BP)
    assert (g, f, g - f) == (2_400_000, 120_000, A)


# --------------------------------------------------------------------------- outcome rows 2–5


def test_payout_normal() -> None:
    """Row 2: q ≤ q_max but finished late → the claimed price (Eq. 21's third case)."""
    out = evaluate(m2(5, 0, on_time=False), PARAMS)
    members = by_id(out)
    assert members["m1"].paid_paisa == 1_368_000  # type: ignore[attr-defined]
    assert members["m2"].paid_paisa == 912_000  # type: ignore[attr-defined]
    assert out.refund_paisa == 0
    assert out.rewards_paisa == 0
    assert {m.case for m in out.members} == {"BASE"}
    assert {m.reason for m in out.members} == {"LATE"}
    assert {m.branch for m in out.members} == {3}


def test_payout_reward() -> None:
    """Row 3: rating 5, 0 revisions → Π̂ 1, q 0, on time. Member 1: c 720,000, V 840,000,
    u = 120,000 × 0.6321205588… → 75,854. Member 2 bid above the median → u 0."""
    out = evaluate(m2(5, 0, on_time=True), PARAMS)
    one, two = by_id(out)["m1"], by_id(out)["m2"]
    assert (one.c_reward_paisa, one.v_paisa) == (720_000, 840_000)  # type: ignore[attr-defined]
    assert one.reward_paisa == 75_854  # type: ignore[attr-defined]
    assert one.case == "REWARD"  # type: ignore[attr-defined]
    assert one.adjustment_paisa == 75_854  # type: ignore[attr-defined]
    assert two.reward_paisa == 0  # type: ignore[attr-defined]
    assert (two.case, two.reason) == ("BASE", "AT_OR_ABOVE_MEDIAN")  # type: ignore[attr-defined]
    assert (one.paid_paisa, two.paid_paisa) == (1_368_000, 912_000)  # type: ignore[attr-defined]
    assert POOL - out.rewards_paisa == 1_124_146
    assert out.q == 0
    assert not out.scaled


def test_payout_penalty() -> None:
    """Row 4: rating 3 → r̂ 0.5; 1 revision → Π̂ 0.575; q 0.425 > 0.25; ε = 0.4965853037…;
    member 1 679,328, member 2 452,885, 1,147,787 back to the client; the fee isn't refunded."""
    out = evaluate(m2(3, 1, on_time=True), PARAMS)
    one, two = by_id(out)["m1"], by_id(out)["m2"]
    assert out.pi_hat == Decimal("0.575")
    assert out.q == Decimal("0.425")
    assert str(one.epsilon).startswith("0.4965853037")  # type: ignore[attr-defined]
    assert (one.paid_paisa, two.paid_paisa) == (679_328, 452_885)  # type: ignore[attr-defined]
    assert out.refund_paisa == 1_147_787
    assert out.refund_paisa == A - 679_328 - 452_885
    assert {m.case for m in out.members} == {"PENALTY"}
    assert one.adjustment_paisa == 679_328 - 1_368_000  # type: ignore[attr-defined]
    assert out.rewards_paisa == 0


def test_dispute_partial() -> None:
    """Row 5: the admin releases 60 % and refunds 40 %; the release is split 60/40 (the payment
    policy doesn't apply to admin decisions)."""
    paid, refund = partial_release(A, 6000, {"m1": 6000, "m2": 4000}, "m1")
    assert paid == {"m1": 820_800, "m2": 547_200}
    assert refund == 912_000
    assert sum(paid.values()) + refund == A


# --------------------------------------------------------------------------- branch examples


def test_late_is_one_day_after_the_baseline_EF_FR_PAY_3() -> None:  # noqa: N802
    """D209: the forecast's convention — finishing on day EF is on time, a day later is late."""
    assert is_on_time(8, 8)
    assert is_on_time(7, 8)
    assert not is_on_time(9, 8)
    on_time, late = (
        evaluate(m2(5, 0, on_time=True), PARAMS),
        evaluate(m2(5, 0, on_time=False), PARAMS),
    )
    assert by_id(on_time)["m1"].case == "REWARD"  # type: ignore[attr-defined]
    assert by_id(late)["m1"].case == "BASE"  # type: ignore[attr-defined]


def test_auto_approval_counts_as_four_stars() -> None:
    """r̂ = 0.75 → Π̂ = 0.825, q = 0.175 ≤ 0.25: a reward with factor 1 − e^{−0.3}."""
    assert AUTO_APPROVAL_RATING == 4
    pi_hat, q = quality(AUTO_APPROVAL_RATING, 0)
    assert (pi_hat, q) == (Decimal("0.825"), Decimal("0.175"))
    out = evaluate(m2(AUTO_APPROVAL_RATING, 0, on_time=True), PARAMS)
    expected = int(
        (Decimal(120_000) * (1 - Decimal("-0.3").exp())).to_integral_value("ROUND_FLOOR")
    )
    assert by_id(out)["m1"].reward_paisa == expected == 31_101  # type: ignore[attr-defined]


def test_penalty_epsilon_follows_A11() -> None:  # noqa: N802
    """ε = e^{−(q − q_max)·θ2} ∈ (0, 1]: a bigger quality gap means a smaller payment."""
    gaps = [evaluate(m2(r, 1, on_time=True), PARAMS) for r in (3, 2, 1)]
    paid = [by_id(o)["m1"].paid_paisa for o in gaps]  # type: ignore[attr-defined]
    assert paid == sorted(paid, reverse=True)
    assert all(0 < by_id(o)["m1"].epsilon <= 1 for o in gaps)  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- one test per equation


def test_eq20_quality_gap_is_one_minus_the_assessed_quality() -> None:
    """Eq. 20: q = Π − Π̂ with assigned Π = 1; Π̂ = 0.7·r̂ + 0.3·max(0, 1 − 0.25·revisions)."""
    assert quality(5, 0) == (Decimal("1"), Decimal("0"))
    assert quality(3, 1) == (Decimal("0.575"), Decimal("0.425"))  # §9.12.1 row 4
    assert quality(1, 4) == (Decimal("0"), Decimal("1"))


def test_eq21_three_branches() -> None:
    """Eq. 21: branch 1 when q ≤ q_max and on time, 2 when q > q_max, 3 otherwise (late)."""
    on_time = evaluate(m2(5, 0, on_time=True), PARAMS)
    penalty = evaluate(m2(3, 1, on_time=True), PARAMS)
    late = evaluate(m2(5, 0, on_time=False), PARAMS)
    assert {m.branch for m in on_time.members} == {1}
    assert {m.branch for m in penalty.members} == {2}
    assert {m.branch for m in late.members} == {3}
    # q exactly at q_max stays in branch 1 (≤): rating 4 with one revision is q = 0.25.
    assert quality(4, 1)[1] == PARAMS.q_max
    assert {m.branch for m in evaluate(m2(4, 1, on_time=True), PARAMS).members} == {1}


def test_eq22_reward_is_the_price_gap_times_one_minus_e() -> None:
    """Eq. 22: u = (V − cᵣ)·(1 − e^{(q − q_max)·θ1}) when V > cᵣ; §9.12.1 row 3 → 75,854."""
    one = by_id(evaluate(m2(5, 0, on_time=True), PARAMS))["m1"]
    with localcontext(MONEY_CONTEXT):  # the module's precision
        u = (Decimal(840_000) - Decimal(720_000)) * (1 - (Decimal("-0.25") * 4).exp())
    assert one.u == u  # type: ignore[attr-defined]
    assert one.u_paisa == 75_854  # type: ignore[attr-defined]


def test_eq23_penalty_factor_follows_A11() -> None:  # noqa: N802
    """Eq. 23 with A11's sign: ε = e^{−(q − q_max)·θ2}; §9.12.1 row 4: q 0.425 → 0.4965853037…"""
    one = by_id(evaluate(m2(3, 1, on_time=True), PARAMS))["m1"]
    with localcontext(MONEY_CONTEXT):
        epsilon = (-(Decimal("0.425") - Decimal("0.25")) * 4).exp()
    assert one.epsilon == epsilon  # type: ignore[attr-defined]
    assert one.paid_paisa == 679_328  # type: ignore[attr-defined]


def test_quality_for_zero_to_five_revisions() -> None:
    """The revision term 0.3·max(0, 1 − 0.25·revisions) floors at 0 after 4 revisions."""
    pi = [quality(5, n)[0] for n in range(6)]
    assert pi == [Decimal("1"), Decimal("0.925"), Decimal("0.85"), Decimal("0.775"),
                  Decimal("0.7"), Decimal("0.7")]  # fmt: skip
    assert quality(1, 0)[0] == Decimal("0.3")


def test_rewards_are_scaled_when_the_pool_runs_short() -> None:
    cheap = MemberIn("m2", 4000, price_paisa=3_000_000, slot_median_paisa=4_200_000)
    full = evaluate(m2(5, 0, on_time=True, members=(M1, cheap)), PARAMS)
    wanted = {m.member_id: m.u_paisa for m in full.members}
    assert wanted == {"m1": 75_854, "m2": 151_708}
    out = evaluate(m2(5, 0, on_time=True, pool=50_000, members=(M1, cheap)), PARAMS)
    total = sum(wanted.values())
    got = {m.member_id: m.reward_paisa for m in out.members}
    assert got == {mid: u * 50_000 // total for mid, u in wanted.items()}
    assert sum(got.values()) <= 50_000
    assert out.scaled
    assert all(m.scaled for m in out.members)


def test_no_bonus_pool_means_no_reward() -> None:
    out = evaluate(m2(5, 0, on_time=True, pool=None), PARAMS)
    one = by_id(out)["m1"]
    assert (one.case, one.reason, one.reward_paisa) == ("BASE", "NO_BONUS_POOL", 0)  # type: ignore[attr-defined]
    assert one.u_paisa == 75_854  # type: ignore[attr-defined]
    assert out.rewards_paisa == 0


def test_a_used_up_pool_and_an_unknown_median() -> None:
    out = evaluate(m2(5, 0, on_time=True, pool=0), PARAMS)
    assert by_id(out)["m1"].reason == "POOL_USED_UP"  # type: ignore[attr-defined]
    unknown = MemberIn("m1", 6000, price_paisa=3_600_000, slot_median_paisa=None)
    out = evaluate(m2(5, 0, on_time=True, members=(unknown, M2)), PARAMS)
    assert by_id(out)["m1"].reason == "NO_MARKET_PRICE"  # type: ignore[attr-defined]


def test_an_even_median_is_exact_and_v_is_floored_once() -> None:
    """D211: bids ৳42,000 and ৳42,000.03 → median 4,200,001.5 paisa. With a 90 % milestone,
    V = floor(4,200,001.5 × 0.9) = floor(3,780,001.35) = 3,780,001; flooring the median first
    would lose a paisa (4,200,001 × 0.9 = 3,780,000.9 → 3,780,000)."""
    member = MemberIn("m1", 10_000, price_paisa=3_600_000, slot_median_paisa=Decimal("4200001.5"))
    out = evaluate(MilestoneIn(A, 9000, 5, 0, True, "m1", (member,), POOL), PARAMS)
    assert by_id(out)["m1"].v_paisa == 3_780_001  # type: ignore[attr-defined]
    # An integer median gives the same V as the exact basis-point rule.
    whole = MemberIn("m1", 10_000, price_paisa=3_600_000, slot_median_paisa=4_200_000)
    out = evaluate(MilestoneIn(A, 9000, 5, 0, True, "m1", (whole,), POOL), PARAMS)
    assert by_id(out)["m1"].v_paisa == apply_bp(4_200_000, 9000)  # type: ignore[attr-defined]


def test_a_tiny_reward_floors_to_nothing() -> None:
    # cᵣ = floor(4,199,995 × 0.2) = 839,999 against V = 840,000: u = 1 × 0.632… → 0 paisa.
    near = MemberIn("m1", 6000, price_paisa=4_199_995, slot_median_paisa=4_200_000)
    out = evaluate(m2(5, 0, on_time=True, members=(near, M2)), PARAMS)
    one = by_id(out)["m1"]
    assert (one.u_paisa, one.reward_paisa) == (0, 0)  # type: ignore[attr-defined]
    assert (one.case, one.reason) == ("BASE", "REWARD_TOO_SMALL")  # type: ignore[attr-defined]


def test_zero_share_and_a_payment_that_floors_to_zero() -> None:
    """D182: a 0 % share or a payment that floors to 0 is a 0 payout (no ledger entry)."""
    idle = MemberIn("m2", 0, price_paisa=4_500_000, slot_median_paisa=4_200_000)
    out = evaluate(
        m2(5, 0, on_time=False, members=(MemberIn("m1", 10000, 3_600_000, 4_200_000), idle)),
        PARAMS,
    )
    assert by_id(out)["m2"].paid_paisa == 0  # type: ignore[attr-defined]
    tiny = evaluate(m2(1, 0, on_time=True, amount=1), PARAMS)
    assert sum(m.paid_paisa for m in tiny.members) + tiny.refund_paisa == 1
    assert by_id(tiny)["m2"].paid_paisa == 0  # type: ignore[attr-defined]


def test_the_remainder_goes_to_the_lead() -> None:
    three = (
        MemberIn("a", 3333, 1, None),
        MemberIn("b", 3333, 1, None),
        MemberIn("c", 3334, 1, None),
    )
    out = evaluate(MilestoneIn(100, 2000, 5, 0, False, "b", three, None), PARAMS)
    assert {m.member_id: m.base_paisa for m in out.members} == {"a": 33, "b": 34, "c": 33}


def test_every_paisa_is_accounted_for() -> None:
    for rating in range(1, 6):
        for revisions in range(4):
            for on_time in (True, False):
                out = evaluate(m2(rating, revisions, on_time=on_time), PARAMS)
                assert sum(m.paid_paisa for m in out.members) + out.refund_paisa == A
                assert out.rewards_paisa <= POOL
                assert all(0 <= m.paid_paisa <= m.base_paisa for m in out.members)


def test_the_policy_is_deterministic_and_recorded_as_decimal_strings() -> None:
    a, b = evaluate(m2(3, 1, on_time=True), PARAMS), evaluate(m2(3, 1, on_time=True), PARAMS)
    assert a == b
    record = policy_record(a.members[0], a, rating=3, revisions=1, on_time=True)
    assert record["q_i"] == "0.425"
    assert record["case"] == "PENALTY"
    assert record["epsilon"].startswith("0.4965853037")
    assert not any(isinstance(v, float) for v in record.values())


@pytest.mark.parametrize(
    "bad",
    [
        lambda: PolicyParams(q_max=0.25, theta1=Decimal(4), theta2=Decimal(4)),  # type: ignore[arg-type]
        lambda: PolicyParams(q_max=Decimal(0), theta1=Decimal(4), theta2=Decimal(4)),
        lambda: quality(0, 0),
        lambda: quality(6, 0),
        lambda: quality(5, -1),
        lambda: quality(True, 0),  # type: ignore[arg-type]
        lambda: evaluate(m2(5, 0, on_time=True, amount=-1), PARAMS),
        lambda: evaluate(m2(5, 0, on_time=True, pool=-1), PARAMS),
        lambda: evaluate(m2(5, 0, on_time=True, members=(M1, M1)), PARAMS),
    ],
)
def test_bad_inputs_are_refused(bad: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        bad()  # type: ignore[operator]
