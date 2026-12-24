"""Injectable clock so time-dependent rules can be tested with frozen time (spec §16.2).

All times are UTC (`timestamptz`); conversion to Asia/Dhaka happens only for display.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

DISPLAY_TZ = ZoneInfo("Asia/Dhaka")


class Clock:
    """Real wall clock. Services receive a Clock instead of calling `datetime.now()`."""

    def now(self) -> datetime:
        """Current time, timezone-aware UTC."""
        return datetime.now(UTC)


class FrozenClock(Clock):
    """Clock that returns a fixed time until moved; used by tests and simulations."""

    def __init__(self, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("FrozenClock needs a timezone-aware datetime")
        self._at = at.astimezone(UTC)

    def now(self) -> datetime:
        """The frozen instant."""
        return self._at

    def set(self, at: datetime) -> None:
        """Move the frozen instant to `at` (must be timezone-aware)."""
        if at.tzinfo is None:
            raise ValueError("FrozenClock needs a timezone-aware datetime")
        self._at = at.astimezone(UTC)


# The earliest and latest instants a query bound can hold. PostgreSQL stores a wider range, but
# no time DevSync stores lies outside these, so a bound clamped to them filters exactly the same.
EARLIEST = datetime.min.replace(tzinfo=UTC)
LATEST = datetime.max.replace(tzinfo=UTC)


def utc_bound(at: datetime) -> datetime:
    """`at` as a UTC instant for a query bound (`>=` / `<`). A requested time whose UTC instant
    lies before year 1 or after year 9999, such as `0001-01-01T00:00+06:00`, becomes EARLIEST or
    LATEST instead of failing in the database driver with a 500 (Phase 10 gate, D222). A naive
    time is taken as UTC, as the driver takes it."""
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    try:
        return at.astimezone(UTC)
    except OverflowError:
        return EARLIEST if at.year == 1 else LATEST


_clock: Clock = Clock()


def get_clock() -> Clock:
    """Process-wide clock (FastAPI dependency and service default)."""
    return _clock


def to_display(at: datetime) -> datetime:
    """Convert a UTC instant to Asia/Dhaka for display."""
    if at.tzinfo is None:
        raise ValueError("Naive datetimes are not allowed")
    return at.astimezone(DISPLAY_TZ)


def display_time(at: datetime) -> str:
    """'12 Oct 2026, 3:00 PM' in Asia/Dhaka, for emails and notices (§0.2)."""
    local = to_display(at)
    hour = local.strftime("%I").lstrip("0") or "12"
    return f"{local.day} {local.strftime('%b %Y')}, {hour}:{local.strftime('%M %p')}"


def dhaka_day_start(day: date) -> datetime:
    """The UTC instant at which `day` starts in Asia/Dhaka: admin date filters are whole days
    as people there read them (D278). `from=day` is `>= dhaka_day_start(day)`; `to=day`
    includes that day, so it is `< dhaka_day_after(day)`. Day 0001-01-01 starts before year 1
    in UTC, so it becomes EARLIEST (through `utc_bound`) instead of a 500."""
    return utc_bound(datetime.combine(day, time.min, tzinfo=DISPLAY_TZ))


def dhaka_day_after(day: date) -> datetime:
    """The UTC instant at which the day after `day` starts in Asia/Dhaka: the exclusive end of a
    `to=day` filter. There is no day after 9999-12-31, so that one ends at LATEST."""
    if day == date.max:
        return LATEST
    return dhaka_day_start(day + timedelta(days=1))
