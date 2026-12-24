"""`core/dispute_cases.py` (§25.2, §25.6.1, §25.6.3; D379, D380, D384, D411): who opens what, the
stages, the outcomes of each category and state, and what waits for the appeal."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import product

import pytest

from app.core import dispute_cases as dc
from app.core.money_types import OPEN_DISPUTES
from app.core.money_types import DisputeCategory as C
from app.core.money_types import DisputeOutcome as O
from app.core.money_types import DisputeStatus as S

pytestmark = pytest.mark.unit
R = dc.Role
NOW = datetime(2026, 12, 21, 4, tzinfo=UTC)  # Monday 10:00 in Dhaka


def test_every_category_and_state_has_a_rule() -> None:
    assert set(dc.RULES) == set(C)
    assert set(dc.MOVES) == set(dc.ACTIONS) == set(S)


@pytest.mark.parametrize(
    ("category", "opener", "respondents"),
    [
        (C.MILESTONE_QUALITY, R.CLIENT, {R.LEAD}),
        (C.PAYMENT, R.LEAD, {R.CLIENT}),
        (C.PAYMENT, R.MEMBER, set()),
        (C.PAYMENT, R.CLIENT, set()),
        (C.SCOPE, R.LEAD, {R.CLIENT}),
        (C.SCOPE, R.CLIENT, {R.LEAD}),
        (C.SCOPE, R.MEMBER, set()),
        (C.DEADLINE, R.CLIENT, {R.LEAD}),
        (C.DEADLINE, R.LEAD, set()),
        (C.ABANDONMENT, R.CLIENT, {R.LEAD, R.MEMBER}),
        (C.ABANDONMENT, R.LEAD, {R.CLIENT, R.MEMBER}),
        (C.ABANDONMENT, R.MEMBER, set()),
        (C.COMMUNICATION, R.MEMBER, {R.CLIENT, R.LEAD, R.MEMBER}),
        (C.MISCONDUCT, R.MEMBER, {R.CLIENT, R.LEAD, R.MEMBER}),
        (C.MEMBER_LEFT, R.CLIENT, {R.PAST_MEMBER}),
        (C.MEMBER_LEFT, R.MEMBER, set()),
        (C.OTHER, R.CLIENT, {R.LEAD}),
        (C.OTHER, R.MEMBER, {R.CLIENT}),
    ],
)
def test_who_opens_a_category_against_whom(
    category: C, opener: dc.Role, respondents: set[dc.Role]
) -> None:
    assert {r for r in R if dc.may_open(category, opener, r)} == respondents


def test_someone_who_left_opens_nothing() -> None:
    assert not any(dc.may_open(c, R.PAST_MEMBER, r) for c, r in product(C, R))


@pytest.mark.parametrize("category", [C.INTELLECTUAL_PROPERTY, C.CONFIDENTIALITY, C.MISCONDUCT])
def test_three_categories_stay_open_for_180_days_after_the_end(category: C) -> None:
    ended = NOW - timedelta(days=180)
    assert dc.project_allows(category, "IN_PROGRESS", None, NOW, 180)
    assert dc.project_allows(category, "COMPLETED", ended, NOW, 180)
    assert dc.project_allows(category, "CANCELLED", ended, NOW, 180)
    late = NOW + timedelta(seconds=1)
    assert not dc.project_allows(category, "COMPLETED", ended, late, 180)
    assert not dc.project_allows(category, "BIDDING", None, NOW, 180)


@pytest.mark.parametrize(
    ("category", "on_hold"),
    [(C.SCOPE, True), (C.COMMUNICATION, True), (C.ABANDONMENT, True), (C.DEADLINE, False),
     (C.MILESTONE_QUALITY, False), (C.OTHER, False)],
)  # fmt: skip
def test_the_other_categories_need_a_running_project(category: C, on_hold: bool) -> None:
    assert dc.project_allows(category, "IN_PROGRESS", None, NOW, 180)
    assert dc.project_allows(category, "ON_HOLD", None, NOW, 180) is on_hold
    assert not dc.project_allows(category, "COMPLETED", NOW, NOW, 180)


def test_the_first_stage() -> None:
    direct = {C.MILESTONE_QUALITY, C.PAYMENT, C.PAYMENT_SPLIT, C.SCOPE, C.DEADLINE,
              C.COMMUNICATION, C.OTHER}  # fmt: skip
    for category in C:
        expected = S.NEGOTIATION if category in direct else S.EVIDENCE
        assert dc.first_stage(category, serious=False) is expected
        assert dc.first_stage(category, serious=True) is S.EVIDENCE


def test_moves_follow_the_state_machine() -> None:
    assert dc.MOVES[S.UNDER_REVIEW] == {S.APPEAL_WINDOW, S.RESOLVED}
    assert dc.MOVES[S.CLOSED] == frozenset()
    assert {s for s in S if S.CLOSED in dc.MOVES[s]} == {S.SETTLED, S.RESOLVED, S.WITHDRAWN}
    assert {s for s in S if S.WITHDRAWN in dc.MOVES[s]} == {S.NEGOTIATION, S.EVIDENCE}
    assert {s for s in S if dc.MOVES[s] - {S.CLOSED}} == OPEN_DISPUTES


def test_deadlines() -> None:
    def at(stage: S) -> datetime | None:
        return dc.stage_deadline(stage, NOW, negotiation_days=3, evidence_days=3, appeal_days=7)

    thursday = datetime(2026, 12, 24, 4, tzinfo=UTC)
    assert at(S.NEGOTIATION) == at(S.EVIDENCE) == thursday
    assert at(S.APPEAL_WINDOW) == NOW + timedelta(days=7)  # calendar days, not working days
    assert at(S.UNDER_REVIEW) is None
    assert at(S.APPEALED) is None


def test_the_decision_after_a_return_is_final() -> None:
    assert dc.after_decision(returned=False) is S.APPEAL_WINDOW
    assert dc.after_decision(returned=True) is S.RESOLVED


def test_overdue() -> None:
    second = timedelta(seconds=1)
    for stage in (S.NEGOTIATION, S.EVIDENCE, S.APPEAL_WINDOW):
        assert not dc.overdue(stage, NOW, None, NOW, 7)
        assert dc.overdue(stage, NOW, None, NOW + second, 7)
    week = NOW - timedelta(days=7)
    assert not dc.overdue(S.UNDER_REVIEW, None, week, NOW, 7)
    assert dc.overdue(S.UNDER_REVIEW, None, week - second, NOW, 7)
    assert not dc.overdue(S.RESOLVED, NOW, NOW, NOW + timedelta(days=99), 7)


HOLDS = {"frozen": True, "milestone_disputed": True, "project_running": True}
SUBMITTED = {**HOLDS, "submission_disputed": True}
RUNS = {"project_running": True, "milestone_open": True}


@pytest.mark.parametrize(
    ("category", "state", "expected"),
    [
        (C.MILESTONE_QUALITY, SUBMITTED, [O.RELEASE_FULL, O.PARTIAL, O.REFUND, O.REQUEST_REVISION,
                                          O.TERMINATION, O.CLAIM_REJECTED]),
        (C.PAYMENT, SUBMITTED,
         [O.RELEASE_FULL, O.PARTIAL, O.REQUEST_REVISION, O.CLAIM_REJECTED]),
        (C.PAYMENT, {**HOLDS, "changes_requested": True},
         [O.RELEASE_FULL, O.PARTIAL, O.UPHOLD_CHANGES]),
        (C.PAYMENT, {**RUNS, "awaiting_funding": True},
         [O.FUND_BY, O.TERMINATION, O.NO_ACTION]),
        (C.PAYMENT_SPLIT, {"frozen": True}, [O.NEW_SPLIT]),
        (C.UNFAIR_REVIEW, {}, [O.REMOVE_REVIEW, O.KEEP_REVIEW]),
        (C.SCOPE, RUNS, [O.REVISED_SCOPE, O.EXTENSION, O.NO_ACTION]),
        (C.DEADLINE, {**RUNS, "against_member": True},
         [O.EXTENSION, O.TERMINATION, O.HANDOVER, O.NO_ACTION]),
        (C.DEADLINE, {"project_running": True}, [O.TERMINATION, O.NO_ACTION]),
        (C.ABANDONMENT, {**RUNS, "against_member": True},
         [O.TERMINATION, O.HANDOVER, O.NO_ACTION]),
        (C.ABANDONMENT, RUNS, [O.TERMINATION, O.NO_ACTION]),
        (C.COMMUNICATION, RUNS, [O.NO_ACTION]),
        (C.INTELLECTUAL_PROPERTY, {}, [O.NO_ACTION]),
        (C.CONFIDENTIALITY, RUNS, [O.NO_ACTION]),
        (C.MISCONDUCT, RUNS, [O.NO_ACTION]),
        (C.MEMBER_LEFT, HOLDS, [O.RELEASE_FULL, O.PARTIAL, O.REFUND, O.CLAIM_REJECTED]),
        (C.MEMBER_LEFT, {**RUNS, "split_open": True}, [O.NEW_SPLIT, O.NO_ACTION]),
        (C.OTHER, SUBMITTED,
         [O.RELEASE_FULL, O.PARTIAL, O.REFUND, O.REQUEST_REVISION, O.CLAIM_REJECTED]),
        (C.OTHER, {}, [O.NO_ACTION]),
        (C.MILESTONE_QUALITY, {**SUBMITTED, "cancellation": True, "project_running": False},
         [O.RELEASE_FULL, O.PARTIAL, O.REFUND]),
    ],
)  # fmt: skip
def test_outcomes(category: C, state: dict[str, bool], expected: list[O]) -> None:
    assert dc.outcomes(dc.CaseState(category, **state)) == expected


def test_every_state_of_every_category_can_be_decided() -> None:
    flags = [f for f in dc.CaseState.__dataclass_fields__ if f != "category"]
    for category in C:
        for values in product((False, True), repeat=len(flags)):
            found = dc.outcomes(dc.CaseState(category, **dict(zip(flags, values, strict=True))))
            assert found
            assert len(found) == len(set(found))
            if not values[flags.index("frozen")]:  # no money is held: nothing to release
                money = {O.RELEASE_FULL, O.PARTIAL, O.REFUND}
                assert values[flags.index("cancellation")] or not money & set(found)


def test_what_waits_for_the_appeal() -> None:
    at_once = {O.REQUEST_REVISION, O.UPHOLD_CHANGES, O.EXTENSION, O.REVISED_SCOPE, O.FUND_BY,
               O.HANDOVER, O.NO_ACTION}  # fmt: skip
    assert {o for o in O if not dc.is_held(o)} == at_once


@pytest.mark.parametrize("category", list(C))
def test_an_opener_asks_only_for_what_the_category_can_give(category: C) -> None:
    asked = set(dc.wishes(category)) - {w.value for w in dc.Wish}
    possible: set[str] = set()
    flags = ("frozen", "submission_disputed", "changes_requested", "milestone_open",
             "awaiting_funding", "split_open", "project_running", "against_member")  # fmt: skip
    for values in product((False, True), repeat=len(flags)):
        state = dc.CaseState(category, **dict(zip(flags, values, strict=True)))
        both = dc.CaseState(
            category, milestone_disputed=state.frozen, **dict(zip(flags, values, strict=True))
        )
        possible |= {o.value for o in (*dc.outcomes(state), *dc.outcomes(both))}
    assert asked <= possible
    assert dc.wishes(category)[-1] == "OTHER"
    assert len(set(dc.wishes(category))) == len(dc.wishes(category))


def test_only_categories_that_can_hold_money_count_as_the_milestones_case() -> None:
    assert {C.MILESTONE_QUALITY, C.PAYMENT, C.PAYMENT_SPLIT, C.MEMBER_LEFT, C.OTHER} == dc.CAN_HOLD
