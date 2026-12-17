"""Review aggregation rules (spec §9.14 rules 2–7; D229, D245, D255, D256). PURE.

Rule 1 (only participants review) is enforced at write time (`services/reviews.py`). Here:

2. **one voice per client:** a client's overalls for one developer over the last 365 days
   collapse to their trust-weighted mean (`one_voice`);
3. **consistency:** the client's normalised timeliness and quality against Eq. 11's term and Π̂;
   `diff > threshold` → × 0.5 and INCONSISTENT; `> 0.6` with a 1 or 5 rating → a CONSISTENCY
   flag too (`consistency`, D255);
4. **peer outlier:** more than 0.4 from the team median for that reviewee with no comment →
   × 0.5 and OUTLIER (`is_outlier`);
5. **trimmed weighted mean** with ≥ 5 values: drop the top and bottom 10 %, at least one each
   (`trimmed_mean`);
6. **contested or flagged → weight 0** until decided (`final_weight`, D256);
7. **Bayesian smoothing for display only:** `(m·μ + Σw·r)/(m + Σw)` (`bayes_display`); never
   used by the reputation engine.

Every weight is a `Decimal` in [0, 1]; `flags` say why it is what it is, so the screens and the
admin can explain each number. In `pcs_replication` mode none of this applies (§9.0): the caller
weighs every review 1 (`trust.weighted_mean` does that).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from app.algorithms.trust import weighted_mean

ZERO = Decimal(0)
ONE = Decimal(1)
HALF = Decimal("0.5")
FOUR = Decimal(4)
OUTLIER_GAP = Decimal("0.4")  # §9.14 rule 4
FLAG_GAP = Decimal("0.6")  # §9.14 rule 3: raise a CONSISTENCY flag above this
ONE_VOICE_DAYS = 365  # §9.14 rule 2: "12 months" (D256)
TRIM_MIN_VALUES = 5  # §9.14 rule 5
TRIM_SHARE = Decimal("0.1")

INCONSISTENT = "INCONSISTENT"
OUTLIER = "OUTLIER"
CONTESTED = "CONTESTED"
FLAGGED = "FLAGGED"


def normalize(stars: int) -> Decimal:
    """§9.0: a 1–5 star rating r becomes (r − 1)/4 in [0, 1]."""
    if isinstance(stars, bool) or not 1 <= stars <= 5:  # noqa: PLR2004 - the star scale
        raise ValueError("a rating is 1 to 5 stars")
    return (Decimal(stars) - ONE) / FOUR


def _unit(value: Decimal, name: str) -> Decimal:
    if not ZERO <= value <= ONE:
        raise ValueError(f"{name} must be between 0 and 1")
    return value


# --------------------------------------------------------------------------- rule 2


@dataclass(frozen=True)
class DatedRating:
    """One of a client's normalised overalls for a developer, at its project's completion."""

    at: datetime
    value: Decimal
    weight: Decimal


def one_voice(ratings: Sequence[DatedRating], as_of: datetime) -> Decimal | None:
    """Rule 2: the client's ratings within the 365 days up to `as_of` (inclusive) as one
    trust-weighted mean; None when none counts (no rating, or every weight 0)."""
    since = as_of - timedelta(days=ONE_VOICE_DAYS)
    kept = [r for r in ratings if since <= r.at <= as_of]
    for r in kept:
        _unit(r.value, "a rating")
    return weighted_mean([r.value for r in kept], [r.weight for r in kept])


# --------------------------------------------------------------------------- rule 3


@dataclass(frozen=True)
class Consistency:
    diff: Decimal
    inconsistent: bool
    raise_flag: bool


def consistency(
    *,
    timeliness_stars: int,
    quality_stars: int,
    measured_t: Decimal,
    pi_hat: Decimal | None,
    threshold: Decimal,
) -> Consistency:
    """Rule 3 (D255): each category against its evidence; the larger gap decides."""
    _unit(measured_t, "T")
    _unit(threshold, "the threshold")
    gaps = [(abs(normalize(timeliness_stars) - measured_t), timeliness_stars)]
    if pi_hat is not None:
        gaps.append((abs(normalize(quality_stars) - _unit(pi_hat, "Π̂")), quality_stars))
    diff, stars = max(gaps, key=lambda g: g[0])
    extreme = stars in (1, 5)
    return Consistency(diff=diff, inconsistent=diff > threshold,
                       raise_flag=diff > FLAG_GAP and extreme)  # fmt: skip


def eq11_term(t_days: int, deadline_days: int) -> Decimal:
    """The measured timeliness rule 3 compares with: 1 − min(t/T^d, 1) (Eq. 11 with A2)."""
    if t_days < 0 or deadline_days < 1:
        raise ValueError("days must be non-negative and the deadline at least 1")
    return ONE - min(ONE, Decimal(t_days) / Decimal(deadline_days))


def pi_hat(q_values: Sequence[Decimal]) -> Decimal | None:
    """Π̂ = the mean of 1 − q over the developer's payouts in the project (D188); None without
    payouts."""
    if not q_values:
        return None
    return sum((ONE - _unit(q, "q") for q in q_values), ZERO) / Decimal(len(q_values))


# --------------------------------------------------------------------------- rule 4


def is_outlier(value: Decimal, team_values: Sequence[Decimal], *, has_comment: bool) -> bool:
    """Rule 4: more than 0.4 from the median of the team's scores for this reviewee (this one
    included), and no comment to explain it."""
    _unit(value, "a peer score")
    if has_comment or not team_values:
        return False
    values = sorted(_unit(v, "a peer score") for v in team_values)
    mid = len(values) // 2
    median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
    return abs(value - median) > OUTLIER_GAP


# --------------------------------------------------------------------------- rules 3, 4, 6


@dataclass(frozen=True)
class Weighed:
    """A review's final weight and why (stored on the review, D229)."""

    weight: Decimal
    flags: tuple[str, ...]


def final_weight(
    trust: Decimal,
    *,
    inconsistent: bool = False,
    outlier: bool = False,
    contested: bool = False,
    flagged: bool = False,
) -> Weighed:
    """The trust, halved for rule 3 and rule 4, and 0 while contested or flagged (rule 6)."""
    weight = _unit(trust, "trust")
    flags: list[str] = []
    if inconsistent:
        weight *= HALF
        flags.append(INCONSISTENT)
    if outlier:
        weight *= HALF
        flags.append(OUTLIER)
    if contested:
        weight = ZERO
        flags.append(CONTESTED)
    if flagged:
        weight = ZERO
        flags.append(FLAGGED)
    return Weighed(weight=weight, flags=tuple(flags))


# --------------------------------------------------------------------------- rule 5


def trimmed_mean(values: Sequence[Decimal], weights: Sequence[Decimal]) -> Decimal | None:
    """Rule 5: with ≥ 5 counting values drop the top and bottom 10 % (at least one each), then
    the weighted mean; fewer values are averaged as they are. Values with weight 0 don't count.
    None when nothing counts."""
    if len(values) != len(weights):
        raise ValueError("values and weights must have the same length")
    pairs = sorted(
        ((_unit(v, "a rating"), w) for v, w in zip(values, weights, strict=True) if w > 0),
        key=lambda p: (p[0], p[1]),
    )
    if len(pairs) >= TRIM_MIN_VALUES:
        cut = max(1, math.floor(len(pairs) * TRIM_SHARE))
        pairs = pairs[cut:-cut]
    return weighted_mean([p[0] for p in pairs], [p[1] for p in pairs])


# --------------------------------------------------------------------------- rule 7


def bayes_display(
    values: Sequence[Decimal], weights: Sequence[Decimal], *, m: int, mu: Decimal
) -> Decimal | None:
    """Rule 7, display only: (m·μ + Σw·r)/(m + Σw). None when there is nothing to show (no
    weight and m = 0)."""
    if len(values) != len(weights):
        raise ValueError("values and weights must have the same length")
    if m < 0 or any(w < 0 for w in weights):
        raise ValueError("m and weights must not be negative")
    _unit(mu, "μ")
    total = sum(weights, ZERO)
    if m == 0 and total == 0:
        return None
    acc = sum((_unit(v, "a rating") * w for v, w in zip(values, weights, strict=True)), ZERO)
    return (Decimal(m) * mu + acc) / (Decimal(m) + total)
