"""Verified payment records of a client (§25.3.2, D375). Pure: plain facts in, records and
counts out; `now` is an argument. An allegation is never a finding: while a dispute is open the
release record is DISPUTED and counts neither way."""

from __future__ import annotations

import enum
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from fractions import Fraction


class RecordKind(enum.StrEnum):
    FUNDING = "FUNDING"
    RELEASE = "RELEASE"


class RecordStatus(enum.StrEnum):
    ON_TIME = "ON_TIME"
    LATE = "LATE"
    PENDING = "PENDING"
    DISPUTED = "DISPUTED"
    RESOLVED_DISPUTE = "RESOLVED_DISPUTE"


class RecordNote(enum.StrEnum):
    """Why a LATE record is late, where the dates alone don't say it."""

    OVERDUE = "OVERDUE"
    AUTO_RELEASED = "AUTO_RELEASED"
    CHANGES_ASKED_LATE = "CHANGES_ASKED_LATE"
    PAID_AFTER_DECISION = "PAID_AFTER_DECISION"


class Decision(enum.StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    CHANGES = "CHANGES"


@dataclass(frozen=True)
class SubmissionFacts:
    submitted_at: datetime
    decision: Decision
    decided_at: datetime | None = None
    auto: bool = False


@dataclass(frozen=True)
class DisputeOutcome:
    """The last ended dispute about the milestone. `client_at_fault` only when a decision (not a
    settlement) found against the client or both sides and released money to the developers."""

    ended_at: datetime
    client_at_fault: bool


@dataclass(frozen=True)
class MilestoneFacts:
    milestone_id: str
    funding_days: int
    review_days: int
    ready_at: datetime | None = None  # None: funded by "Start project", or not ready yet
    funded_at: datetime | None = None
    cancelled_at: datetime | None = None
    submissions: tuple[SubmissionFacts, ...] = field(default=())  # oldest first
    disputed: bool = False  # an open dispute about it, or its escrow is frozen
    outcome: DisputeOutcome | None = None


@dataclass(frozen=True)
class Record:
    milestone_id: str
    kind: RecordKind
    status: RecordStatus
    due_at: datetime
    done_at: datetime | None = None
    note: RecordNote | None = None


@dataclass(frozen=True)
class Counts:
    on_time: int = 0
    late: int = 0
    pending: int = 0
    disputed: int = 0
    resolved: int = 0


def _funding(m: MilestoneFacts, now: datetime) -> Record | None:
    if m.ready_at is None:
        return None
    due = m.ready_at + timedelta(days=m.funding_days)

    def record(status: RecordStatus, note: RecordNote | None = None) -> Record:
        return Record(m.milestone_id, RecordKind.FUNDING, status, due, m.funded_at, note)

    if m.funded_at is not None:
        return record(RecordStatus.ON_TIME if m.funded_at <= due else RecordStatus.LATE)
    if m.cancelled_at is not None and m.cancelled_at <= due:
        return None
    if (m.cancelled_at or now) <= due:
        return record(RecordStatus.PENDING)
    return record(RecordStatus.LATE, RecordNote.OVERDUE)


def _changes_late(m: MilestoneFacts) -> list[Record]:
    """A change request inside the review period leaves no record; a later one is LATE."""
    out = []
    for s in m.submissions:
        due = s.submitted_at + timedelta(days=m.review_days)
        if s.decision is Decision.CHANGES and s.decided_at is not None and s.decided_at > due:
            out.append(
                Record(
                    m.milestone_id, RecordKind.RELEASE, RecordStatus.LATE, due, s.decided_at,
                    RecordNote.CHANGES_ASKED_LATE,
                )
            )  # fmt: skip
    return out


type _Judged = tuple[RecordStatus, datetime | None, RecordNote | None]


def _judge_dispute(m: MilestoneFacts, last: SubmissionFacts) -> _Judged | None:
    """What a dispute says about the last round, if one does."""
    if m.disputed:
        return RecordStatus.DISPUTED, None, None
    if m.outcome is None or m.outcome.ended_at < last.submitted_at:
        return None
    if m.outcome.client_at_fault:
        return RecordStatus.LATE, m.outcome.ended_at, RecordNote.PAID_AFTER_DECISION
    return RecordStatus.RESOLVED_DISPUTE, m.outcome.ended_at, None


def _judge_approval(last: SubmissionFacts, due: datetime) -> _Judged:
    if last.auto:
        return RecordStatus.LATE, last.decided_at, RecordNote.AUTO_RELEASED
    if last.decided_at is None:
        raise ValueError("an approved submission without its time")
    late = last.decided_at > due
    return RecordStatus.LATE if late else RecordStatus.ON_TIME, last.decided_at, None


def _judge_waiting(m: MilestoneFacts, due: datetime, now: datetime) -> _Judged | None:
    """A round nobody has decided; after a cancellation nobody can, so its clock stops there."""
    if (m.cancelled_at or now) > due:
        return RecordStatus.LATE, None, RecordNote.OVERDUE
    return None if m.cancelled_at is not None else (RecordStatus.PENDING, None, None)


def _release(m: MilestoneFacts, now: datetime) -> Record | None:
    if not m.submissions:
        return None
    last = m.submissions[-1]
    due = last.submitted_at + timedelta(days=m.review_days)
    judged = _judge_dispute(m, last)
    if judged is None and last.decision is Decision.APPROVED:
        judged = _judge_approval(last, due)
    elif judged is None and last.decision is Decision.PENDING:
        judged = _judge_waiting(m, due, now)
    if judged is None:  # changes asked for (see `_changes_late`), or cancelled in time
        return None
    status, done, note = judged
    return Record(m.milestone_id, RecordKind.RELEASE, status, due, done, note)


def payment_records(milestones: Iterable[MilestoneFacts], now: datetime) -> list[Record]:
    """Every record, in the milestones' order: funding, late change requests, release."""
    out: list[Record] = []
    for m in milestones:
        funding, release = _funding(m, now), _release(m, now)
        out += [r for r in (funding, *_changes_late(m), release) if r is not None]
    return out


def counts(records: Iterable[Record]) -> Counts:
    statuses = [r.status for r in records]
    return Counts(
        on_time=statuses.count(RecordStatus.ON_TIME),
        late=statuses.count(RecordStatus.LATE),
        pending=statuses.count(RecordStatus.PENDING),
        disputed=statuses.count(RecordStatus.DISPUTED),
        resolved=statuses.count(RecordStatus.RESOLVED_DISPUTE),
    )


def reliability(c: Counts, minimum: int) -> Fraction | None:
    """ON_TIME ÷ (ON_TIME + LATE), or None below `minimum` counted records."""
    counted = c.on_time + c.late
    return Fraction(c.on_time, counted) if counted >= max(1, minimum) else None
