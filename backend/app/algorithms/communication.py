"""Communication rating for one project, Γⁿ (spec §9.1.4; D228, D244). PURE.

    E_comm = 0.5 · checkin_on_time_ratio + 0.3 · reply_score + 0.2 · claims_match
    Γⁿ     = 0.6 · E_comm + 0.4 · R_comm        (no usable client review: Γⁿ = E_comm)

- `checkin_on_time_ratio` = on-time weekly check-ins / expected weeks (D145); with no expected
  week (a member who joined late) the term is 1 (D228).
- `reply_score` from the median time to reply to comments that mentioned the developer: ≤ 24 h
  → 1, falling linearly to 0 at 72 h; no such comments → 0.5.
- `claims_match` = the mean of `done_kept` (tasks they moved to DONE that were never reopened /
  tasks they moved to DONE; none → 0.5) and `started_on_time` (1 on or before the promised date,
  0 later or never, 0.5 with no assigned tasks) (D244).
- `R_comm` = the trust-weighted, integrity-filtered client "communication" category, normalised.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal(0)
ONE = Decimal(1)
HALF = Decimal("0.5")
REPLY_FULL_HOURS = Decimal(24)
REPLY_ZERO_HOURS = Decimal(72)
W_CHECKIN, W_REPLY, W_CLAIMS = Decimal("0.5"), Decimal("0.3"), Decimal("0.2")
W_EVIDENCE, W_REVIEW = Decimal("0.6"), Decimal("0.4")


@dataclass(frozen=True)
class CommunicationEvidence:
    """What the workspace recorded for one developer in one project (§9.1.6 events)."""

    expected_weeks: int
    on_time_checkins: int
    reply_seconds: tuple[int, ...]
    done_tasks: int
    done_kept: int  # of `done_tasks`, never reopened
    started_on_time: bool | None  # None: no tasks were assigned to them


def checkin_ratio(expected_weeks: int, on_time: int) -> Decimal:
    """On-time check-ins over expected weeks, capped at 1; 1 when no week was expected."""
    if expected_weeks < 0 or on_time < 0:
        raise ValueError("weeks and check-ins must not be negative")
    if expected_weeks == 0:
        return ONE
    return min(ONE, Decimal(on_time) / Decimal(expected_weeks))


def reply_score(reply_seconds: Sequence[int]) -> Decimal:
    """≤ 24 h → 1, linear to 0 at 72 h, from the median reply time; none → 0.5."""
    if any(s < 0 for s in reply_seconds):
        raise ValueError("reply times must not be negative")
    if not reply_seconds:
        return HALF
    ordered = sorted(reply_seconds)
    mid = len(ordered) // 2
    middle = (
        Decimal(ordered[mid])
        if len(ordered) % 2
        else (Decimal(ordered[mid - 1]) + Decimal(ordered[mid])) / 2
    )
    hours = middle / Decimal(3600)
    if hours <= REPLY_FULL_HOURS:
        return ONE
    if hours >= REPLY_ZERO_HOURS:
        return ZERO
    return (REPLY_ZERO_HOURS - hours) / (REPLY_ZERO_HOURS - REPLY_FULL_HOURS)


def claims_match(done_tasks: int, done_kept: int, started_on_time: bool | None) -> Decimal:
    """The mean of the kept-DONE share and the on-time start (D244)."""
    if done_tasks < 0 or not 0 <= done_kept <= done_tasks:
        raise ValueError("kept tasks must be between 0 and the tasks done")
    kept = HALF if done_tasks == 0 else Decimal(done_kept) / Decimal(done_tasks)
    start = HALF if started_on_time is None else (ONE if started_on_time else ZERO)
    return (kept + start) / 2


def evidence_score(ev: CommunicationEvidence) -> Decimal:
    """E_comm (§9.1.4)."""
    return (
        W_CHECKIN * checkin_ratio(ev.expected_weeks, ev.on_time_checkins)
        + W_REPLY * reply_score(ev.reply_seconds)
        + W_CLAIMS * claims_match(ev.done_tasks, ev.done_kept, ev.started_on_time)
    )


def gamma_comm(e_comm: Decimal, r_comm: Decimal | None) -> Decimal:
    """Γⁿ = 0.6·E_comm + 0.4·R_comm, or E_comm without a usable client review."""
    for name, value in (("E_comm", e_comm), ("R_comm", r_comm)):
        if value is not None and not ZERO <= value <= ONE:
            raise ValueError(f"{name} must be between 0 and 1")
    if r_comm is None:
        return e_comm
    return W_EVIDENCE * e_comm + W_REVIEW * r_comm
