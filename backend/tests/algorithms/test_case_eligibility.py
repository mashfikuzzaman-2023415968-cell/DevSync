"""`algorithms/case_eligibility.py` (§25.6.3 item 3, §25.7.3, D414): every refusal, by role."""

from __future__ import annotations

import uuid
from dataclasses import replace

import pytest

from app.algorithms.case_eligibility import AdminFacts, CaseFacts, CaseRole, Conflict, refusal

pytestmark = pytest.mark.unit
ADMIN, SENIOR = AdminFacts(uuid.uuid4(), senior=False), AdminFacts(uuid.uuid4(), senior=True)
CLIENT, LEAD, PAST = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
CASE = CaseFacts(parties=frozenset({CLIENT, LEAD}), participants=frozenset({CLIENT, LEAD, PAST}))


@pytest.mark.parametrize("role", list(CaseRole))
@pytest.mark.parametrize(
    ("field", "conflict"),
    [
        ("parties", Conflict.PARTY),
        ("participants", Conflict.PARTICIPANT),
        ("openers", Conflict.OPENED_IT),
        ("reporters", Conflict.REPORTED_IT),
        ("deciders", Conflict.DECIDED_IT),
        ("investigators", Conflict.INVESTIGATED_IT),
    ],
)
def test_a_stake_in_the_case_refuses_every_role_even_a_senior(
    role: CaseRole, field: str, conflict: Conflict
) -> None:
    case = replace(CASE, **{field: getattr(CASE, field) | {SENIOR.user_id}})
    assert refusal(SENIOR, case, role) is conflict


def test_an_uninvolved_admin_investigates_and_decides_a_first_case() -> None:
    assert refusal(ADMIN, CASE, CaseRole.INVESTIGATE) is None
    assert refusal(ADMIN, CASE, CaseRole.DECIDE) is None


def test_a_referred_case_is_decided_by_a_senior_but_still_investigated_by_anyone() -> None:
    case = replace(CASE, senior_only=True)
    assert refusal(ADMIN, case, CaseRole.INVESTIGATE) is None
    assert refusal(ADMIN, case, CaseRole.DECIDE) is Conflict.NOT_SENIOR
    assert refusal(SENIOR, case, CaseRole.DECIDE) is None


def test_an_appeal_needs_a_senior_who_did_not_handle_the_case() -> None:
    assert refusal(ADMIN, CASE, CaseRole.APPEAL) is Conflict.NOT_SENIOR
    assert refusal(SENIOR, CASE, CaseRole.APPEAL) is None


def test_a_conflict_is_named_before_missing_seniority() -> None:
    case = replace(CASE, deciders=frozenset({ADMIN.user_id}))
    assert refusal(ADMIN, case, CaseRole.APPEAL) is Conflict.DECIDED_IT
