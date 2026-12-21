"""Which admin may handle a case (§25.6.3 item 3, §25.7.3, D382, D385, D414). Pure: facts in, the
reason for refusing out. Being refused says nothing about the admin; it keeps every person who has
a stake in a case away from judging it."""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass


class CaseRole(enum.StrEnum):
    INVESTIGATE = "INVESTIGATE"
    DECIDE = "DECIDE"
    APPEAL = "APPEAL"


class Conflict(enum.StrEnum):
    PARTY = "PARTY"
    PARTICIPANT = "PARTICIPANT"
    OPENED_IT = "OPENED_IT"
    REPORTED_IT = "REPORTED_IT"
    DECIDED_IT = "DECIDED_IT"
    INVESTIGATED_IT = "INVESTIGATED_IT"
    NOT_SENIOR = "NOT_SENIOR"


@dataclass(frozen=True)
class AdminFacts:
    user_id: uuid.UUID
    senior: bool


@dataclass(frozen=True)
class CaseFacts:
    """`participants`: the client and everyone who was ever a member of the project's team.
    `deciders` and `investigators`: the people of the decision under appeal, or of the round an
    appeal sent back; empty for a first investigation, so its investigator can also decide it."""

    parties: frozenset[uuid.UUID]
    participants: frozenset[uuid.UUID]
    openers: frozenset[uuid.UUID] = frozenset()
    reporters: frozenset[uuid.UUID] = frozenset()
    deciders: frozenset[uuid.UUID] = frozenset()
    investigators: frozenset[uuid.UUID] = frozenset()
    senior_only: bool = False


def refusal(admin: AdminFacts, case: CaseFacts, role: CaseRole) -> Conflict | None:
    """Why this admin may not take this role, or None. A conflict is named before a missing
    seniority: becoming senior would not remove it."""
    for people, conflict in (
        (case.parties, Conflict.PARTY),
        (case.participants, Conflict.PARTICIPANT),
        (case.openers, Conflict.OPENED_IT),
        (case.reporters, Conflict.REPORTED_IT),
        (case.deciders, Conflict.DECIDED_IT),
        (case.investigators, Conflict.INVESTIGATED_IT),
    ):
        if admin.user_id in people:
            return conflict
    needs_senior = role is CaseRole.APPEAL or (role is CaseRole.DECIDE and case.senior_only)
    if needs_senior and not admin.senior:
        return Conflict.NOT_SENIOR
    return None
