"""Projects for admins (spec §13.5 screen 45; D276, D303): the table (search by title, filter by
status, newest first, 25 a page) and a read-only project: client, team, milestones with their
escrow, disputes, the money totals, and whether it can be cancelled now (and if not, what to
finish first). Cancelling itself is `project_cancel` (before the work starts, `projects.cancel`).
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from app.core.authz import authorize
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.money_types import OPEN_DISPUTES
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.identity import User
from app.models.money import Dispute
from app.models.profiles import Skill
from app.models.projects import Project, ProjectSlot, ProjectStatus
from app.schemas.admin_projects import (
    AdminProjectDetail,
    AdminProjectDispute,
    AdminProjectItem,
    AdminProjectList,
    AdminProjectMember,
    AdminProjectMilestone,
)
from app.services import escrow
from app.services.context import Ctx
from app.services.project_cancel import WAITING

PAGE = 25
BEFORE_WORK = {ProjectStatus.DRAFT, ProjectStatus.BIDDING, ProjectStatus.FORMING,
               ProjectStatus.TEAM_PENDING}  # fmt: skip


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _cursor(at: datetime, pid: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(json.dumps([at.isoformat(), str(pid)]).encode()).decode()


def _decode(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        at, pid = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(at), uuid.UUID(str(pid))
    except (ValueError, TypeError, binascii.Error) as exc:
        raise DomainError("That page link is invalid.", code=ErrorCode.BAD_REQUEST,
                          fields={"cursor": "Invalid"}) from exc  # fmt: skip


async def _open_counts(db: Any, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    rows = await db.execute(
        select(Dispute.project_id, func.count())
        .where(Dispute.project_id.in_(ids), Dispute.status.in_(list(OPEN_DISPUTES)))
        .group_by(Dispute.project_id)
    )
    return {pid: int(n) for pid, n in rows.all()}


def _item(p: Project, client: str, open_disputes: int) -> AdminProjectItem:
    return AdminProjectItem(
        id=p.id, title=p.title, client=client, status=p.status.value,
        budget_paisa=p.budget_paisa, team_size=p.team_size, open_disputes=open_disputes,
        created_at=p.created_at,
    )  # fmt: skip


async def list_projects(
    ctx: Ctx, *, q: str | None = None, status: str | None = None, cursor: str | None = None
) -> AdminProjectList:
    """`GET /admin/projects`: newest first."""
    authorize(ctx.principal, "admin.project.read")
    async with _system() as db:
        cond: list[Any] = []
        if q:
            cond.append(Project.title.ilike(f"%{_like(q.strip())}%", escape="\\"))
        if status:
            cond.append(Project.status == ProjectStatus(status))
        total = await db.scalar(select(func.count()).select_from(Project).where(*cond))
        page = select(Project, User.display_name).join(User, User.id == Project.client_id)
        page = page.where(*cond)
        if cursor:
            at, pid = _decode(cursor)
            page = page.where(
                (Project.created_at < at) | ((Project.created_at == at) & (Project.id < pid))
            )
        page = page.order_by(Project.created_at.desc(), Project.id.desc()).limit(PAGE + 1)
        rows = list((await db.execute(page)).all())
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        counts = await _open_counts(db, [r[0].id for r in rows])
        return AdminProjectList(
            items=[_item(p, name, counts.get(p.id, 0)) for p, name in rows],
            total=int(total or 0),
            next_cursor=_cursor(rows[-1][0].created_at, rows[-1][0].id) if more and rows else None,
        )


def cannot_cancel(project: Project, milestones: list[Any], open_disputes: int) -> str | None:
    """Why the project can't be cancelled from the admin screen now (None: it can)."""
    if project.status in BEFORE_WORK:
        return None
    if project.status == ProjectStatus.ON_HOLD:
        return "It is paused for a dispute; decide it first."
    if project.status != ProjectStatus.IN_PROGRESS:
        return "Only a project that has not finished can be cancelled."
    waiting = [f"“{m.name}” is {WAITING[m.status]}" for m in milestones if m.status in WAITING]
    if open_disputes:
        waiting.append(f"{open_disputes} dispute{'s are' if open_disputes > 1 else ' is'} open")
    return ("Finish these first: " + "; ".join(waiting) + ".") if waiting else None


async def project_detail(ctx: Ctx, project_id: uuid.UUID) -> AdminProjectDetail:
    """`GET /admin/projects/{id}`: read-only."""
    authorize(ctx.principal, "admin.project.read")
    async with _system() as db:
        project = await db.get(Project, project_id)
        if project is None:
            raise NotFoundError
        client = await db.scalar(select(User.display_name).where(User.id == project.client_id))
        money = await escrow.project_money(db, project)
        team = await db.scalar(select(Team).where(Team.project_id == project.id))
        members: list[AdminProjectMember] = []
        if team is not None:
            rows = (await db.execute(
                select(TeamMember, User.display_name, Skill.name)
                .join(User, User.id == TeamMember.developer_id)
                .outerjoin(ProjectSlot, ProjectSlot.id == TeamMember.slot_id)
                .outerjoin(Skill, Skill.id == ProjectSlot.skill_id)
                .where(TeamMember.team_id == team.id,
                       TeamMember.status.in_([MemberStatus.ACTIVE, MemberStatus.COMPLETED,
                                              MemberStatus.LEFT, MemberStatus.REMOVED]))
                .order_by(TeamMember.is_lead.desc(), User.display_name)
            )).all()  # fmt: skip
            members = [AdminProjectMember(user_id=m.developer_id, name=name, skill=skill,
                                          status=m.status.value,
                                          is_lead=m.is_lead)
                       for m, name, skill in rows]  # fmt: skip
        cases = list(await db.scalars(select(Dispute).where(Dispute.project_id == project.id)
                                      .order_by(Dispute.created_at.desc()).limit(50)))  # fmt: skip
        open_n = sum(1 for d in cases if d.status in OPEN_DISPUTES)
        milestones = [
            AdminProjectMilestone(
                id=mm.milestone.id, name=mm.milestone.name, status=mm.milestone.status.value,
                payment_stage=mm.stage.value,
                escrow_status=mm.escrow.status.value if mm.escrow else None,
                amount_paisa=mm.escrow.amount_paisa if mm.escrow and mm.escrow.amount_paisa
                else None,
            )
            for mm in money.milestones
        ]  # fmt: skip
        why = cannot_cancel(project, [mm.milestone for mm in money.milestones], open_n)
        return AdminProjectDetail(
            project=_item(project, client or "Deleted user", open_n),
            client_id=project.client_id, start_date=project.start_date,
            deadline_days=project.deadline_days, cancel_reason=project.cancel_reason,
            cancelled_at=project.cancelled_at, on_hold_since=project.on_hold_since,
            team=members, milestones=milestones,
            disputes=[AdminProjectDispute(id=d.id, category=d.category.value,
                                          status=d.status.value, origin=d.origin,
                                          created_at=d.created_at) for d in cases],
            released_paisa=money.released_paisa, committed_paisa=money.committed_paisa,
            bonus_remaining_paisa=max(money.bonus_remaining, 0),
            can_cancel=why is None, cannot_cancel_reason=why,
        )  # fmt: skip
