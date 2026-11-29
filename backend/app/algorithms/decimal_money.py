"""Exact money arithmetic for the pure algorithms (spec §9.12.1 "Arithmetic and rounding rules").

`app/algorithms/` may import only `app/algorithms/` (the PURE layer rule), so it can't use
`app/core/money.py`. This module is that module's arithmetic, unchanged: the same fixed `Decimal`
context (precision 28, ROUND_HALF_EVEN for intermediate steps, no traps), conversion to paisa once
per amount with ROUND_FLOOR, basis points in exact integer arithmetic, and floats refused.
`tests/algorithms/test_decimal_money.py` proves the two agree (D208).
"""

from __future__ import annotations

from decimal import ROUND_FLOOR, ROUND_HALF_EVEN, Context, Decimal, Inexact, localcontext

BASIS_POINTS = 10_000

MONEY_CONTEXT = Context(prec=28, rounding=ROUND_HALF_EVEN, traps=[])


def dec(value: int | str | Decimal) -> Decimal:
    """An exact Decimal from an int, a decimal string or a Decimal; floats and bools refused."""
    if isinstance(value, bool) or not isinstance(value, int | str | Decimal):
        raise TypeError("money arithmetic takes int, str or Decimal (never float)")
    with localcontext(MONEY_CONTEXT):
        result = Decimal(value)
    if not result.is_finite():
        raise ValueError("money values must be finite")
    return result


def floor_paisa(value: Decimal) -> int:
    """A Decimal amount of paisa → integer paisa, ROUND_FLOOR (§9.12.1: once per amount)."""
    if not isinstance(value, Decimal) or not value.is_finite():
        raise TypeError("floor_paisa takes a finite Decimal")
    with localcontext(MONEY_CONTEXT) as ctx:
        ctx.traps[Inexact] = False
        return int(value.to_integral_value(rounding=ROUND_FLOOR))


def apply_bp(amount_paisa: int, bp: int) -> int:
    """`floor(amount × bp / 10000)` exactly (fees, shares, splits)."""
    if isinstance(amount_paisa, bool) or not isinstance(amount_paisa, int) or amount_paisa < 0:
        raise ValueError("amount_paisa must be a non-negative integer")
    if isinstance(bp, bool) or not isinstance(bp, int) or not 0 <= bp <= BASIS_POINTS:
        raise ValueError("basis points must be an integer within 0..10000")
    return (amount_paisa * bp) // BASIS_POINTS
