"""The [PCS] payment policy, Eq. 20–23 (spec §9.12, §9.12.1; D188, D199, D209). PURE.

For one approved milestone, given the escrowed amount A, the split, the rating, the revisions,
whether it finished on time, each member's accepted price and their slot's median eligible bid,
the policy settings and the bonus pool still available, `evaluate` returns per member:

- base cᵢ = floor(A × bpᵢ / 10000), remainder to the lead (§9.12, D187);
- Π̂ = 0.7·r̂ + 0.3·max(0, 1 − 0.25·revisions), r̂ = (rating − 1)/4 (auto-approval: rating 4);
  q = 1 − Π̂ (Eq. 20, assigned quality Π = 1);
- Eq. 21's branch: 1 if q ≤ q_max and on time; 2 if q > q_max; 3 otherwise;
- branch 1: u = (V − cᵣ)·(1 − e^{(q − q_max)·θ1}) when V > cᵣ, else 0 (Eq. 22), where the reward's
  claimed cost cᵣ = floor(accepted price × milestone share / 10000) and V = floor(slot median ×
  milestone share / 10000): a bid prices the whole project, so its part for this milestone uses
  the milestone's share of the budget (§9.12 "× milestone share"; §9.12.1 row 3's 0.2 with a 60/40
  split; D9 item 5: the base and the reward use different c; D210);
- branch 2: ε = e^{−(q − q_max)·θ2} (Eq. 23, A11's sign) and the payment floor(ε × cᵢ); the rest of
  the escrow is refunded to the client inside the same release (D188);
- rewards are paid from the bonus pool; when the pool can't cover them all, each is scaled by the
  same factor pool ÷ Σu, floored per member (D188); no pool → no rewards.

The displayed case (D199): REWARD = branch 1 with a reward > 0; BASE = branch 1 without one, or
branch 3; PENALTY = branch 2. Each member also gets a `reason` code, which the services turn into
one plain sentence.

Every fraction is a `Decimal` in the money context; exponentials use `Decimal.exp()`; every
conversion to paisa is ROUND_FLOOR, once. Floats are refused.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
from typing import Any, Literal

from app.algorithms.decimal_money import BASIS_POINTS, MONEY_CONTEXT, apply_bp, dec, floor_paisa
from app.algorithms.splits import split_amount

Case = Literal["REWARD", "BASE", "PENALTY"]
# Why a member got what they got (the services word it; paper terms stay in "Policy details").
Reason = Literal[
    "REWARD",  # on time, quality gap within q_max, price below the market median
    "AT_OR_ABOVE_MEDIAN",  # V ≤ cᵣ: no reward
    "NO_MARKET_PRICE",  # no median known for the slot: no reward
    "NO_BONUS_POOL",  # the client didn't fund a pool
    "REWARD_TOO_SMALL",  # u floors to 0 paisa
    "POOL_USED_UP",  # scaled down to 0 paisa
    "LATE",  # Eq. 21 branch 3: finished after the planned date, quality fine
    "QUALITY",  # Eq. 21 branch 2: quality gap above q_max
    "FIXED_PRICE",  # a change order: its price was agreed separately (`fixed_price`)
]

AUTO_APPROVAL_RATING = 4  # r̂ = 0.75 (§9.12)
_SEVEN_TENTHS = Decimal("0.7")
_THREE_TENTHS = Decimal("0.3")
_QUARTER = Decimal("0.25")


@dataclass(frozen=True)
class PolicyParams:
    """`pay.q_max`, `pay.theta1`, `pay.theta2` (§6.2) as exact decimals."""

    q_max: Decimal
    theta1: Decimal
    theta2: Decimal

    def __post_init__(self) -> None:
        for name in ("q_max", "theta1", "theta2"):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be a positive Decimal")


@dataclass(frozen=True)
class MemberIn:
    member_id: str
    share_bp: int
    price_paisa: int  # the member's accepted bid price (a replacement: their own)
    # Median eligible bid for their slot at formation; with an even count it is the mean of the
    # middle two, which may end in half a paisa, so it is exact here and V is floored once (D211).
    slot_median_paisa: int | Decimal | None


@dataclass(frozen=True)
class MilestoneIn:
    amount_paisa: int  # A, the escrowed amount after the fee
    milestone_share_bp: int  # the milestone's share of the budget (V and cᵣ, D210)
    rating: int  # 1–5; auto-approval uses AUTO_APPROVAL_RATING
    revisions: int  # the milestone's revision_count
    on_time: bool  # see `is_on_time`
    lead_id: str | None
    members: tuple[MemberIn, ...]
    bonus_available_paisa: int | None  # None: no bonus pool was funded


@dataclass(frozen=True)
class MemberOut:
    member_id: str
    share_bp: int
    base_paisa: int
    paid_paisa: int  # what the release pays (base, or floor(ε × base))
    reward_paisa: int  # paid from the bonus pool after any scaling
    branch: int  # Eq. 21: 1, 2 or 3
    case: Case
    reason: Reason
    u: Decimal  # Eq. 22 before flooring (0 outside branch 1)
    u_paisa: int  # floor(u), before scaling
    epsilon: Decimal | None  # Eq. 23 (branch 2 only)
    v_paisa: int | None
    c_reward_paisa: int | None
    scaled: bool

    @property
    def adjustment_paisa(self) -> int:
        """+reward, or −(base − paid) for a penalty, 0 otherwise (`payouts.adjustment_paisa`)."""
        return self.reward_paisa if self.case == "REWARD" else self.paid_paisa - self.base_paisa


@dataclass(frozen=True)
class ReleaseOut:
    pi_hat: Decimal
    q: Decimal
    members: tuple[MemberOut, ...]
    refund_paisa: int  # back to the client inside the RELEASE (penalties only)
    rewards_paisa: int  # Σ rewards from the pool
    scaled: bool  # the pool couldn't cover every reward


def is_on_time(finish_day: int, baseline_ef: int) -> bool:
    """§9.12 `on_time = actual_finish ≤ baseline EF`, both as project days from the start, in the
    forecast's convention (a milestone finishing on day EF is on time; D209)."""
    return finish_day <= baseline_ef


def quality(rating: int, revisions: int) -> tuple[Decimal, Decimal]:
    """(Π̂, q) for a rating 1–5 and a revision count (§9.12, Eq. 20)."""
    if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:  # noqa: PLR2004
        raise ValueError("rating must be 1 to 5")
    if isinstance(revisions, bool) or not isinstance(revisions, int) or revisions < 0:
        raise ValueError("revisions must be a non-negative integer")
    with localcontext(MONEY_CONTEXT):
        r_hat = (dec(rating) - 1) / 4
        pi_hat = _SEVEN_TENTHS * r_hat + _THREE_TENTHS * max(Decimal(0), 1 - _QUARTER * revisions)
        return pi_hat, 1 - pi_hat


def _branch(q: Decimal, on_time: bool, q_max: Decimal) -> int:
    if q <= q_max and on_time:
        return 1
    if q > q_max:
        return 2
    return 3


def _reward(
    m: MemberIn, milestone_bp: int, q: Decimal, p: PolicyParams
) -> tuple[Decimal, int | None, int | None]:
    """(u, V, cᵣ) for a branch-1 member (Eq. 22), both prices × the milestone's share (D210)."""
    c_reward = apply_bp(m.price_paisa, milestone_bp)
    if m.slot_median_paisa is None:
        return Decimal(0), None, c_reward
    with localcontext(MONEY_CONTEXT):
        v = floor_paisa(dec(m.slot_median_paisa) * milestone_bp / BASIS_POINTS)
    if v <= c_reward:
        return Decimal(0), v, c_reward
    with localcontext(MONEY_CONTEXT):
        factor = 1 - ((q - p.q_max) * p.theta1).exp()
        return (dec(v) - dec(c_reward)) * factor, v, c_reward


def _scale(wanted: Mapping[str, int], pool: int | None) -> tuple[dict[str, int], bool]:
    """Rewards after the pool: all, scaled by pool ÷ Σu (floored each), or none without a pool."""
    total = sum(wanted.values())
    if pool is None:
        return dict.fromkeys(wanted, 0), False
    if total <= pool:
        return dict(wanted), False
    return {m: (u * pool) // total for m, u in wanted.items()}, True


def _case_and_reason(  # noqa: PLR0911 - one return per documented reason
    branch: int,
    *,
    reward: int,
    no_median: bool,
    at_or_above_median: bool,
    no_pool: bool,
    too_small: bool,
) -> tuple[Case, Reason]:
    """The displayed case (D199) and why, in the order a person would ask."""
    if branch == 2:  # noqa: PLR2004
        return "PENALTY", "QUALITY"
    if branch == 3:  # noqa: PLR2004
        return "BASE", "LATE"
    if reward > 0:
        return "REWARD", "REWARD"
    if no_median:
        return "BASE", "NO_MARKET_PRICE"
    if at_or_above_median:
        return "BASE", "AT_OR_ABOVE_MEDIAN"
    if no_pool:
        return "BASE", "NO_BONUS_POOL"
    if too_small:
        return "BASE", "REWARD_TOO_SMALL"
    return "BASE", "POOL_USED_UP"


def evaluate(milestone: MilestoneIn, params: PolicyParams) -> ReleaseOut:
    """Every member's payment for one approved milestone (Eq. 20–23)."""
    if milestone.amount_paisa < 0:
        raise ValueError("amount_paisa can't be negative")
    if milestone.bonus_available_paisa is not None and milestone.bonus_available_paisa < 0:
        raise ValueError("the bonus pool can't be negative")
    shares = {m.member_id: m.share_bp for m in milestone.members}
    if len(shares) != len(milestone.members):
        raise ValueError("a member appears twice")
    bases = split_amount(milestone.amount_paisa, shares, milestone.lead_id)
    pi_hat, q = quality(milestone.rating, milestone.revisions)
    branch = _branch(q, milestone.on_time, params.q_max)

    raw: dict[str, tuple[Decimal, int | None, int | None]] = {}
    epsilon: Decimal | None = None
    paid: dict[str, int] = {}
    if branch == 2:  # noqa: PLR2004
        with localcontext(MONEY_CONTEXT):
            epsilon = (-(q - params.q_max) * params.theta2).exp()
            paid = {mid: floor_paisa(epsilon * base) for mid, base in bases.items()}
    else:
        paid = dict(bases)
    if branch == 1:
        raw = {
            m.member_id: _reward(m, milestone.milestone_share_bp, q, params)
            for m in milestone.members
        }
    wanted = {mid: floor_paisa(u) for mid, (u, _v, _c) in raw.items()}
    rewards, scaled = _scale(wanted, milestone.bonus_available_paisa) if raw else ({}, False)

    out: list[MemberOut] = []
    for m in sorted(milestone.members, key=lambda x: x.member_id):
        u, v, c_reward = raw.get(m.member_id, (Decimal(0), None, None))
        reward = rewards.get(m.member_id, 0)
        case, reason = _case_and_reason(
            branch,
            reward=reward,
            no_median=m.slot_median_paisa is None,
            at_or_above_median=v is not None and c_reward is not None and v <= c_reward,
            no_pool=milestone.bonus_available_paisa is None,
            too_small=wanted.get(m.member_id, 0) == 0,
        )
        out.append(
            MemberOut(
                member_id=m.member_id,
                share_bp=m.share_bp,
                base_paisa=bases[m.member_id],
                paid_paisa=paid[m.member_id],
                reward_paisa=reward if case == "REWARD" else 0,
                branch=branch,
                case=case,
                reason=reason,
                u=u,
                u_paisa=wanted.get(m.member_id, 0),
                epsilon=epsilon,
                v_paisa=v,
                c_reward_paisa=c_reward,
                scaled=scaled,
            )
        )
    refund = milestone.amount_paisa - sum(paid.values())
    return ReleaseOut(
        pi_hat=pi_hat,
        q=q,
        members=tuple(out),
        refund_paisa=refund,
        rewards_paisa=sum(o.reward_paisa for o in out),
        scaled=scaled,
    )


def fixed_price(release: ReleaseOut) -> ReleaseOut:
    """A change order is paid exactly as agreed (D397): Eq. 21–23 compare a price with a share of
    the project's budget, and a change order has none, so there is no reward and no penalty."""
    members = tuple(
        replace(
            m,
            paid_paisa=m.base_paisa,
            reward_paisa=0,
            branch=3,
            case="BASE",
            reason="FIXED_PRICE",
            u=Decimal(0),
            u_paisa=0,
            epsilon=None,
            v_paisa=None,
            c_reward_paisa=None,
            scaled=False,
        )
        for m in release.members
    )
    return replace(release, members=members, refund_paisa=0, rewards_paisa=0, scaled=False)


def partial_release(
    amount_paisa: int, release_bp: int, shares: Mapping[str, int], lead: str | None
) -> tuple[dict[str, int], int]:
    """An admin's partial dispute decision (§9.12.1 row 5; Phase 12 calls it): release
    floor(A × release_bp / 10000) split by the shares (remainder to the lead), refund the rest.
    The payment policy doesn't apply to admin decisions."""
    released = apply_bp(amount_paisa, release_bp)
    return split_amount(released, shares, lead), amount_paisa - released


def policy_record(
    member: MemberOut, release: ReleaseOut, *, rating: int, revisions: int, on_time: bool
) -> dict[str, Any]:
    """`payouts.policy` (D188): the inputs and results as decimal strings, never floats."""
    return {
        "q_i": str(release.q),
        "pi_hat": str(release.pi_hat),
        "branch": member.branch,
        "case": member.case,
        "reason": member.reason,
        "u": str(member.u),
        "u_paisa": member.u_paisa,
        "epsilon": None if member.epsilon is None else str(member.epsilon),
        "V_i": member.v_paisa,
        "c_reward": member.c_reward_paisa,
        "on_time": on_time,
        "rating": rating,
        "revisions": revisions,
        "scaled": member.scaled,
    }
