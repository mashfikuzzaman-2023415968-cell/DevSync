"""Client analytics (spec §13.5 screen 28; D199, D231): on-time rate, spend against budget,
revisions per milestone and the team's ratings over the client's started projects. Only the
caller's own projects; read as SYSTEM after the role check (escrows and payouts are
participant-scoped under RLS). One function per fact: the rating comes from
`client_reputation.summary`, money from the escrows Phase 10 funded.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.core.authz import authorize
from app.db.context import DbContext
from app.db.session import open_session
from app.models.money import Escrow, Payout
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.models.reviews import MilestoneRating
from app.schemas.client_analytics import ClientAnalytics, ProjectAnalytics
from app.schemas.reviews import ClientRatingSummary
from app.services import client_reputation
from app.services.context import Ctx

STARTED = (ProjectStatus.IN_PROGRESS, ProjectStatus.REVIEW_WINDOW, ProjectStatus.COMPLETED)
FINISHED = (MilestoneStatus.PAID, MilestoneStatus.APPROVED, MilestoneStatus.AUTO_APPROVED)
Q4 = Decimal("0.0001")


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


async def analytics(ctx: Ctx) -> ClientAnalytics:
    authorize(ctx.principal, "client_analytics.read")
    async with _system() as db:
        projects = list(
            await db.scalars(
                select(Project)
                .where(Project.client_id == ctx.uid, Project.status.in_(STARTED))
                .order_by(Project.created_at.desc(), Project.id)
            )
        )
        ids = [p.id for p in projects]
        milestones = list(await db.scalars(select(Milestone).where(Milestone.project_id.in_(ids))))
        escrows = list(await db.scalars(select(Escrow).where(Escrow.project_id.in_(ids))))
        on_time: dict[Any, bool] = {}
        for mid, policy in (
            await db.execute(select(Payout.milestone_id, Payout.policy)
                             .where(Payout.project_id.in_(ids)))
        ).all():  # fmt: skip
            on_time[mid] = on_time.get(mid, True) and bool(policy.get("on_time"))
        ratings: dict[Any, list[int]] = defaultdict(list)
        for pid, rating in (
            await db.execute(select(MilestoneRating.project_id, MilestoneRating.rating)
                             .where(MilestoneRating.project_id.in_(ids)))
        ).all():  # fmt: skip
            ratings[pid].append(rating)
        full = await client_reputation.summary(db, ctx.uid)
        # Built inside the session: the rows are ORM objects.
        rows = []
        for p in projects:
            ms = [m for m in milestones if m.project_id == p.id]
            done = [m for m in ms if m.status in FINISHED]
            mine = ratings.get(p.id, [])
            rows.append(ProjectAnalytics(
                project_id=p.id, title=p.title, status=p.status.value, budget_paisa=p.budget_paisa,
                spent_paisa=sum(e.gross_paisa for e in escrows if e.project_id == p.id),
                milestones=len(ms), milestones_finished=len(done),
                milestones_on_time=sum(1 for m in done if on_time.get(m.id, False)),
                revisions=sum(m.revision_count for m in ms),
                average_rating=(Decimal(sum(mine)) / len(mine)).quantize(Decimal("0.01"))
                if mine else None,
                completed_at=p.completed_at,
            ))  # fmt: skip
    finished = sum(r.milestones_finished for r in rows)
    total_ms = sum(r.milestones for r in rows)
    return ClientAnalytics(
        projects=rows,
        started_projects=len(rows),
        completed_projects=sum(1 for r in rows if r.status == ProjectStatus.COMPLETED.value),
        on_time_rate=(Decimal(sum(r.milestones_on_time for r in rows)) / finished).quantize(Q4)
        if finished else None,
        spent_paisa=sum(r.spent_paisa for r in rows),
        budget_paisa=sum(r.budget_paisa for r in rows),
        revisions_per_milestone=(Decimal(sum(r.revisions for r in rows)) / total_ms).quantize(Q4)
        if total_ms else None,
        my_rating=ClientRatingSummary(new_client=full.new_client,
                                      rating_display=full.rating_display,
                                      completed_projects=full.completed_projects),
    )  # fmt: skip
