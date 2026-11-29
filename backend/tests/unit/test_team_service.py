"""The parts of the team service that need no database (D118, D121, D123): invitation states,
which places still need an accepted member, the milestone start guard and the inactivity signal."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from app.models.formation import InvitationResponse, MemberStatus
from app.models.projects import MilestoneStatus
from app.services.team import (
    MAX_LEAD_CHANGE_REQUESTS_PER_WEEK,
    MAX_PENDING_INVITATIONS,
    invitation_state,
    member_inactive_days,
    milestone_may_activate,
    slots_filled,
)

pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 24, 6, tzinfo=UTC)


def inv(**kw: Any) -> Any:
    base = {
        "sent_at": NOW - timedelta(hours=1),
        "expires_at": NOW + timedelta(hours=47),
        "response": None,
        "responded_at": None,
    }
    return SimpleNamespace(**{**base, **kw})


def test_invitation_states() -> None:
    assert invitation_state(None, NOW) == "CLOSED"
    assert invitation_state(inv(sent_at=None, expires_at=None), NOW) == "UNSENT"
    assert invitation_state(inv(), NOW) == "PENDING"
    assert invitation_state(inv(expires_at=NOW), NOW) == "EXPIRED"  # at the instant: expired
    assert invitation_state(inv(expires_at=NOW + timedelta(seconds=1)), NOW) == "PENDING"
    assert invitation_state(inv(response=InvitationResponse.ACCEPTED), NOW) == "ACCEPTED"
    assert invitation_state(inv(response=InvitationResponse.DECLINED), NOW) == "DECLINED"


def test_places_still_waiting_for_an_accepted_member() -> None:
    s1, s2 = SimpleNamespace(id=uuid.uuid4(), count=2), SimpleNamespace(id=uuid.uuid4(), count=1)
    m = lambda slot, status: SimpleNamespace(slot_id=slot.id, status=status)  # noqa: E731
    members = [m(s1, MemberStatus.ACTIVE), m(s1, MemberStatus.INVITED), m(s2, MemberStatus.ACTIVE)]
    assert slots_filled([s1, s2], members) == [s1]  # type: ignore[arg-type]
    members[1] = m(s1, MemberStatus.ACTIVE)
    assert slots_filled([s1, s2], members) == []  # type: ignore[arg-type]
    members.append(m(s2, MemberStatus.DECLINED))
    assert slots_filled([s1, s2], members) == []  # type: ignore[arg-type]


def test_only_funded_milestones_with_finished_predecessors_activate() -> None:
    """§8 and D184 (the tightening D118 promised): FUNDED, and every predecessor PAID or
    APPROVED. At the start the first milestones are funded first, so they still activate."""
    funded = SimpleNamespace(status=MilestoneStatus.FUNDED)
    assert milestone_may_activate(funded, []) is True  # type: ignore[arg-type]
    for done in (MilestoneStatus.PAID, MilestoneStatus.APPROVED, MilestoneStatus.AUTO_APPROVED):
        assert milestone_may_activate(funded, [done]) is True  # type: ignore[arg-type]
    for not_done in (MilestoneStatus.ACTIVE, MilestoneStatus.SUBMITTED, MilestoneStatus.PLANNED):
        assert milestone_may_activate(funded, [MilestoneStatus.PAID, not_done]) is False  # type: ignore[arg-type]
    planned = SimpleNamespace(status=MilestoneStatus.PLANNED)  # ready but not funded: it waits
    assert milestone_may_activate(planned, []) is False  # type: ignore[arg-type]
    active = SimpleNamespace(status=MilestoneStatus.ACTIVE)
    assert milestone_may_activate(active, []) is False  # type: ignore[arg-type]


class _NoEvents:
    """A session stand-in: the project lookup and the last-event lookup both find nothing."""

    async def scalar(self, _query: object) -> None:
        return None


def test_inactivity_counts_from_joining_when_there_is_no_activity() -> None:
    """D150: no evidence events yet → days since the member became ACTIVE; a member who never
    did → None. (The event-based case runs against the database in the API tests.)"""
    now = datetime(2026, 11, 27, 6, tzinfo=UTC)
    joined = SimpleNamespace(
        team_id=uuid.uuid4(), developer_id=uuid.uuid4(), joined_at=now - timedelta(days=9, hours=23)
    )
    days = asyncio.run(member_inactive_days(_NoEvents(), joined, now))  # type: ignore[arg-type]
    assert days == 9  # whole days: 9 days 23 hours is 9
    never = SimpleNamespace(team_id=uuid.uuid4(), developer_id=uuid.uuid4(), joined_at=None)
    assert asyncio.run(member_inactive_days(_NoEvents(), never, now)) is None  # type: ignore[arg-type]


def test_abuse_caps() -> None:
    assert (MAX_PENDING_INVITATIONS, MAX_LEAD_CHANGE_REQUESTS_PER_WEEK) == (10, 3)
