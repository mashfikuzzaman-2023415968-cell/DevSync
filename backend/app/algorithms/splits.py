"""Contribution splits (spec §9.13, §9.12 "remainder to lead"; D187). PURE.

- `suggest_shares`: each member's share of the milestone's DONE task estimate hours, in basis
  points by largest-remainder rounding (ties by member id), summing to exactly 10000; no DONE
  hours → equal shares. The 0.3 × merged-PRs term of §9.13 arrives with GitHub data (Phase 13);
  until then the task share is the whole suggestion, as §9.13 allows.
- `split_amount`: cᵢ = floor(A × bpᵢ / 10000); the paisa left over go to the lead when the lead is
  in the split, otherwise to the member with the largest share (ties by member id) (D187).

Exact arithmetic only: hours are Decimals turned into Fractions, never floats.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from fractions import Fraction

from app.algorithms.decimal_money import BASIS_POINTS, apply_bp


class SplitError(ValueError):
    """Shares that can't be a split (members, bounds, sum)."""


def _check_members(members: Sequence[str]) -> list[str]:
    ordered = sorted(members)
    if not ordered:
        raise SplitError("a split needs at least one member")
    if len(set(ordered)) != len(ordered):
        raise SplitError("a member appears twice")
    return ordered


def suggest_shares(members: Sequence[str], done_hours: Mapping[str, Decimal]) -> dict[str, int]:
    """Basis points per member from their DONE task estimate hours (§9.13); exactly 10000."""
    ordered = _check_members(members)
    weights: dict[str, Fraction] = {}
    for m in ordered:
        hours = done_hours.get(m, Decimal(0))
        if isinstance(hours, bool) or not isinstance(hours, int | Decimal):
            raise TypeError("hours are Decimal (never float)")
        if hours < 0:
            raise SplitError("hours can't be negative")
        weights[m] = Fraction(hours)
    total = sum(weights.values(), Fraction(0))
    if total == 0:
        weights = dict.fromkeys(ordered, Fraction(1))
        total = Fraction(len(ordered))
    exact = {m: BASIS_POINTS * w / total for m, w in weights.items()}
    shares = {m: v.numerator // v.denominator for m, v in exact.items()}  # exact floor
    left = BASIS_POINTS - sum(shares.values())
    # Largest remainder first; equal remainders go to the smaller member id (stable, D140).
    by_remainder = sorted(ordered, key=lambda m: (-(exact[m] - shares[m]), m))
    for m in by_remainder[:left]:
        shares[m] += 1
    return shares


def validate_shares(shares: Mapping[str, int], members: Sequence[str]) -> None:
    """Shares for exactly the split's members, each 0..10000, summing to 10000."""
    ordered = _check_members(members)
    if sorted(shares) != ordered:
        raise SplitError("shares must name exactly the split's members")
    for bp in shares.values():
        if isinstance(bp, bool) or not isinstance(bp, int) or not 0 <= bp <= BASIS_POINTS:
            raise SplitError("each share is a whole number of basis points from 0 to 10000")
    if sum(shares.values()) != BASIS_POINTS:
        raise SplitError("shares must add up to exactly 100.00 %")


def remainder_recipient(shares: Mapping[str, int], lead: str | None) -> str:
    """The lead if in the split, else the largest share (ties: the smaller member id)."""
    if lead is not None and lead in shares:
        return lead
    return min(shares, key=lambda m: (-shares[m], m))


def split_amount(amount_paisa: int, shares: Mapping[str, int], lead: str | None) -> dict[str, int]:
    """Base payments cᵢ = floor(A × bpᵢ / 10000), remainder to `remainder_recipient`; Σ = A."""
    validate_shares(shares, list(shares))
    bases = {m: apply_bp(amount_paisa, bp) for m, bp in shares.items()}
    bases[remainder_recipient(shares, lead)] += amount_paisa - sum(bases.values())
    return bases
