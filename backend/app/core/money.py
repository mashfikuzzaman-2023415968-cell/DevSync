"""Money helpers: integer paisa storage, Decimal arithmetic (spec §0.2 rule 10, §9.12.1).

Why Decimal: fees, splits, rewards and penalties need fractions and exponentials,
and binary floating point cannot represent them exactly. All fractional work
runs in one fixed context (precision 28, ROUND_HALF_EVEN for intermediate
steps) and is converted to paisa exactly once with an explicitly named rounding
mode. Floats are never accepted.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import (
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    Inexact,
    localcontext,
)

PAISA_PER_TAKA = 100
BASIS_POINTS = 10_000

MONEY_CONTEXT = Context(prec=28, rounding=ROUND_HALF_EVEN, traps=[])

ALLOWED_ROUNDING = frozenset({ROUND_FLOOR, ROUND_HALF_EVEN})


def to_decimal(value: int | str | Decimal) -> Decimal:
    """Convert an int, decimal string or Decimal to Decimal; floats are rejected."""
    if isinstance(value, bool) or not isinstance(value, int | str | Decimal):
        raise TypeError("Money values must be int, str or Decimal (never float)")
    with localcontext(MONEY_CONTEXT):
        result = Decimal(value)
    if not result.is_finite():
        raise ValueError("Money values must be finite")
    return result


def to_paisa(value: Decimal, rounding: str) -> int:
    """Convert a Decimal amount of paisa to an integer with an explicit rounding mode."""
    if rounding not in ALLOWED_ROUNDING:
        raise ValueError(f"Unsupported rounding mode: {rounding}")
    if not value.is_finite():
        raise ValueError("Cannot convert a non-finite value to paisa")
    with localcontext(MONEY_CONTEXT) as ctx:
        ctx.traps[Inexact] = False
        return int(value.to_integral_value(rounding=rounding))


def apply_basis_points(amount_paisa: int, bp: int) -> int:
    """`floor(amount × bp / 10000)` in exact integer arithmetic (used for fees and splits)."""
    if amount_paisa < 0:
        raise ValueError("amount_paisa must be non-negative")
    if not 0 <= bp <= BASIS_POINTS:
        raise ValueError("basis points must be within 0..10000")
    return (amount_paisa * bp) // BASIS_POINTS


def milestone_gross(
    budget_paisa: int, change_orders_paisa: int, share_bp: int, fixed_gross_paisa: int | None
) -> int:
    """What the client pays for one milestone (D372, D396): a change order's own price, or the
    share of the budget as it was agreed, without the change orders added to it since."""
    if fixed_gross_paisa is not None:
        return fixed_gross_paisa
    if not 0 <= change_orders_paisa <= budget_paisa:
        raise ValueError("change orders are part of the budget")
    return apply_basis_points(budget_paisa - change_orders_paisa, share_bp)


def gross_weights_bp(grosses: Sequence[int]) -> list[int]:
    """Each amount's part of the total in whole basis points that sum to 10 000 (largest
    remainder, earlier first on a tie); all zero when there is no money (D397)."""
    if any(g < 0 for g in grosses):
        raise ValueError("amounts must be non-negative")
    total = sum(grosses)
    if total == 0:
        return [0] * len(grosses)
    weights = [g * BASIS_POINTS // total for g in grosses]
    left = BASIS_POINTS - sum(weights)
    by_remainder = sorted(
        range(len(grosses)), key=lambda i: (-(grosses[i] * BASIS_POINTS % total), i)
    )
    for i in by_remainder[:left]:
        weights[i] += 1
    return weights


MINUS = "−"  # "−", the same sign the frontend shows (D199)


def _group(digits: str) -> str:
    """Bangladeshi/Indian grouping: the last 3 digits, then pairs (1,20,00,000)."""
    if len(digits) <= 3:  # noqa: PLR2004 - grouping rule
        return digits
    head, tail = digits[:-3], digits[-3:]
    pairs: list[str] = []
    while len(head) > 2:  # noqa: PLR2004
        pairs.insert(0, head[-2:])
        head = head[:-2]
    if head:
        pairs.insert(0, head)
    return ",".join([*pairs, tail])


def format_taka(amount_paisa: int) -> str:
    """The one money format on every layer (D199): `৳12,500` when there are no paisa, otherwise
    `৳758.54`; Bangladeshi grouping; negatives with `−` (U+2212). Integer arithmetic only, the
    same rule as the frontend's `formatMoney` (shared test vectors)."""
    if isinstance(amount_paisa, bool) or not isinstance(amount_paisa, int):
        raise TypeError("format_taka takes integer paisa")
    sign = MINUS if amount_paisa < 0 else ""
    taka, paisa = divmod(abs(amount_paisa), PAISA_PER_TAKA)
    fraction = f".{paisa:02d}" if paisa else ""
    return f"{sign}৳{_group(str(taka))}{fraction}"
