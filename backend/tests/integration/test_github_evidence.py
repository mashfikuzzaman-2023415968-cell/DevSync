"""What synced GitHub activity says about a milestone (spec §9.13, §8; D321, D322, D340, D341):

- the period runs from the latest approval among the milestones it depends on (else the project's
  first day in Dhaka) to its latest submission, both ends included;
- the split suggestion counts 30 % by merged pull requests once a sync succeeded, else tasks only;
- a dispute's GitHub evidence lists the same period's commits and pull requests and is a copy: a
  later sync, or another repository, doesn't change it.

Modules driven: `app/services/github_evidence.py`, `app/services/splits.py`,
`app/services/dispute_evidence.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, select, update

from app.core.coding_types import GithubEventKind, GithubSyncStatus
from app.core.config import Environment
from app.core.money_types import DisputeCategory
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.github import GithubEvent, GithubSync
from app.models.money import DisputeEvidence, MilestoneSubmission
from app.models.projects import Milestone, MilestoneDependency, Project
from app.services import github_evidence, splits
from app.services.testing import old_disputes
from tests.helpers import stack_available
from tests.integration.test_rls_workspace import _workspace

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 20, 6, tzinfo=UTC)
APPROVED = NOW - timedelta(days=10)
SUBMITTED = NOW - timedelta(days=1)
TICK = timedelta(microseconds=1)
REPO = "https://github.com/devsync-fixtures/inventory-board"


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def system() -> Any:
    return open_session(DbContext.system(), job=True)


async def _world() -> dict[str, Any]:
    """Milestone 2 depends on 1, which was approved; dev_a and dev_b are ACTIVE members."""
    w = await _workspace()
    async with system() as db:
        await db.execute(
            update(TeamMember)
            .where(TeamMember.team_id == w["team"], TeamMember.developer_id == w["dev_b"])
            .values(status=MemberStatus.ACTIVE)
        )
        await db.execute(update(Milestone).where(Milestone.id == w["m1"]).values(
            approved_at=APPROVED))  # fmt: skip
        await db.commit()
    async with open_session(DbContext(user_id=w["client"], role="CLIENT")) as db:
        db.add(MilestoneDependency(project_id=w["pid"], predecessor_id=w["m1"],
                                   successor_id=w["m2"]))  # fmt: skip
        await db.commit()
    return w


async def _submit(w: dict[str, Any], at: datetime) -> None:
    async with system() as db:
        db.add(MilestoneSubmission(
            project_id=w["pid"], milestone_id=w["m2"], round=1, submitted_by=w["dev_a"],
            description="Round one.", submitted_at=at, auto_approve_at=at + timedelta(days=7),
        ))  # fmt: skip
        await db.commit()


async def _link(w: dict[str, Any], *, synced: bool = True) -> None:
    async with system() as db:
        await db.execute(update(Project).where(Project.id == w["pid"]).values(repo_url=REPO))
        await db.execute(delete(GithubSync).where(GithubSync.project_id == w["pid"]))
        db.add(GithubSync(project_id=w["pid"],
                          status=GithubSyncStatus.OK if synced else GithubSyncStatus.NEVER,
                          last_synced_at=NOW if synced else None))  # fmt: skip
        await db.commit()


async def _event(
    w: dict[str, Any], external_id: str, at: datetime, *, by: str | None = "dev_a",
    merged: datetime | None = None, kind: GithubEventKind = GithubEventKind.PULL_REQUEST,
) -> None:  # fmt: skip
    pull = kind == GithubEventKind.PULL_REQUEST
    async with system() as db:
        db.add(GithubEvent(
            project_id=w["pid"], kind=kind, external_id=external_id, author_login=by or "stranger",
            developer_id=w[by] if by else None, occurred_at=at, merged_at=merged,
            state=("MERGED" if merged else "OPEN") if pull else None,
        ))  # fmt: skip
        await db.commit()


async def _merged(w: dict[str, Any], milestone: str = "m2") -> dict[uuid.UUID, int] | None:
    async with system() as db:
        m = await db.get(Milestone, w[milestone])
        assert m is not None
        found = await github_evidence.merged_prs(db, m)
        return None if found is None else dict(found)


async def _suggestion(w: dict[str, Any]) -> splits.Suggestion:
    async with system() as db:
        team = await db.get(Team, w["team"])
        m = await db.get(Milestone, w["m2"])
        assert team is not None
        assert m is not None
        found = await splits.suggestion(db, team, m)
        db.expunge_all()
        return found


async def _github_items(w: dict[str, Any], milestone: str | None) -> dict[str, Any]:
    async with system() as db:
        project = await db.get(Project, w["pid"])
        assert project is not None
        d = await old_disputes.create_case(
            db, project=project, category=DisputeCategory.OTHER, opened_by=w["client"],
            claim="The team stopped answering for a week.", requested_outcome="An admin's view",
            respondent_id=w["dev_a"], actor_role="CLIENT", now=NOW,
            milestone_id=w[milestone] if milestone else None,
        )  # fmt: skip
        await db.commit()
        return await _snapshot(d.id)


async def _snapshot(dispute_id: uuid.UUID) -> dict[str, Any]:
    async with system() as db:
        found = await db.scalar(
            select(DisputeEvidence.snapshot).where(
                DisputeEvidence.dispute_id == dispute_id, DisputeEvidence.kind == "GITHUB"
            )
        )
        assert found is not None
        return {**found, "dispute_id": dispute_id}


async def test_the_period_includes_both_ends_and_nothing_outside() -> None:
    w = await _world()
    await _link(w)
    old = APPROVED - timedelta(days=3)
    for n, merged in enumerate((APPROVED - TICK, APPROVED, SUBMITTED, SUBMITTED + TICK)):
        await _event(w, str(n), old, merged=merged)
    assert await _merged(w) == {w["dev_a"]: 3}  # not submitted yet: open-ended
    await _submit(w, SUBMITTED)
    assert await _merged(w) == {w["dev_a"]: 2}


async def test_without_a_predecessor_the_period_starts_with_the_project_in_dhaka() -> None:
    w = await _world()
    await _link(w)
    async with system() as db:
        await db.execute(update(Project).where(Project.id == w["pid"]).values(
            start_date=date(2026, 12, 5)))  # fmt: skip
        await db.commit()
    midnight = datetime(2026, 12, 4, 18, tzinfo=UTC)  # 00:00 on 5 December in Dhaka
    await _event(w, "1", midnight, merged=midnight - TICK)
    await _event(w, "2", midnight, merged=midnight)
    assert await _merged(w, "m1") == {w["dev_a"]: 1}


async def test_fr_pay_5_merged_pull_requests_count_only_after_a_successful_sync() -> None:
    w = await _world()
    alone = await _suggestion(w)
    assert not alone.uses_prs
    assert sorted(alone.shares.values()) == [5000, 5000]
    await _link(w, synced=False)
    during = SUBMITTED - timedelta(days=2)
    await _event(w, "1", during, merged=during)
    await _event(w, "2", during, by=None, merged=during)  # nobody's in the team
    await _event(w, "3", during, by="dev_b")  # open
    assert await _merged(w) is None
    unsynced = await _suggestion(w)
    assert (unsynced.shares, unsynced.uses_prs) == (alone.shares, False)
    await _link(w)
    both = await _suggestion(w)
    assert both.uses_prs
    by_user = {m.developer_id: both.shares[str(m.id)] for m in both.members}
    assert by_user == {w["dev_a"]: 6500, w["dev_b"]: 3500}  # 0.7 · ½ + 0.3 · 1 and 0.7 · ½


async def test_fr_dis_3_the_evidence_is_the_periods_activity_and_a_copy() -> None:
    w = await _world()
    await _link(w)
    await _submit(w, SUBMITTED)
    during, before = SUBMITTED - timedelta(days=2), APPROVED - timedelta(days=2)
    commit = GithubEventKind.COMMIT
    await _event(w, "a" * 40, during, kind=commit)
    await _event(w, "b" * 40, before, kind=commit)
    await _event(w, "1", before, merged=SUBMITTED)  # opened earlier, merged in the period
    await _event(w, "2", during + timedelta(hours=1), by=None)
    await _event(w, "2#9", during, by="dev_b", kind=GithubEventKind.REVIEW)
    doc = await _github_items(w, "m2")
    assert [(i["kind"], i["id"]) for i in doc["items"]] == [
        ("PULL_REQUEST", "1"), ("PULL_REQUEST", "2"), ("COMMIT", "a" * 40),
    ]  # fmt: skip
    first, stranger, _commit = doc["items"]
    assert first["member"]
    assert (first["state"], first["merged_at"]) == ("MERGED", SUBMITTED.isoformat())
    assert (stranger["author"], stranger["member"]) == ("stranger", None)
    assert (doc["repo_url"], doc["total"]) == (REPO, 3)
    assert "note" not in doc
    async with system() as db:  # another repository: everything synced before is gone
        await db.execute(delete(GithubEvent).where(GithubEvent.project_id == w["pid"]))
        await db.execute(update(Project).where(Project.id == w["pid"]).values(repo_url=None))
        await db.commit()
    assert await _snapshot(doc["dispute_id"]) == doc


async def test_without_a_milestone_the_last_30_days_count() -> None:
    w = await _world()
    await _link(w)
    edge = NOW - timedelta(days=30)
    for n, at in enumerate((edge - TICK, edge, NOW, NOW + TICK)):
        await _event(w, str(n), at)
    doc = await _github_items(w, None)
    assert [i["id"] for i in doc["items"]] == ["2", "1"]


@pytest.mark.parametrize(
    ("linked", "note"),
    [(False, github_evidence.NO_REPOSITORY), (True, github_evidence.NEVER_SYNCED)],
)
async def test_the_snapshot_says_why_there_is_nothing(linked: bool, note: str) -> None:
    w = await _world()
    if linked:
        await _link(w, synced=False)
    doc = await _github_items(w, "m2")
    assert (doc["items"], doc["note"]) == ([], note)
