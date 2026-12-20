"""The project after a dispute decision (D268, D276; §8): `payouts.finish_if_all_paid`.

PAID + REFUNDED → REVIEW_WINDOW (the window opens); every milestone REFUNDED → CANCELLED with
the team released (members COMPLETED, reservations RELEASED) and the bonus pool returned; a
milestone still open → the project stays IN_PROGRESS."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select, update

from app.core.config import Environment
from app.models.bidding import AvailabilityReservation, ReservationStatus
from app.models.formation import MemberStatus, Team, TeamMember, TeamStatus
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.services import payouts
from tests.helpers import stack_available
from tests.integration.test_ledger_db import (
    assert_ledger_invariants,
    balance_of,
    bonus,
    funded_world,
    system,
    user,
)

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 4, 6, tzinfo=UTC)
POOL = 1_200_000


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


async def _world(m2: MilestoneStatus, m3: MilestoneStatus) -> dict[str, Any]:
    """§9.12.1's world with the pool funded, both members ACTIVE with a reservation, the team
    ACTIVE, and the two milestones in the given states."""
    w = await funded_world(with_bonus=True)
    async with system() as db:
        await db.execute(update(Milestone).where(Milestone.id == w["m2"]).values(status=m2))
        await db.execute(update(Milestone).where(Milestone.id == w["m3"]).values(status=m3))
        await db.execute(update(Team).where(Team.id == w["team"]).values(status=TeamStatus.ACTIVE))
        for dev in (w["dev_a"], w["dev_b"]):
            db.add(
                AvailabilityReservation(
                    developer_id=dev, project_id=w["pid"], hours_per_week=10,
                    from_date=date(2026, 12, 1), to_date=date(2026, 12, 31),
                    status=ReservationStatus.CONFIRMED,
                )
            )  # fmt: skip
        await db.commit()
    return w


async def _finish(w: dict[str, Any]) -> ProjectStatus | None:
    async with system() as db:
        project = await db.scalar(select(Project).where(Project.id == w["pid"]).with_for_update())
        moved = await payouts.finish_if_all_paid(db, project, now=NOW, actor=w["admin"])
        await db.commit()
    return moved


async def _state(
    w: dict[str, Any],
) -> tuple[SimpleNamespace, list[MemberStatus], list[ReservationStatus]]:
    """Read inside the session (D264 item 1: no ORM attribute after the session closes)."""
    async with system() as db:
        row = await db.get(Project, w["pid"])
        assert row is not None
        project = SimpleNamespace(
            status=row.status, cancelled_at=row.cancelled_at, cancel_reason=row.cancel_reason,
            review_window_opens_at=row.review_window_opens_at,
        )  # fmt: skip
        members = list(
            await db.scalars(select(TeamMember.status).where(TeamMember.team_id == w["team"]))
        )
        reservations = list(
            await db.scalars(
                select(AvailabilityReservation.status).where(
                    AvailabilityReservation.project_id == w["pid"]
                )
            )
        )
    return project, members, reservations


async def test_fr_dis_3_paid_and_refunded_opens_the_review_window() -> None:
    w = await _world(MilestoneStatus.PAID, MilestoneStatus.REFUNDED)
    assert await _finish(w) is ProjectStatus.REVIEW_WINDOW
    project, members, reservations = await _state(w)
    assert project.status is ProjectStatus.REVIEW_WINDOW
    assert project.review_window_opens_at == NOW
    assert set(members) == {MemberStatus.ACTIVE}  # completion releases them later (Phase 11)
    assert set(reservations) == {ReservationStatus.CONFIRMED}
    assert await balance_of(user(w["client"])) == POOL  # the pool went back
    assert await balance_of(bonus(w["pid"])) == 0
    await assert_ledger_invariants()


async def test_fr_dis_3_all_refunded_cancels_and_releases_the_team() -> None:
    w = await _world(MilestoneStatus.REFUNDED, MilestoneStatus.REFUNDED)
    assert await _finish(w) is ProjectStatus.CANCELLED
    project, members, reservations = await _state(w)
    assert project.status is ProjectStatus.CANCELLED
    assert project.cancelled_at == NOW
    assert project.cancel_reason == payouts.ALL_REFUNDED_REASON
    assert project.review_window_opens_at is None  # no review window, no reputation record
    assert set(members) == {MemberStatus.COMPLETED}
    assert set(reservations) == {ReservationStatus.RELEASED}
    async with system() as db:
        team = await db.get(Team, w["team"])
        assert team is not None
        assert team.status is TeamStatus.CANCELLED
    assert await balance_of(bonus(w["pid"])) == 0
    await assert_ledger_invariants()
    assert await _finish(w) is None  # idempotent: a cancelled project doesn't move again


@pytest.mark.parametrize(
    "open_status",
    [MilestoneStatus.ACTIVE, MilestoneStatus.DISPUTED, MilestoneStatus.APPROVED],
)
async def test_fr_dis_3_an_open_milestone_keeps_the_project_in_progress(
    open_status: MilestoneStatus,
) -> None:
    w = await _world(MilestoneStatus.PAID, open_status)
    assert await _finish(w) is None
    project, members, _reservations = await _state(w)
    assert project.status is ProjectStatus.IN_PROGRESS
    assert set(members) == {MemberStatus.ACTIVE}
    assert await balance_of(bonus(w["pid"])) == POOL
