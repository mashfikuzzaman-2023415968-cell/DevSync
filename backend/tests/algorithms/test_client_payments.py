"""Payment records of a client (§25.3.2, D375): each rule at its boundary second, disputes that
count neither way until decided, and counts that always add up."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from fractions import Fraction
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.algorithms.client_payments import (
    Counts,
    Decision,
    DisputeOutcome,
    MilestoneFacts,
    RecordKind,
    RecordNote,
    RecordStatus,
    SubmissionFacts,
    counts,
    payment_records,
    reliability,
)

pytestmark = pytest.mark.unit
S = timedelta(seconds=1)
END = datetime(2026, 12, 28, 10, tzinfo=UTC)


def at(day: int, hour: int = 10) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=UTC)


def m(**kw: Any) -> MilestoneFacts:
    return MilestoneFacts("m1", funding_days=3, review_days=5, **kw)


def sub(day: int, decision: Decision = Decision.PENDING, **kw: Any) -> SubmissionFacts:
    return SubmissionFacts(at(day, 9), decision, **kw)


def seen(facts: MilestoneFacts, now: datetime = END) -> list[tuple[Any, ...]]:
    return [(r.kind.value, r.status.value, r.note) for r in payment_records([facts], now)]


@pytest.mark.parametrize(
    ("facts", "now", "expected"),
    [
        (m(ready_at=at(1), funded_at=at(4)), at(28), ("ON_TIME", None)),
        (m(ready_at=at(1), funded_at=at(4) + S), at(28), ("LATE", None)),
        (m(ready_at=at(1)), at(3), ("PENDING", None)),
        (m(ready_at=at(1)), at(4), ("PENDING", None)),
        (m(ready_at=at(1)), at(4) + S, ("LATE", RecordNote.OVERDUE)),
        (m(funded_at=at(1)), at(28), None),  # by "Start project"
        (m(ready_at=at(1), cancelled_at=at(2)), at(28), None),
        (m(ready_at=at(1), cancelled_at=at(4) + S), at(28), ("LATE", RecordNote.OVERDUE)),
        # A dispute doesn't change the plain fact of when it was funded.
        (m(ready_at=at(1), funded_at=at(4), disputed=True), at(28), ("ON_TIME", None)),
    ],
)
def test_funding(facts: MilestoneFacts, now: datetime, expected: Any) -> None:
    assert seen(facts, now) == ([("FUNDING", *expected)] if expected else [])


APPROVED, CHANGES = Decision.APPROVED, Decision.CHANGES


@pytest.mark.parametrize(
    ("facts", "now", "expected"),
    [
        (m(submissions=(sub(6, APPROVED, decided_at=at(11, 9)),)), at(28), ("ON_TIME", None)),
        (m(submissions=(sub(6, APPROVED, decided_at=at(11, 9) + S),)), at(28), ("LATE", None)),
        (m(submissions=(sub(6, APPROVED, decided_at=at(10), auto=True),)), at(28),
         ("LATE", RecordNote.AUTO_RELEASED)),
        (m(submissions=(sub(6),)), at(11, 9), ("PENDING", None)),
        (m(submissions=(sub(6),)), at(11, 9) + S, ("LATE", RecordNote.OVERDUE)),
        # Asked in time: the first round leaves no record and the second starts a new period.
        (m(submissions=(sub(6, CHANGES, decided_at=at(9)), sub(12))), at(17, 9),
         ("PENDING", None)),
        (m(submissions=(sub(6, CHANGES, decided_at=at(11, 9)),)), at(28), None),
        (m(submissions=(sub(6, CHANGES, decided_at=at(12)),)), at(28),
         ("LATE", RecordNote.CHANGES_ASKED_LATE)),
        (m(submissions=(sub(6),), cancelled_at=at(7)), at(28), None),
        (m(submissions=(sub(6),), cancelled_at=at(20)), at(28), ("LATE", RecordNote.OVERDUE)),
        (m(submissions=(sub(6),), disputed=True), at(28), ("DISPUTED", None)),
        (m(submissions=(sub(6),), outcome=DisputeOutcome(at(20), True)), at(28),
         ("LATE", RecordNote.PAID_AFTER_DECISION)),
        (m(submissions=(sub(6),), outcome=DisputeOutcome(at(20), False)), at(28),
         ("RESOLVED_DISPUTE", None)),
        # A dispute that ended before the last round says nothing about that round.
        (m(submissions=(sub(6, CHANGES, decided_at=at(7)),
                        sub(12, APPROVED, decided_at=at(13))),
           outcome=DisputeOutcome(at(10), True)), at(28), ("ON_TIME", None)),
        (m(), at(28), None),
    ],
)  # fmt: skip
def test_release(facts: MilestoneFacts, now: datetime, expected: Any) -> None:
    assert seen(facts, now) == ([("RELEASE", *expected)] if expected else [])


def test_the_new_due_date_follows_the_last_round() -> None:
    facts = m(submissions=(sub(6, CHANGES, decided_at=at(9)), sub(12)))
    assert payment_records([facts], at(13))[0].due_at == at(17, 9)


def test_reliability_needs_enough_counted_records() -> None:
    assert reliability(Counts(on_time=2, late=1), 3) == Fraction(2, 3)
    assert reliability(Counts(on_time=2, pending=5, disputed=4, resolved=3), 3) is None
    assert reliability(Counts(), 0) is None
    assert reliability(Counts(late=3), 3) == 0


def test_an_approval_without_a_time_is_refused() -> None:
    with pytest.raises(ValueError, match="without its time"):
        payment_records([m(submissions=(sub(6, APPROVED),))], at(28))


_time = st.integers(0, 60 * 24 * 40).map(lambda n: at(1) + timedelta(minutes=n))


@given(
    facts=st.lists(
        st.builds(
            MilestoneFacts,
            milestone_id=st.just("m"),
            funding_days=st.integers(1, 7),
            review_days=st.integers(2, 7),
            ready_at=st.none() | _time,
            funded_at=st.none() | _time,
            cancelled_at=st.none() | _time,
            submissions=st.lists(
                st.builds(SubmissionFacts, _time, st.sampled_from(Decision), _time, st.booleans()),
                max_size=3,
            ).map(tuple),
            disputed=st.booleans(),
            outcome=st.none() | st.builds(DisputeOutcome, _time, st.booleans()),
        ),
        max_size=5,
    ),
    now=_time,
)
def test_counts_add_up_and_a_dispute_never_counts(
    facts: list[MilestoneFacts], now: datetime
) -> None:
    records = payment_records(facts, now)
    c = counts(records)
    assert c.on_time + c.late + c.pending + c.disputed + c.resolved == len(records)
    for f in facts:
        final = [
            r for r in payment_records([f], now)
            if r.kind is RecordKind.RELEASE and r.note is not RecordNote.CHANGES_ASKED_LATE
        ]  # fmt: skip
        assert len(final) <= 1
        if f.disputed and f.submissions:
            assert final[0].status is RecordStatus.DISPUTED
