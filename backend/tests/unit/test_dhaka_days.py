"""Admin date filters are whole Asia/Dhaka days (D278): a day starts at 18:00 UTC the day
before (UTC+6, no daylight saving)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.core.clock import dhaka_day_start

pytestmark = pytest.mark.unit


def test_a_dhaka_day_starts_at_18_utc_the_day_before() -> None:
    assert dhaka_day_start(date(2026, 12, 6)) == datetime(2026, 12, 5, 18, tzinfo=UTC)
    assert dhaka_day_start(date(2026, 1, 1)) == datetime(2025, 12, 31, 18, tzinfo=UTC)
