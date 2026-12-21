"""Admin date filters are whole Asia/Dhaka days (D278): a day starts at 18:00 UTC the day
before (UTC+6, no daylight saving)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.core.clock import EARLIEST, LATEST, dhaka_day_after, dhaka_day_start

pytestmark = pytest.mark.unit


def test_a_dhaka_day_starts_at_18_utc_the_day_before() -> None:
    assert dhaka_day_start(date(2026, 12, 6)) == datetime(2026, 12, 5, 18, tzinfo=UTC)
    assert dhaka_day_start(date(2026, 1, 1)) == datetime(2025, 12, 31, 18, tzinfo=UTC)


def test_a_to_filter_ends_where_the_next_dhaka_day_starts() -> None:
    assert dhaka_day_after(date(2026, 12, 6)) == datetime(2026, 12, 6, 18, tzinfo=UTC)
    assert dhaka_day_after(date(2026, 12, 31)) == datetime(2026, 12, 31, 18, tzinfo=UTC)


def test_the_first_and_last_dates_are_bounds_not_errors() -> None:
    # Phase 13 gate p13b: schemathesis sent from=0001-01-01, whose Dhaka midnight lies before
    # year 1 in UTC, and the admin ledger answered 500. 9999-12-31 has no next day.
    assert dhaka_day_start(date.min) == EARLIEST
    assert EARLIEST < dhaka_day_start(date(1, 1, 2)) < dhaka_day_after(date(1, 1, 2))
    assert dhaka_day_after(date.max) == LATEST
    assert dhaka_day_start(date.max) == datetime(9999, 12, 30, 18, tzinfo=UTC)
