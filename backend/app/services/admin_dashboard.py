"""The admin dashboard (spec §13.5 screen 43; D280). Everything is counted as SYSTEM (RLS hides
other people's rows from a web session) and returned as aggregates only.

The fairness snapshot reads real formation: every team formed in the last `WINDOW_DAYS` days,
its members' bids matched to the candidate snapshot of the run that chose them, so "newcomer"
means a newcomer when they were selected. The Gini coefficient is of selection counts over every
developer who was a candidate in those runs (0 for the never-selected), as §19 E3 measures it.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app.algorithms.fairness import gini
from app.core.authz import authorize
from app.core.money_types import OPEN_DISPUTES, AlertStatus
from app.core.review_types import FlagStatus
from app.core.settings_cache import active_settings
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import FormationRun, MemberStatus, Team, TeamMember
from app.models.identity import User, UserRole, UserStatus
from app.models.money import Dispute, PlatformAlert
from app.models.projects import Project, ProjectStatus
from app.models.reputation import ReputationSnapshot
from app.models.reviews import IntegrityFlag
from app.schemas.admin_dashboard import (
    Dashboard,
    DashboardAlert,
    DashboardCounts,
    FairnessSnapshot,
    WorkerDistribution,
)
from app.services.context import Ctx

WINDOW_DAYS = 90
RECENT_ALERTS = 5
SELECTED = (MemberStatus.ACTIVE, MemberStatus.COMPLETED, MemberStatus.LEFT, MemberStatus.REMOVED)
BIDDING = (ProjectStatus.BIDDING, ProjectStatus.FORMING, ProjectStatus.TEAM_PENDING)
ACTIVE = (ProjectStatus.IN_PROGRESS, ProjectStatus.ON_HOLD, ProjectStatus.REVIEW_WINDOW)


async def _count(db: Any, model: Any, *cond: Any) -> int:
    return int(await db.scalar(select(func.count()).select_from(model).where(*cond)) or 0)


async def _counts(db: Any) -> DashboardCounts:
    roles = dict((await db.execute(
        select(User.role, func.count()).where(User.status == UserStatus.ACTIVE)
        .group_by(User.role))).tuples().all())  # fmt: skip
    projects = dict((await db.execute(
        select(Project.status, func.count()).group_by(Project.status))).tuples().all())  # fmt: skip
    return DashboardCounts(
        clients=int(roles.get(UserRole.CLIENT, 0)),
        developers=int(roles.get(UserRole.DEVELOPER, 0)),
        admins=int(roles.get(UserRole.ADMIN, 0)),
        suspended=await _count(db, User, User.status == UserStatus.SUSPENDED),
        projects_open_for_bids=sum(int(projects.get(s, 0)) for s in BIDDING),
        projects_active=sum(int(projects.get(s, 0)) for s in ACTIVE),
        projects_completed=int(projects.get(ProjectStatus.COMPLETED, 0)),
        open_disputes=await _count(db, Dispute, Dispute.status.in_(list(OPEN_DISPUTES))),
        open_flags=await _count(db, IntegrityFlag, IntegrityFlag.status == FlagStatus.OPEN),
        open_alerts=await _count(db, PlatformAlert, PlatformAlert.status == AlertStatus.OPEN),
    )


async def _workers(db: Any, threshold: int) -> WorkerDistribution:
    new = func.coalesce(ReputationSnapshot.completed_projects, 0) < threshold
    q = (
        select(func.count().filter(new), func.count().filter(~new))
        .select_from(User)
        .outerjoin(ReputationSnapshot, ReputationSnapshot.developer_id == User.id)
        .where(User.role == UserRole.DEVELOPER, User.status == UserStatus.ACTIVE)
    )
    newcomers, experienced = (await db.execute(q)).one()
    return WorkerDistribution(newcomers=int(newcomers or 0), experienced=int(experienced or 0),
                              threshold=threshold)  # fmt: skip


async def fairness_between(
    db: Any, since: datetime, until: datetime, days: int
) -> tuple[FairnessSnapshot, Counter[str], list[float], float | None]:
    """Teams formed in [since, until): the snapshot, places per candidate (0 for the never
    picked), each run's cost of fairness (§9.5) and the newcomers' share of the candidates (what
    picking at random would give them), for the dashboard and Fairness analytics."""
    teams = (await db.execute(
        select(Team.id, FormationRun.candidate_snapshot, FormationRun.result)
        .join(FormationRun, FormationRun.id == Team.run_id)
        .where(Team.created_at >= since, Team.created_at < until))).all()  # fmt: skip
    newcomer_bid: dict[str, bool] = {}
    candidates: set[str] = set()
    costs: list[float] = []
    newcomer_devs: set[str] = set()
    for _team, snapshot, result in teams:
        cost = ((result or {}).get("fairness") or {}).get("cost")
        if isinstance(cost, int | float):
            costs.append(float(cost))
        for c in (snapshot or {}).get("candidates", []):
            newcomer_bid[str(c.get("bid_id"))] = bool(c.get("newcomer"))
            candidates.add(str(c.get("developer_id")))
            if c.get("newcomer"):
                newcomer_devs.add(str(c.get("developer_id")))
    members = (await db.execute(
        select(TeamMember.developer_id, TeamMember.bid_id)
        .where(TeamMember.team_id.in_([t[0] for t in teams]),
               TeamMember.status.in_(list(SELECTED))))).all() if teams else []  # fmt: skip
    picked = Counter(str(dev) for dev, _bid in members)
    newcomer_places = sum(1 for _dev, bid in members if newcomer_bid.get(str(bid)))
    pool = candidates | set(picked)
    counts = Counter({d: picked.get(d, 0) for d in pool})
    snap = FairnessSnapshot(
        days=days, teams=len(teams), places=len(members),
        newcomer_places=newcomer_places,
        newcomer_share=round(newcomer_places / len(members), 4) if members else None,
        candidates=len(pool),
        gini=round(gini([picked.get(d, 0) for d in pool]), 4) if pool else None,
    )  # fmt: skip
    baseline = round(len(newcomer_devs) / len(candidates), 4) if candidates else None
    return snap, counts, costs, baseline


async def dashboard(ctx: Ctx) -> Dashboard:
    """`GET /admin/dashboard`."""
    authorize(ctx.principal, "admin.dashboard.read")
    async with open_session(DbContext.system(), job=True) as db:
        settings = await active_settings(db)
        alerts = list(await db.scalars(
            select(PlatformAlert).where(PlatformAlert.status == AlertStatus.OPEN)
            .order_by(PlatformAlert.created_at.desc()).limit(RECENT_ALERTS)))  # fmt: skip
        return Dashboard(
            counts=await _counts(db),
            workers=await _workers(db, settings.newcomer.threshold),
            fairness=(await fairness_between(
                db, ctx.now - timedelta(days=WINDOW_DAYS), ctx.now, WINDOW_DAYS))[0],
            alerts=[DashboardAlert(id=a.id, type=a.type, severity=a.severity.value,
                                   message=a.message, created_at=a.created_at) for a in alerts],
            as_of=ctx.now,
        )  # fmt: skip
