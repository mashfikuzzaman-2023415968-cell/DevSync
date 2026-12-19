"""Contribution splits (spec §9.13, §7.6; D187). This part: who is in a milestone's split, the
suggestion, and the shares a release uses. Proposing, agreeing and objecting are below them.

- **Members** of a milestone's split: the ACTIVE members whose slot skill is among the
  milestone's skills (D129), and every team member with a DONE task in the milestone, including
  members who left or were removed (they earned it; FR-INV-5's "payments recalculated" for a
  replacement). If that is nobody, every ACTIVE member.
- **The suggestion:** each member's share of the milestone's DONE task estimate hours, credited
  to whoever finished each task (the `task.done` event's subject, D143/D149), and with a synced
  GitHub repository 30 % by the pull requests they merged in the milestone's period (D321), by
  largest-remainder rounding (`algorithms/splits.py`).
- **At a release** (§9.13): an AGREED split → its shares; none, PROPOSED or WITHDRAWN → the
  suggestion, stored as DEFAULT_APPLIED; a one-person split is AGREED at 10000; DISPUTED → no
  release (the escrow is frozen until Phase 12's decision).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.splits import SplitError, suggest_shares, validate_shares
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.money_types import MAX_SPLIT_PROPOSALS, DisputeCategory, SplitStatus
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.identity import User
from app.models.money import ContributionSplit, Dispute
from app.models.projects import (
    Milestone,
    MilestoneSkill,
    MilestoneStatus,
    Project,
    ProjectSlot,
    ProjectStatus,
)
from app.models.workspace import ActivityEvent, Task, TaskStatus
from app.schemas.money import DisputeOut, ObjectIn, SplitIn, SplitOut, SplitShareOut
from app.services import activity, github_evidence, money_notify, monitoring, platform_settings
from app.services import workspace as wsp
from app.services.context import Ctx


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


class Suggestion(NamedTuple):
    members: list[TeamMember]
    shares: dict[str, int]  # basis points by member id
    uses_prs: bool  # 0.7 tasks + 0.3 merged pull requests, not tasks alone


async def suggestion(db: AsyncSession, team: Team, milestone: Milestone) -> Suggestion:
    """The split's members and the §9.13 suggestion for them (D321, D340, D347)."""
    members = await split_members(db, team, milestone)
    credited = await credited_users(db, milestone)
    hours = {str(m.id): credited.get(m.developer_id, Decimal(0)) for m in members}
    by_user: Mapping[uuid.UUID, int] = await github_evidence.merged_prs(db, milestone) or {}
    prs = {str(m.id): by_user.get(m.developer_id, 0) for m in members}
    return Suggestion(members, suggest_shares(list(hours), hours, prs), any(prs.values()))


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
    members, shares, _uses_prs = await suggestion(db, team, milestone)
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


# --------------------------------------------------------------------------- the split's routes


def _system_session() -> Any:
    return open_session(DbContext.system(), job=True)


PROPOSABLE = frozenset(
    {MilestoneStatus.ACTIVE, MilestoneStatus.SUBMITTED, MilestoneStatus.CHANGES_REQUESTED}
)


def _check_version(row: ContributionSplit, if_match: int | None) -> None:
    """D172's rule for splits (D187): the version is required on a change and must be current."""
    if if_match is None:
        raise DomainError(
            "Send the split's version in If-Match.",
            code=ErrorCode.VALIDATION_ERROR,
            fields={"If-Match": "Required"},
        )
    if if_match != row.version:
        raise DomainError(
            "This split changed since you loaded it. Reload and try again.",
            code=ErrorCode.VERSION_CONFLICT,
            extra={"current_version": row.version},
        )


async def _names(db: AsyncSession, members: Sequence[TeamMember]) -> dict[uuid.UUID, str]:
    if not members:
        return {}
    rows = await db.execute(
        select(User.id, User.display_name).where(User.id.in_([m.developer_id for m in members]))
    )
    return {row[0]: row[1] for row in rows.all()}


async def _me(db: AsyncSession, team: Team, uid: uuid.UUID) -> TeamMember | None:
    return await db.scalar(
        select(TeamMember).where(
            TeamMember.team_id == team.id,
            TeamMember.developer_id == uid,
            TeamMember.status == MemberStatus.ACTIVE,
        )
    )


def _all_agreed(row: ContributionSplit) -> bool:
    return all(str(m) in row.agreements for m in row.members)


async def get_split(ctx: Ctx, milestone_id: uuid.UUID) -> SplitOut:
    """The split with the suggestion beside it (participants and admins; 404 otherwise)."""
    async with _system_session() as db:
        milestone = await db.get(Milestone, milestone_id)
        if milestone is None:
            raise NotFoundError
        project_id = milestone.project_id
    ws = await wsp.load(ctx, project_id, admin_read=True)
    async with _system_session() as db:
        milestone = await db.get(Milestone, milestone_id)
        team = await db.get(Team, ws.team.id)
        if milestone is None or team is None:  # pragma: no cover - just read
            raise NotFoundError
        row = await db.scalar(
            select(ContributionSplit).where(ContributionSplit.milestone_id == milestone_id)
        )
        members, suggested, uses_prs = await suggestion(db, team, milestone)
        if row is not None and row.status is not SplitStatus.WITHDRAWN:
            by_id = {
                str(m.id): m
                for m in await db.scalars(select(TeamMember).where(TeamMember.id.in_(row.members)))
            }
            members = [by_id[str(m)] for m in row.members if str(m) in by_id]
        names = await _names(db, members)
        # Shown in a human order (name, then id for a tie), D140/D222. The suggestion's own
        # tie-breaking by id is unaffected: it is keyed by member id.
        members = sorted(
            members, key=lambda m: (names.get(m.developer_id, "").casefold(), str(m.id))
        )
        me = await _me(db, team, ctx.uid)
        live = ws.project.status == ProjectStatus.IN_PROGRESS
        open_ = row is not None and row.status is SplitStatus.PROPOSED
        mine = me is not None and row is not None and me.id in row.members
        out = SplitOut(
            milestone_id=milestone_id,
            split_id=row.id if row else None,
            status=row.status.value if row else None,
            version=row.version if row else None,
            members=[
                SplitShareOut(
                    member_id=m.id,
                    name=names.get(m.developer_id, "Developer"),
                    is_lead=m.is_lead and m.status == MemberStatus.ACTIVE,
                    is_you=m.developer_id == ctx.uid,
                    share_bp=(
                        row.shares.get(str(m.id))
                        if row and row.status is not SplitStatus.WITHDRAWN
                        else None
                    ),
                    suggested_bp=suggested.get(str(m.id), 0),
                    agreed=bool(row and str(m.id) in row.agreements),
                )
                for m in members
            ],
            suggestion_uses_prs=uses_prs,
            deadline_at=row.deadline_at if open_ and row else None,
            proposals=row.proposals if row else 0,
            proposals_left=MAX_SPLIT_PROPOSALS - (row.proposals if row else 0),
            can_propose=(
                live
                and ws.role is wsp.WorkspaceRole.LEAD
                and milestone.status in PROPOSABLE
                and (row is None or row.status in (SplitStatus.PROPOSED, SplitStatus.WITHDRAWN))
                and (row.proposals if row else 0) < MAX_SPLIT_PROPOSALS
            ),
            can_agree=live and open_ and mine and str(me.id) not in row.agreements,  # type: ignore[union-attr]
            can_object=live and open_ and mine and not (me is not None and me.is_lead),
            server_time=ctx.now,
        )
    return out


async def propose(
    ctx: Ctx, milestone_id: uuid.UUID, body: SplitIn, if_match: int | None
) -> SplitOut:
    """The lead proposes a split (D187): shares for exactly the split's members, Σ 10000; while
    the milestone is in progress, in review or sent back; at most 5 proposals; a re-proposal sends
    If-Match and resets the agreements. The lead's proposal counts as their agreement."""
    authorize(ctx.principal, "split.propose")
    from app.services.submissions import lock_project_money  # noqa: PLC0415 - import cycle

    async with _system_session() as db:
        project_id = await db.scalar(
            select(Milestone.project_id).where(Milestone.id == milestone_id)
        )
        if project_id is None:
            raise NotFoundError
        locked = await lock_project_money(db, project_id)
        me = await _me(db, locked.team, ctx.uid)
        if me is None:
            raise NotFoundError
        if not me.is_lead:
            raise ForbiddenError("Only the team lead proposes a split.")
        milestone = locked.milestones[milestone_id]
        if locked.project.status != ProjectStatus.IN_PROGRESS or milestone.status not in PROPOSABLE:
            raise InvalidStateTransition(
                milestone.status.value,
                [],
                "A split is proposed while the milestone is in progress or in review.",
            )
        row = await lock_split(db, milestone_id)
        if row is not None and row.status not in (SplitStatus.PROPOSED, SplitStatus.WITHDRAWN):
            raise InvalidStateTransition(row.status.value, [], "This split is settled.")
        if row is not None and row.status is SplitStatus.PROPOSED:
            _check_version(row, if_match)
        if row is not None and row.proposals >= MAX_SPLIT_PROPOSALS:
            raise DomainError(
                f"A split can be proposed {MAX_SPLIT_PROPOSALS} times per milestone.",
                code=ErrorCode.LIMIT_REACHED,
            )
        members = await split_members(db, locked.team, milestone)
        shares = {str(s.member_id): s.share_bp for s in body.shares}
        try:
            validate_shares(shares, [str(m.id) for m in members])
        except SplitError as exc:
            raise DomainError(str(exc), code=ErrorCode.SPLIT_INVALID) from exc
        _version, values = await platform_settings.get_active(db)
        agreements = {str(me.id): ctx.now.isoformat()} if me.id in {m.id for m in members} else {}
        if row is None:
            row = ContributionSplit(
                project_id=project_id,
                milestone_id=milestone_id,
                proposed_by=ctx.uid,
                members=[m.id for m in members],
                shares=shares,
                agreements=agreements,
                status=SplitStatus.PROPOSED,
                deadline_at=ctx.now + timedelta(hours=values.split.objection_hours),
                proposals=1,
            )
            db.add(row)
        else:
            row.proposed_by = ctx.uid
            row.members = [m.id for m in members]
            row.shares = shares
            row.agreements = agreements
            row.status = SplitStatus.PROPOSED
            row.deadline_at = ctx.now + timedelta(hours=values.split.objection_hours)
            row.proposals += 1
            row.version += 1
        if _all_agreed(row):
            row.status = SplitStatus.AGREED
            row.deadline_at = None
        await db.flush()
        await _proposed(db, ctx, locked.project, milestone, row)
        await db.commit()
    return await get_split(ctx, milestone_id)


async def _proposed(
    db: AsyncSession, ctx: Ctx, project: Project, milestone: Milestone, row: ContributionSplit
) -> None:
    """The evidence event, the audit and — while agreement is still open — the members' notice."""
    activity.record_system(
        db, project_id=project.id, type="split.proposed", entity_type="SPLIT",
        entity_id=row.id, actor_id=ctx.uid, subject_id=None,
        data={"milestone_id": milestone.id, "split_id": row.id}, at=ctx.now,
    )  # fmt: skip
    await write_audit(
        db, action="split.propose", entity_type="split", entity_id=row.id, actor_id=ctx.uid,
        actor_role="DEVELOPER",
        after={"proposal": row.proposals, "members": len(row.members), "status": row.status.value},
    )  # fmt: skip
    if row.status is SplitStatus.PROPOSED:
        await money_notify.split_proposed(
            db, project, milestone, row.members, proposer=ctx.uid, now=ctx.now
        )


async def _load_member_split(
    db: AsyncSession, uid: uuid.UUID, split_id: uuid.UUID
) -> tuple[Any, ContributionSplit, TeamMember]:
    from app.services.submissions import lock_project_money  # noqa: PLC0415 - import cycle

    found = await db.scalar(
        select(ContributionSplit.project_id).where(ContributionSplit.id == split_id)
    )
    if found is None:
        raise NotFoundError
    locked = await lock_project_money(db, found)
    me = await _me(db, locked.team, uid)
    row = await db.scalar(
        select(ContributionSplit).where(ContributionSplit.id == split_id).with_for_update()
    )
    if me is None or row is None:
        raise NotFoundError
    if me.id not in row.members:
        raise ForbiddenError("Only the members of this split agree or object to it.")
    if locked.project.status != ProjectStatus.IN_PROGRESS or row.status is not SplitStatus.PROPOSED:
        raise InvalidStateTransition(row.status.value, [], "This split isn't open any more.")
    return locked, row, me


async def agree(ctx: Ctx, split_id: uuid.UUID, if_match: int | None) -> SplitOut:
    """A member agrees (D187); when everyone has, the split is AGREED."""
    authorize(ctx.principal, "split.respond")
    async with _system_session() as db:
        locked, row, me = await _load_member_split(db, ctx.uid, split_id)
        _check_version(row, if_match)
        if str(me.id) in row.agreements:
            raise InvalidStateTransition("AGREED", [], "You already agreed to this split.")
        row.agreements = {**row.agreements, str(me.id): ctx.now.isoformat()}
        row.version += 1
        if _all_agreed(row):
            row.status = SplitStatus.AGREED
            row.deadline_at = None
        await db.flush()
        activity.record_system(
            db, project_id=row.project_id, type="split.agreed", entity_type="SPLIT",
            entity_id=row.id, actor_id=ctx.uid, subject_id=ctx.uid,
            data={"milestone_id": row.milestone_id, "split_id": row.id}, at=ctx.now,
        )  # fmt: skip
        await write_audit(
            db, action="split.agree", entity_type="split", entity_id=row.id, actor_id=ctx.uid,
            actor_role="DEVELOPER", after={"status": row.status.value},
        )  # fmt: skip
        milestone_id = row.milestone_id
        del locked
        await db.commit()
    return await get_split(ctx, milestone_id)


async def _object(
    db: AsyncSession,
    ctx: Ctx,
    locked: Any,
    row: ContributionSplit,
    *,
    claim: str,
    requested_outcome: str,
) -> Dispute:
    from app.services import disputes  # noqa: PLC0415 - disputes imports this module

    row.status = SplitStatus.DISPUTED
    row.deadline_at = None
    row.version += 1
    await db.flush()
    dispute = await disputes.open_hold(
        db,
        project=locked.project,
        milestone=locked.milestones[row.milestone_id],
        escrow=locked.escrows[row.milestone_id],
        category=DisputeCategory.PAYMENT_SPLIT,
        claim=claim,
        requested_outcome=requested_outcome,
        opened_by=ctx.uid,
        actor_role="DEVELOPER",
        now=ctx.now,
    )
    activity.record_system(
        db, project_id=row.project_id, type="split.objected", entity_type="SPLIT",
        entity_id=row.id, actor_id=ctx.uid, subject_id=ctx.uid,
        data={"milestone_id": row.milestone_id, "split_id": row.id}, at=ctx.now,
    )  # fmt: skip
    await write_audit(
        db, action="split.object", entity_type="split", entity_id=row.id, actor_id=ctx.uid,
        actor_role="DEVELOPER", after={"dispute_id": str(dispute.id)},
    )  # fmt: skip
    milestone = locked.milestones[row.milestone_id]
    told = await money_notify.split_objection(
        db, locked.project, locked.team, milestone, objector=ctx.uid, now=ctx.now
    )
    await disputes.tell_parties_opened(db, locked.project, dispute, now=ctx.now,
                                       already_told=told)  # fmt: skip
    return dispute


async def object_split(
    ctx: Ctx, split_id: uuid.UUID, body: ObjectIn, if_match: int | None
) -> SplitOut:
    """A member objects (D187, D189): the split is DISPUTED and the escrow frozen; the reason is
    the dispute's claim. The work and the review go on; an approval releases nothing."""
    authorize(ctx.principal, "split.respond")
    async with _system_session() as db:
        locked, row, me = await _load_member_split(db, ctx.uid, split_id)
        _check_version(row, if_match)
        if me.is_lead:
            raise ForbiddenError("The lead proposes; propose again instead of objecting.")
        dispute = await _object(db, ctx, locked, row, claim=body.reason,
                                requested_outcome="A different split")  # fmt: skip
        milestone_id, project_id, dispute_id = row.milestone_id, row.project_id, dispute.id
        await db.commit()
    money_notify.queue_admin_notice(dispute_id)
    await monitoring.mark_dirty(project_id, ctx.now)
    return await get_split(ctx, milestone_id)


async def object_by_milestone(
    ctx: Ctx, milestone_id: uuid.UUID, *, claim: str, requested_outcome: str
) -> DisputeOut:
    """`POST /disputes` with PAYMENT_SPLIT (D212): the same objection, found by milestone."""
    from app.services.disputes import _out  # noqa: PLC0415 - import cycle

    async with _system_session() as db:
        split_id = await db.scalar(
            select(ContributionSplit.id).where(ContributionSplit.milestone_id == milestone_id)
        )
        if split_id is None:
            raise InvalidStateTransition("NONE", [], "There is no proposed split to object to.")
        locked, row, me = await _load_member_split(db, ctx.uid, split_id)
        if me.is_lead:
            raise ForbiddenError("The lead proposes; propose again instead of objecting.")
        dispute = await _object(db, ctx, locked, row, claim=claim,
                                requested_outcome=requested_outcome)  # fmt: skip
        out = _out(dispute, ctx.uid)
        project_id = row.project_id
        await db.commit()
    money_notify.queue_admin_notice(out.id)
    await monitoring.mark_dirty(project_id, ctx.now)
    return out


async def withdraw_on_team_change(
    db: AsyncSession, project_id: uuid.UUID, team: Team, now: datetime
) -> int:
    """D187: a PROPOSED split whose members no longer match the milestone's split members (a
    member left, was removed or replaced) is WITHDRAWN; the lead proposes again. AGREED splits
    stay: the work they describe was done."""
    rows = list(
        await db.scalars(
            select(ContributionSplit)
            .where(
                ContributionSplit.project_id == project_id,
                ContributionSplit.status == SplitStatus.PROPOSED,
            )
            .with_for_update()
        )
    )
    withdrawn = 0
    for row in rows:
        milestone = await db.get(Milestone, row.milestone_id)
        if milestone is None:  # pragma: no cover - FK
            continue
        current = {m.id for m in await split_members(db, team, milestone)}
        if current != set(row.members):
            row.status = SplitStatus.WITHDRAWN
            row.deadline_at = None
            row.version += 1
            withdrawn += 1
            await write_audit(
                db, action="split.withdraw", entity_type="split", entity_id=row.id,
                actor_id=None, actor_role="SYSTEM", after={"reason": "team changed"},
            )  # fmt: skip
    await db.flush()
    del now
    return withdrawn


async def agree_by_silence(now: datetime) -> int:
    """`lifecycle.expire` (D187): a PROPOSED split past its deadline with no objection is
    AGREED ("silence is agreement"). SYSTEM, idempotent, re-checked under the lock."""
    count = 0
    async with _system_session() as db:
        due = list(
            await db.scalars(
                select(ContributionSplit.id).where(
                    ContributionSplit.status == SplitStatus.PROPOSED,
                    ContributionSplit.deadline_at <= now,
                )
            )
        )
    for split_id in due:
        async with _system_session() as db:
            row = await db.scalar(
                select(ContributionSplit).where(ContributionSplit.id == split_id).with_for_update()
            )
            if row is None or row.status is not SplitStatus.PROPOSED or row.deadline_at is None:
                continue
            if row.deadline_at > now:
                continue
            # D266: every clock stops while the project is paused; the window moves later when
            # it resumes. Only the work of an IN_PROGRESS project is agreed by silence.
            status = await db.scalar(select(Project.status).where(Project.id == row.project_id))
            if status != ProjectStatus.IN_PROGRESS:
                continue
            row.status = SplitStatus.AGREED
            row.deadline_at = None
            row.version += 1
            activity.record_system(
                db, project_id=row.project_id, type="split.agreed", entity_type="SPLIT",
                entity_id=row.id, actor_id=None, subject_id=None,
                data={"milestone_id": row.milestone_id, "split_id": row.id}, at=now,
            )  # fmt: skip
            await write_audit(
                db, action="split.agree", entity_type="split", entity_id=row.id, actor_id=None,
                actor_role="SYSTEM", after={"status": "AGREED", "by": "deadline"},
            )  # fmt: skip
            await db.commit()
            count += 1
    return count
