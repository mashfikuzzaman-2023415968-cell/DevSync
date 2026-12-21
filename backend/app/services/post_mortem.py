"""The post-mortem (spec §10.2, §13.5 screen 41, §17 Phase 11; D151, D199, D233).

Available once the project is COMPLETED, to its participants and admins (404 for anyone else,
409 `INVALID_STATE` "available when the project completes" before):

- **planned vs actual:** the baseline duration against the day the last milestone finished; the
  milestones with planned and actual dates, revisions and rating;
- **critical delays with causes** from the daily forecast snapshots (D151): each day the forecast
  finish slipped and the milestones that caused it ("+2 days because Dashboard frontend finished
  late");
- **team changes:** members who left, were removed or were replaced, with dates, never reasons
  (D149);
- **each member's reputation change** with plain reasons, from the log rows of this project
  (newest settings version and revision, D257);
- **money:** the client and admins see the budget against what was funded, paid, kept as fees
  and refunded (Phase 10's one function per fact, D199); a member sees only their own payments
  (D181, D220: no teammate's reward, V or c, no sealed price).
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.cpm import CpmError, MilestoneInput, compute_cpm
from app.algorithms.reputation import TraceEntry
from app.algorithms.reputation_explain import LABELS, explain_change
from app.core.authz import authorize
from app.core.errors import InvalidStateTransition, NotFoundError
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, TeamMember
from app.models.money import Escrow, MilestoneSubmission, Payout, SubmissionDecision
from app.models.profiles import Skill
from app.models.projects import (
    Milestone,
    MilestoneDependency,
    Project,
    ProjectSlot,
    ProjectStatus,
)
from app.models.reputation import ReputationLog
from app.models.workspace import ActivityEvent, ForecastSnapshot
from app.schemas.post_mortem import (
    Budget,
    Delay,
    DelayCause,
    Duration,
    MemberReputation,
    MilestoneRow,
    ParameterChange,
    PostMortemForClient,
    PostMortemForMember,
    TeamChange,
)
from app.services import earnings, escrow, people, reviews
from app.services.context import Ctx
from app.services.workspace import team_of

ORDER = ("p", "beta", "t", "mu", "c", "omega", "x", "xm")


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _day(start: date | None, offset: Any) -> date | None:
    if start is None or offset is None:
        return None
    return start + timedelta(days=int(offset))


def delays_from(snapshots: list[ForecastSnapshot]) -> list[Delay]:
    """Each day the forecast's impact grew, with that day's causes (D151). PURE over the rows."""
    out: list[Delay] = []
    previous = 0
    for snap in sorted(snapshots, key=lambda s: (s.day, s.id)):
        impact = int(snap.impact_days)
        if impact > previous:
            causes = [
                DelayCause(milestone_id=uuid.UUID(str(c["milestone_id"])), name=str(c["name"]),
                           days_late=int(c["days_late"]))
                for c in snap.forecast.get("causes", [])
            ]  # fmt: skip
            out.append(Delay(day=snap.day, added_days=impact - previous, total_days=impact,
                             causes=causes))  # fmt: skip
        previous = impact
    return out


async def _baseline_plan(
    db: AsyncSession, project_id: uuid.UUID, rows: list[Milestone]
) -> dict[str, dict[str, Any]]:
    """The planned schedule from the milestones themselves (CPM), for a project that finished
    before monitoring stored a forecast: the same `planned_es`/`planned_ef`/`critical` a
    snapshot would hold. A plan that no longer computes leaves the planned dates empty."""
    preds: dict[uuid.UUID, list[str]] = {m.id: [] for m in rows}
    for d in await db.scalars(
        select(MilestoneDependency).where(MilestoneDependency.project_id == project_id)
    ):
        preds.setdefault(d.successor_id, []).append(str(d.predecessor_id))
    try:
        cpm = compute_cpm([
            MilestoneInput(id=str(m.id), duration_days=m.duration_days,
                           predecessors=tuple(sorted(preds.get(m.id, ()))), name=m.name)
            for m in rows
        ])  # fmt: skip
    except CpmError:
        return {}
    return {
        mid: {"planned_es": n.es, "planned_ef": n.ef, "critical": n.critical}
        for mid, n in cpm.nodes.items()
    }


async def _milestones(
    db: AsyncSession, project: Project, last: ForecastSnapshot | None
) -> list[MilestoneRow]:
    plan = {str(m["id"]): m for m in (last.forecast.get("milestones", []) if last else [])}
    rows = list(
        await db.scalars(
            select(Milestone).where(Milestone.project_id == project.id)
            .order_by(Milestone.position, Milestone.id)
        )
    )  # fmt: skip
    ratings: dict[uuid.UUID, int] = {}
    for sub in await db.scalars(
        select(MilestoneSubmission)
        .where(MilestoneSubmission.project_id == project.id,
               MilestoneSubmission.decision.in_((SubmissionDecision.APPROVED,
                                                 SubmissionDecision.AUTO_APPROVED)))
        .order_by(MilestoneSubmission.round)
    ):  # fmt: skip
        if sub.rating is not None:
            ratings[sub.milestone_id] = sub.rating
    if not plan:
        plan = await _baseline_plan(db, project.id, rows)
    out = []
    for m in rows:
        p = plan.get(str(m.id), {})
        planned_finish = _day(project.start_date, p.get("planned_ef"))
        late = 0
        if planned_finish is not None and m.actual_finish is not None:
            late = max(0, (m.actual_finish - planned_finish).days)
        out.append(MilestoneRow(
            id=m.id, name=m.name, planned_start=_day(project.start_date, p.get("planned_es")),
            planned_finish=planned_finish, actual_start=m.actual_start,
            actual_finish=m.actual_finish, days_late=late, revisions=m.revision_count,
            rating=ratings.get(m.id), critical=bool(p.get("critical", False)),
        ))  # fmt: skip
    return out


async def _team_changes(db: AsyncSession, project_id: uuid.UUID, names: dict[uuid.UUID, str]
                        ) -> list[TeamChange]:  # fmt: skip
    events = await db.execute(
        select(ActivityEvent.type, ActivityEvent.data, ActivityEvent.at, ActivityEvent.subject_id,
               ActivityEvent.actor_id)
        .where(ActivityEvent.project_id == project_id,
               ActivityEvent.type.in_(("member.left", "member.replaced")))
        .order_by(ActivityEvent.at, ActivityEvent.id)
    )  # fmt: skip
    out = []
    for kind, data, at, subject, actor in events.all():
        who = subject or actor
        how = "REPLACED" if kind == "member.replaced" else str(data.get("how", "LEFT"))
        out.append(TeamChange(kind=how if how in ("LEFT", "REMOVED", "REPLACED") else "LEFT",
                              slot_label=str(data.get("slot_label", "")),
                              name=names.get(who, "Former member") if who else "Former member",
                              at=at))  # fmt: skip
    return out


async def member_changes(db: AsyncSession, project_id: uuid.UUID, developer_id: uuid.UUID
                         ) -> list[ParameterChange]:  # fmt: skip
    """One server function for "a member's reputation delta" (D241): this project's newest log
    rows for the developer, with plain reasons."""
    rows = list(
        await db.scalars(
            select(ReputationLog).where(ReputationLog.project_id == project_id,
                                        ReputationLog.developer_id == developer_id)
        )
    )  # fmt: skip
    if not rows:
        return []
    newest = max((r.settings_version, r.inputs_revision) for r in rows)
    out = []
    for r in sorted(
        (r for r in rows if (r.settings_version, r.inputs_revision) == newest),
        key=lambda r: ORDER.index(r.parameter) if r.parameter in ORDER else len(ORDER),
    ):
        entry = TraceEntry(
            history_id=str(r.history_id),
            parameter=r.parameter,
            old=r.old,
            raw=r.raw_new,
            new=r.new,
            reason_code=r.reason_code,
            inputs=r.inputs,
        )
        explained = explain_change(entry, abs(r.new - r.old))  # fmt: skip
        if explained is None:
            continue
        out.append(ParameterChange(parameter=r.parameter, label=LABELS[r.parameter],
                                   old=Decimal(r.old), new=Decimal(r.new),
                                   reason=explained.sentence))  # fmt: skip
    return out


async def post_mortem(ctx: Ctx, project_id: uuid.UUID) -> PostMortemForClient | PostMortemForMember:
    """`GET /projects/{id}/post-mortem` (D233)."""
    authorize(ctx.principal, "postmortem.read")
    async with _system() as db:
        project = await db.get(Project, project_id)
        if project is None:
            raise NotFoundError
        viewer = await reviews.viewer_of(db, project, ctx)
        if project.status != ProjectStatus.COMPLETED:
            raise InvalidStateTransition(project.status.value, [],
                                         "The post-mortem is available when the project "
                                         "completes.")  # fmt: skip
        snapshots = list(
            await db.scalars(
                select(ForecastSnapshot).where(ForecastSnapshot.project_id == project.id)
            )
        )  # fmt: skip
        last = max(snapshots, key=lambda s: (s.day, s.id)) if snapshots else None
        milestones = await _milestones(db, project, last)
        finishes = [m.actual_finish for m in milestones if m.actual_finish is not None]
        finished_on = max(finishes) if finishes else None
        planned = int(last.forecast.get("baseline_days", project.deadline_days)) if last else (
            project.deadline_days)  # fmt: skip
        duration = Duration(
            planned_days=planned,
            actual_days=(finished_on - project.start_date).days + 1
            if finished_on and project.start_date else None,
            deadline_days=project.deadline_days, start_date=project.start_date,
            finished_on=finished_on,
        )  # fmt: skip
        team = await team_of(db, project.id)
        members = list(
            await db.scalars(select(TeamMember).where(TeamMember.team_id == team.id)
                             .order_by(TeamMember.id))
        ) if team is not None else []  # fmt: skip
        names = await people.display_names(
            db, [project.client_id, *(m.developer_id for m in members)]
        )
        slots = {
            sid: (label or skill)
            for sid, label, skill in (
                await db.execute(
                    select(ProjectSlot.id, ProjectSlot.label, Skill.name)
                    .join(Skill, Skill.id == ProjectSlot.skill_id)
                    .where(ProjectSlot.project_id == project.id)
                )
            ).all()
        }
        reputation = []
        for m in sorted(
            (m for m in members if m.status is MemberStatus.COMPLETED),
            key=lambda m: (names.get(m.developer_id, "").casefold(), str(m.id)),
        ):
            reputation.append(MemberReputation(
                developer_id=m.developer_id, name=names.get(m.developer_id, "Former member"),
                slot_label=slots.get(m.slot_id, ""),
                changes=await member_changes(db, project.id, m.developer_id),
            ))  # fmt: skip
        submitted, expected = await reviews.counts(db, project.id)
        common: dict[str, Any] = {
            "project_id": project.id, "title": project.title,
            "completed_at": project.completed_at, "duration": duration,
            "milestones": milestones, "delays": delays_from(snapshots),
            "team_changes": await _team_changes(db, project.id, names),
            "reputation": reputation, "reviews_submitted": submitted,
            "reviews_expected": expected,
        }  # fmt: skip
        if viewer == "MEMBER":
            paid = sum(
                await db.scalars(select(Payout.paid_paisa).where(
                    Payout.project_id == project.id, Payout.developer_id == ctx.uid))
            )  # fmt: skip
            paid += sum(
                d.paid_paisa
                for d in await earnings.dispute_payments(db, ctx.uid, project_id=project.id)
            )  # D268: a member's share of a dispute decision is a payment too
            return PostMortemForMember(role="MEMBER", my_paid_paisa=int(paid), **common)
        money = await escrow.project_money(db, project)
        escrows = list(await db.scalars(select(Escrow).where(Escrow.project_id == project.id)))
        funded = sum(e.gross_paisa for e in escrows)
        fees = sum(e.fee_paisa for e in escrows if e.gross_paisa > 0)
        refunded = max(0, funded - fees - money.released_paisa - money.committed_paisa)
        budget = Budget(
            budget_paisa=project.budget_paisa, funded_paisa=funded,
            paid_to_members_paisa=money.released_paisa, fees_paisa=fees,
            refunded_paisa=refunded, bonus_funded_paisa=money.bonus_funded,
            bonus_rewards_paisa=money.bonus_rewards, bonus_returned_paisa=money.bonus_returned,
        )  # fmt: skip
        return PostMortemForClient(role=viewer, budget=budget, **common)
