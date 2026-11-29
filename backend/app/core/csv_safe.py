"""Formula-safe CSV (D191, §14.5 "CSV injection").

A spreadsheet treats a cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return as a
formula. Every text cell that starts with one gets a leading `'`, so it shows as text. Amounts are
written by the caller as plain unsigned numbers (a separate column says what they are), so they
never need the prefix.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator, Sequence

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: str) -> str:
    """The text, made inert for spreadsheets; control characters other than tab are dropped."""
    text = "".join(ch for ch in value if ch == "\t" or ch >= " " or ch == "\r")
    # Some spreadsheets skip leading spaces before reading a formula: look past them too.
    return f"'{text}" if text.lstrip(" \u00a0").startswith(FORMULA_STARTS) else text


def rows_to_csv(header: Sequence[str], rows: Iterable[Sequence[str]]) -> Iterator[str]:
    """CSV text, a line at a time (header first), every cell made safe."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    for row in (header, *rows):
        writer.writerow([safe_cell(str(cell)) for cell in row])
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)
