"""What a project's synced GitHub activity says about one milestone (spec §9.13; D321, D322, D340,
D341): the split suggestion and a dispute's evidence look at the same period, so they always name
the same pull requests. Reads only what `github_sync` stored; nothing here talks to GitHub.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import dhaka_day_start
from app.core.coding_types import GithubEventKind
from app.models.github import GithubEvent, GithubSync
from app.models.money import MilestoneSubmission
from app.models.projects import Milestone, MilestoneDependency, Project

NO_MILESTONE = timedelta(days=30)  # the period of a dispute that names no milestone (D267)
NO_REPOSITORY = "No GitHub repository was linked."
NEVER_SYNCED = "The GitHub repository was linked but hadn't been synced."

Period = tuple[datetime | None, datetime | None]


async def milestone_period(db: AsyncSession, milestone: Milestone) -> Period:
    """From the latest approval among the milestones this one depends on, else the project's first
    day (00:00 Asia/Dhaka), to its latest submission; open-ended before there is one. Both ends are
    included."""
    start = await db.scalar(
        select(func.max(Milestone.approved_at))
        .join(MilestoneDependency, MilestoneDependency.predecessor_id == Milestone.id)
        .where(MilestoneDependency.successor_id == milestone.id)
    )
    if start is None:
        day = await db.scalar(select(Project.start_date).where(Project.id == milestone.project_id))
        start = dhaka_day_start(day) if day is not None else None
    end = await db.scalar(
        select(func.max(MilestoneSubmission.submitted_at)).where(
            MilestoneSubmission.milestone_id == milestone.id
        )
    )
    return start, end


def _within(column: Any, period: Period) -> Any:
    start, end = period
    parts = [column.is_not(None)]
    if start is not None:
        parts.append(column >= start)
    if end is not None:
        parts.append(column <= end)
    return and_(*parts)


async def last_synced(db: AsyncSession, project_id: uuid.UUID) -> datetime | None:
    """None: no sync ever succeeded for the repository linked now."""
    return await db.scalar(
        select(GithubSync.last_synced_at).where(GithubSync.project_id == project_id)
    )


async def merged_prs(db: AsyncSession, milestone: Milestone) -> Counter[uuid.UUID] | None:
    """Pull requests merged in the milestone's period, by the member who wrote them; None without
    a successful sync (§9.13's "if GitHub is connected")."""
    if await last_synced(db, milestone.project_id) is None:
        return None
    rows = await db.execute(
        select(GithubEvent.developer_id, func.count())
        .where(
            GithubEvent.project_id == milestone.project_id,
            GithubEvent.kind == GithubEventKind.PULL_REQUEST,
            GithubEvent.developer_id.is_not(None),
            _within(GithubEvent.merged_at, await milestone_period(db, milestone)),
        )
        .group_by(GithubEvent.developer_id)
    )
    return Counter({uid: n for uid, n in rows if uid is not None})


async def activity(
    db: AsyncSession, project_id: uuid.UUID, milestone: Milestone | None, now: datetime
) -> tuple[list[GithubEvent], dict[str, Any]]:
    """A dispute's commits and pull requests (opened or merged in the period), newest first, and
    what the snapshot says about them."""
    repo_url = await db.scalar(select(Project.repo_url).where(Project.id == project_id))
    if repo_url is None:
        return [], {"note": NO_REPOSITORY}
    synced = await last_synced(db, project_id)
    if synced is None:
        return [], {"note": NEVER_SYNCED, "repo_url": repo_url}
    start, end = (
        (now - NO_MILESTONE, now) if milestone is None else await milestone_period(db, milestone)
    )
    period = (start, end or now)
    rows = await db.scalars(
        select(GithubEvent)
        .where(
            GithubEvent.project_id == project_id,
            GithubEvent.kind != GithubEventKind.REVIEW,
            or_(_within(GithubEvent.occurred_at, period), _within(GithubEvent.merged_at, period)),
        )
        .order_by(
            func.coalesce(GithubEvent.merged_at, GithubEvent.occurred_at).desc(), GithubEvent.id
        )
    )
    return list(rows), {
        "repo_url": repo_url,
        "synced_at": synced.isoformat(),
        "from": start.isoformat() if start else None,
        "to": (end or now).isoformat(),
    }
