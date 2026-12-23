"""Teamwork rating for one project, Γₘⁿ (spec §9.1.5; D228). PURE.

    help  = min(1, (blockers_answered + code_reviews_given_on_teammates_PRs) / 8)
    Γₘⁿ   = 0.8 · peer + 0.2 · help        (no peer reviews: 0.8 · 0.5 + 0.2 · help)

`peer` is the trust-weighted mean of the teammates' normalised overall scores after §9.14's rules
(`review_rules.aggregate`). Code reviews on teammates' pull requests come from the
project's GitHub repository and are 0 without one (D332).
"""

from __future__ import annotations

from decimal import Decimal

ZERO = Decimal(0)
ONE = Decimal(1)
HELP_FULL = 8
W_PEER, W_HELP = Decimal("0.8"), Decimal("0.2")
NO_PEER = Decimal("0.5")


def help_score(blockers_answered: int, code_reviews_given: int = 0) -> Decimal:
    """min(1, (blockers answered + code reviews given) / 8)."""
    if blockers_answered < 0 or code_reviews_given < 0:
        raise ValueError("counts must not be negative")
    return min(ONE, Decimal(blockers_answered + code_reviews_given) / Decimal(HELP_FULL))


def gamma_team(peer: Decimal | None, help_: Decimal) -> Decimal:
    """Γₘⁿ = 0.8·peer + 0.2·help; without peer reviews peer counts as 0.5."""
    for name, value in (("peer", peer), ("help", help_)):
        if value is not None and not ZERO <= value <= ONE:
            raise ValueError(f"{name} must be between 0 and 1")
    return W_PEER * (NO_PEER if peer is None else peer) + W_HELP * help_
