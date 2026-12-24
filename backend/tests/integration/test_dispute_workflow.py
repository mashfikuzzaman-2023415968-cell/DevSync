"""The dispute workflow's clocks (FR-DIS-2; spec §8, §11 `lifecycle.expire`; D266, D290):

- the evidence window closes at exactly 72 h (± 1 minute, a fixed clock): EVIDENCE → UNDER_REVIEW;
- ON_HOLD pauses every clock: a split isn't agreed by silence on a paused project, and the return
  moves every pending auto-approval and proposed split's window later by the time on hold;
- undoing a hold during a pause moves the submission's clock only by the time before the pause.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from app.core.config import Environment
from app.core.money_types import (
    DISPUTE_EVIDENCE_HOURS,
    DisputeCategory,
    DisputeStatus,
    SplitStatus,
    SubmissionDecision,
)
from app.db.context import DbContext
from app.db.session import open_session
from app.models.money import ContributionSplit, Dispute, MilestoneSubmission
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.services import disputes, splits
from app.services.testing import old_disputes
from tests.helpers import stack_available
from tests.integration.test_rls_workspace import _workspace

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 4, 6, tzinfo=UTC)
CLAIM = "The team stopped answering for a week."


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def system() -> Any:
    return open_session(DbContext.system(), job=True)


STARTED: list[uuid.UUID] = []


@pytest.fixture(autouse=True)
async def _end_started_projects() -> Any:
    """Each project a test starts ends CANCELLED afterwards: its hand-made submissions have no
    escrow, and a later `lifecycle.expire` on the same database must not try to approve them."""
    yield
    if STARTED:
        async with system() as db:
            await db.execute(
                update(Project).where(Project.id.in_(list(STARTED))).values(
                    status=ProjectStatus.CANCELLED, cancelled_at=datetime.now(UTC),
                    cancel_reason="Test clean-up.")
            )  # fmt: skip
            await db.commit()
        STARTED.clear()


async def _in_progress(w: dict[str, Any]) -> None:
    STARTED.append(w["pid"])
    async with system() as db:
        await db.execute(
            update(Project).where(Project.id == w["pid"]).values(status=ProjectStatus.IN_PROGRESS)
        )
        await db.commit()


async def _case(w: dict[str, Any], now: datetime) -> uuid.UUID:
    async with system() as db:
        project = await db.get(Project, w["pid"])
        assert project is not None
        d = await old_disputes.create_case(
            db, project=project, category=DisputeCategory.OTHER, claim=CLAIM,
            requested_outcome="An admin's view", opened_by=w["client"],
            respondent_id=w["dev_a"], actor_role="CLIENT", now=now,
        )  # fmt: skip
        await db.commit()
        return d.id


async def _status(did: uuid.UUID) -> DisputeStatus:
    async with system() as db:
        d = await db.get(Dispute, did)
        assert d is not None
        return d.status


async def test_fr_dis_2_the_evidence_window_closes_at_72_hours() -> None:
    w = await _workspace()
    await _in_progress(w)
    opened = datetime.now(UTC).replace(microsecond=0) - timedelta(days=30)
    did = await _case(w, opened)
    deadline = opened + timedelta(hours=DISPUTE_EVIDENCE_HOURS)
    await disputes.expire_windows(deadline - timedelta(minutes=1))
    assert await _status(did) is DisputeStatus.EVIDENCE
    await disputes.expire_windows(deadline)
    assert await _status(did) is DisputeStatus.UNDER_REVIEW
    await disputes.expire_windows(deadline + timedelta(minutes=1))  # idempotent
    assert await _status(did) is DisputeStatus.UNDER_REVIEW


async def _pending_and_proposed(w: dict[str, Any], at: datetime) -> tuple[uuid.UUID, uuid.UUID]:
    async with system() as db:
        sub = MilestoneSubmission(
            project_id=w["pid"], milestone_id=w["m1"], round=1, submitted_by=w["dev_a"],
            description="Round one.", submitted_at=at, auto_approve_at=at + timedelta(days=7),
        )  # fmt: skip
        db.add(sub)
        await db.execute(update(Milestone).where(Milestone.id == w["m1"]).values(
            status=MilestoneStatus.SUBMITTED, auto_approve_at=at + timedelta(days=7)))  # fmt: skip
        row = ContributionSplit(
            project_id=w["pid"], milestone_id=w["m2"], proposed_by=w["dev_a"],
            members=[w["member_a"]], shares={str(w["member_a"]): 10_000},
            status=SplitStatus.PROPOSED, deadline_at=at + timedelta(hours=1),
        )  # fmt: skip
        db.add(row)
        await db.commit()
        return sub.id, row.id


async def test_fr_dis_2_on_hold_pauses_every_clock_and_the_return_moves_them() -> None:
    w = await _workspace()
    await _in_progress(w)
    t0 = datetime.now(UTC).replace(microsecond=0) - timedelta(days=10)
    sub_id, split_id = await _pending_and_proposed(w, t0)
    did = await _case(w, t0)
    async with system() as db:
        project = await db.get(Project, w["pid"])
        d = await db.get(Dispute, did)
        assert project is not None
        assert d is not None
        await disputes.pause(db, project, d, t0)
        await db.commit()
    # The split's window passed during the pause: silence isn't agreement on a paused project.
    await splits.agree_by_silence(t0 + timedelta(hours=2))
    async with system() as db:
        row = await db.get(ContributionSplit, split_id)
        assert row is not None
        assert row.status is SplitStatus.PROPOSED
    held = timedelta(hours=5)
    async with system() as db:
        project = await db.get(Project, w["pid"])
        await db.execute(update(Dispute).where(Dispute.id == did).values(
            status=DisputeStatus.WITHDRAWN, withdrawn_at=t0 + held))  # fmt: skip
        assert project is not None
        assert await disputes.resume_if_clear(db, project, t0 + held)
        assert project.status is ProjectStatus.IN_PROGRESS
        assert project.on_hold_since is None
        await db.commit()
    async with system() as db:
        sub = await db.get(MilestoneSubmission, sub_id)
        row = await db.get(ContributionSplit, split_id)
        m = await db.get(Milestone, w["m1"])
        assert sub is not None
        assert row is not None
        assert m is not None
        assert sub.auto_approve_at == t0 + timedelta(days=7) + held
        assert m.auto_approve_at == t0 + timedelta(days=7) + held
        assert row.deadline_at == t0 + timedelta(hours=1) + held


async def test_fr_dis_2_a_hold_undone_during_a_pause_counts_only_the_time_before_it() -> None:
    """D266: the withdrawal moves the clock by on_hold_since − decided_at; the return adds the
    whole hold, so no paused time counts twice."""
    w = await _workspace()
    await _in_progress(w)
    t0 = datetime.now(UTC).replace(microsecond=0) - timedelta(days=10)
    sub_id, _split = await _pending_and_proposed(w, t0)
    disputed_at = t0 + timedelta(hours=1)
    paused_at = t0 + timedelta(hours=3)
    async with system() as db:
        await db.execute(update(MilestoneSubmission).where(MilestoneSubmission.id == sub_id)
                         .values(decision=SubmissionDecision.DISPUTED, decided_at=disputed_at,
                                 decided_by=w["client"]))  # fmt: skip
        await db.execute(update(Milestone).where(Milestone.id == w["m1"]).values(
            status=MilestoneStatus.DISPUTED, auto_approve_at=None))  # fmt: skip
        await db.execute(update(Project).where(Project.id == w["pid"]).values(
            status=ProjectStatus.ON_HOLD, on_hold_since=paused_at))  # fmt: skip
        await db.commit()
    async with system() as db:
        project = await db.get(Project, w["pid"])
        m = await db.scalar(select(Milestone).where(Milestone.id == w["m1"]).with_for_update())
        assert project is not None
        assert m is not None
        after = await disputes.restore_milestone(db, project, m, t0 + timedelta(hours=8))
        await db.commit()
    assert after is MilestoneStatus.SUBMITTED
    async with system() as db:
        sub = await db.get(MilestoneSubmission, sub_id)
        assert sub is not None
        assert sub.decision is SubmissionDecision.PENDING
        assert sub.decided_at is None
        assert sub.auto_approve_at == t0 + timedelta(days=7) + (paused_at - disputed_at)
