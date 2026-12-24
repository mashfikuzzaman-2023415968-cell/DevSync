"""Working days in Bangladesh: Sunday to Thursday, minus the holidays in settings (D380, D392).

Pure: the caller passes the start and the holidays (`calendar.holidays`). A deadline keeps the
start's time of day. A start on a weekend or holiday counts from 00:00 of the next working day.
"""

from __future__ import annotations

from collections.abc import Set as AbstractSet
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

DHAKA = ZoneInfo("Asia/Dhaka")
WEEKEND = frozenset({4, 5})  # date.weekday(): Friday and Saturday
MAX_WORKING_DAYS = 60


def is_working_day(day: date, holidays: AbstractSet[date] = frozenset()) -> bool:
    return day.weekday() not in WEEKEND and day not in holidays


def _next_working_day(day: date, holidays: AbstractSet[date]) -> date:
    day += timedelta(days=1)
    while not is_working_day(day, holidays):
        day += timedelta(days=1)
    return day


def add_working_days(
    start: datetime, days: int, holidays: AbstractSet[date] = frozenset()
) -> datetime:
    """The UTC instant `days` working days after `start`."""
    if start.tzinfo is None:
        raise ValueError("start must have a time zone")
    if isinstance(days, bool) or not 1 <= days <= MAX_WORKING_DAYS:
        raise ValueError(f"days must be 1 to {MAX_WORKING_DAYS}")
    local = start.astimezone(DHAKA)
    day, clock = local.date(), local.time()
    if not is_working_day(day, holidays):
        day, clock = _next_working_day(day, holidays), time(0)
    for _ in range(days):
        day = _next_working_day(day, holidays)
    return datetime.combine(day, clock, tzinfo=DHAKA).astimezone(UTC)
