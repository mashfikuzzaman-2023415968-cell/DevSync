"""Contribution splits (spec §9.13, §7.6; D187). This part: who is in a milestone's split, the
suggestion, and the shares a release uses. Proposing, agreeing and objecting are below them.

- **Members** of a milestone's split: the ACTIVE members whose slot skill is among the
  milestone's skills (D129), and every team member with a DONE task in the milestone, including
  members who left or were removed (they earned it; FR-INV-5's "payments recalculated" for a
  replacement). If that is nobody, every ACTIVE member.
- **The suggestion:** each member's share of the milestone's DONE task estimate hours, credited
  to whoever finished each task (the `task.done` event's subject, D143/D149), by largest-
  remainder rounding (`algorithms/splits.py`).
- **At a release** (§9.13): an AGREED split → its shares; none, PROPOSED or WITHDRAWN → the
  suggestion, stored as DEFAULT_APPLIED; a one-person split is AGREED at 10000; DISPUTED → no
  release (the escrow is frozen until Phase 12's decision).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.splits import suggest_shares
from app.core.money_types import SplitStatus
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.money import ContributionSplit
from app.models.projects import Milestone, MilestoneSkill, ProjectSlot
from app.models.workspace import ActivityEvent, Task, TaskStatus


async def split_members(db: AsyncSession, team: Team, milestone: Milestone) -> list[TeamMember]:
    """D187's membership, in a stable order (member id)."""
    members = list(await db.scalars(select(TeamMember).where(TeamMember.team_id == team.id)))
    skills = set(
        await db.scalars(
            select(MilestoneSkill.skill_id).where(MilestoneSkill.milestone_id == milestone.id)
        )
    )
    slot_rows = await db.execute(
        select(ProjectSlot.id, ProjectSlot.skill_id).where(
            ProjectSlot.id.in_([m.slot_id for m in members] or [uuid.uuid4()])
        )
    )
    slot_skill = {row[0]: row[1] for row in slot_rows.all()}
    credited = await credited_users(db, milestone)
    chosen = {
        m.id: m
        for m in members
        if (m.status == MemberStatus.ACTIVE and slot_skill.get(m.slot_id) in skills)
        or m.developer_id in credited
    }
    if not chosen:
        chosen = {m.id: m for m in members if m.status == MemberStatus.ACTIVE}
    return sorted(chosen.values(), key=lambda m: str(m.id))


async def credited_users(db: AsyncSession, milestone: Milestone) -> dict[uuid.UUID, Decimal]:
    """DONE task estimate hours per user who finished them: the latest `task.done` event's
    subject for each DONE task, else its assignee (D143)."""
    tasks = list(
        await db.scalars(
            select(Task).where(Task.milestone_id == milestone.id, Task.status == TaskStatus.DONE)
        )
    )
    if not tasks:
        return {}
    events = await db.execute(
        select(
            ActivityEvent.entity_id, ActivityEvent.subject_id, ActivityEvent.at, ActivityEvent.id
        )
        .where(
            ActivityEvent.project_id == milestone.project_id,
            ActivityEvent.type == "task.done",
            ActivityEvent.entity_id.in_([t.id for t in tasks]),
        )
        .order_by(ActivityEvent.at, ActivityEvent.id)
    )
    finisher: dict[uuid.UUID, uuid.UUID | None] = {}
    for task_id, subject, _at, _id in events.all():
        if task_id is not None:
            finisher[task_id] = subject  # the latest wins
    hours: dict[uuid.UUID, Decimal] = {}
    for t in tasks:
        who = finisher.get(t.id, t.assignee_id)
        if who is not None:
            hours[who] = hours.get(who, Decimal(0)) + Decimal(t.estimate_hours)
    return hours


async def suggestion(
    db: AsyncSession, team: Team, milestone: Milestone
) -> tuple[list[TeamMember], dict[str, int]]:
    """The split's members and the §9.13 suggestion for them (basis points by member id)."""
    members = await split_members(db, team, milestone)
    credited = await credited_users(db, milestone)
    hours = {str(m.id): credited.get(m.developer_id, Decimal(0)) for m in members}
    return members, suggest_shares([str(m.id) for m in members], hours)


async def lock_split(db: AsyncSession, milestone_id: uuid.UUID) -> ContributionSplit | None:
    return await db.scalar(
        select(ContributionSplit)
        .where(ContributionSplit.milestone_id == milestone_id)
        .with_for_update()
    )


async def shares_for_release(
    db: AsyncSession, team: Team, milestone: Milestone, *, proposed_by: uuid.UUID | None
) -> tuple[dict[str, int] | None, ContributionSplit]:
    """The shares a release uses (§9.13, D187), the split row marked used. None: the split is
    DISPUTED and nothing may be released (the escrow stays frozen)."""
    row = await lock_split(db, milestone.id)
    if row is not None and row.status is SplitStatus.DISPUTED:
        return None, row
    if row is not None and row.status in (SplitStatus.AGREED, SplitStatus.OVERRIDDEN):
        row.used = True
        await db.flush()
        return dict(row.shares), row
    members, shares = await suggestion(db, team, milestone)
    status = SplitStatus.AGREED if len(members) == 1 else SplitStatus.DEFAULT_APPLIED
    if row is None:
        row = ContributionSplit(
            project_id=milestone.project_id,
            milestone_id=milestone.id,
            proposed_by=proposed_by,
            members=[m.id for m in members],
            shares=shares,
            status=status,
            used=True,
        )
        db.add(row)
    else:  # PROPOSED or WITHDRAWN: the suggestion is applied (§9.13)
        row.members = [m.id for m in members]
        row.shares = shares
        row.status = status
        row.deadline_at = None
        row.used = True
        row.version += 1
    await db.flush()
    return shares, row


def member_ids(members: Sequence[TeamMember]) -> list[str]:
    return [str(m.id) for m in members]


def now_iso(now: datetime) -> str:
    return now.isoformat()
