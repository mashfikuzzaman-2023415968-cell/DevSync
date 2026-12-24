"""Working days in Bangladesh (D380): Sunday to Thursday, minus the holidays in settings."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.workdays import DHAKA, MAX_WORKING_DAYS, add_working_days, is_working_day

pytestmark = pytest.mark.unit


def dhaka(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=DHAKA)  # type: ignore[misc,arg-type]


@pytest.mark.parametrize(
    ("start", "days", "holidays", "due"),
    [
        (dhaka(2026, 12, 21, 10), 3, (), dhaka(2026, 12, 24, 10)),
        (dhaka(2026, 12, 23, 15), 3, (), dhaka(2026, 12, 28, 15)),  # Friday and Saturday skipped
        (dhaka(2026, 12, 25, 14), 3, (), dhaka(2026, 12, 30)),  # a Friday counts from Sunday 00:00
        (dhaka(2026, 12, 26, 23, 59), 1, (), dhaka(2026, 12, 28)),
        (dhaka(2026, 12, 30, 11), 3, (date(2026, 12, 31),), dhaka(2027, 1, 5, 11)),
        (dhaka(2026, 12, 31, 9), 1, (date(2026, 12, 31),), dhaka(2027, 1, 4)),  # a holiday start
        (dhaka(2026, 12, 24, 23, 59, 59), 1, (), dhaka(2026, 12, 27, 23, 59, 59)),
    ],
)
def test_the_deadline(
    start: datetime, days: int, holidays: tuple[date, ...], due: datetime
) -> None:
    got = add_working_days(start, days, frozenset(holidays))
    assert got == due
    assert got.tzinfo is UTC


def test_the_day_is_the_one_in_dhaka_not_in_utc() -> None:
    # Thursday 20:00 UTC is already Friday in Dhaka, so the count starts on Sunday.
    assert add_working_days(datetime(2026, 12, 24, 20, tzinfo=UTC), 1) == dhaka(2026, 12, 28)


@pytest.mark.parametrize("days", [0, -1, MAX_WORKING_DAYS + 1, True])
def test_a_bad_number_of_days_is_refused(days: int) -> None:
    with pytest.raises(ValueError, match="days must be"):
        add_working_days(dhaka(2026, 12, 21), days)


def test_a_start_without_a_time_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        add_working_days(datetime(2026, 12, 21), 1)


@given(
    st.datetimes(datetime(2026, 1, 1), datetime(2028, 1, 1), timezones=st.just(UTC)),
    st.integers(1, MAX_WORKING_DAYS),
    st.frozensets(st.dates(date(2026, 1, 1), date(2028, 6, 1)), max_size=20),
)
def test_the_deadline_is_a_working_day_with_the_right_count(
    start: datetime, days: int, holidays: frozenset[date]
) -> None:
    due = add_working_days(start, days, holidays)
    first, last = start.astimezone(DHAKA).date(), due.astimezone(DHAKA).date()
    assert is_working_day(last, holidays)
    between = [first + timedelta(days=i) for i in range(1, (last - first).days + 1)]
    # A start on a day off counts from the next working day, which is then day zero.
    extra = 0 if is_working_day(first, holidays) else 1
    assert sum(is_working_day(d, holidays) for d in between) == days + extra
    assert add_working_days(start, days, holidays | {last}) > due
