"""`reputation.update_project` (spec §9.1.1, §9.14, §11, §17 Phase 11; D227–D232, D234,
D244–D246, D255–D257).

For a COMPLETED project, in one SYSTEM transaction under a per-project advisory lock:

1. refresh the trust of everyone who reviewed (and of the client, who rates milestones);
2. weigh every revealed review with §9.14's rules (`algorithms/review_rules.py`) and store its
   final `weight` and `flags`; rule 3 may raise a CONSISTENCY flag (D255);
3. for each member COMPLETED with the project (members who left get nothing, D224), build the
   §9.1.1 record from server-side evidence only and upsert the PLATFORM history row (by
   developer and project; a change of inputs bumps `inputs_revision`, D257);
4. recalculate each of them with the Phase 6 engine (logged, change-capped);
5. recompute the client's reputation (D231);
6. tell each developer whose snapshot changed, once per run.

Idempotent: with the same evidence a second run writes no new log rows, changes no snapshot and
sends nothing (§17 "running twice doesn't double-count").
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms import communication as comm
from app.algorithms import review_rules as rr
from app.algorithms import teamwork, weeks
from app.algorithms.filtering import Mode
from app.algorithms.reputation import ProjectRecord
from app.algorithms.trust import weighted_mean
from app.core.audit import write_audit
from app.core.github_rules import reviews_on_teammates
from app.core.logging import get_logger
from app.core.notification_types import NotificationType
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, TeamMember
from app.models.money import Dispute, MilestoneSubmission, Payout, SubmissionDecision
from app.models.profiles import ExternalReview, Skill, VerificationStatus
from app.models.projects import Milestone, Project, ProjectSlot, ProjectStatus
from app.models.reputation import ReputationHistory, ReputationSnapshot, ReputationSource
from app.models.reviews import (
    ClientReputation,
    FlagRule,
    MilestoneRating,
    Review,
    ReviewKind,
    ReviewStatus,
    ReviewVisibility,
)
from app.models.workspace import ActivityEvent, Checkin, Task
from app.schemas.platform_settings import PlatformSettingsValues
from app.schemas.reputation import Contribution, MilestoneWorked
from app.services import (
    github_sync,
    integrity,
    notifications,
    platform_settings,
    reputation_engine,
)
from app.services.workspace import team_of

log = get_logger(__name__)

Q4 = Decimal("0.0001")
ZERO = Decimal(0)
# D228 / D63: work counts as started on time up to two days after the member's first milestone
# began (bids record days needed, not a start date).
START_GRACE_DAYS = 2


def q4(value: Decimal) -> Decimal:
    return value.quantize(Q4)


@dataclass(frozen=True)
class RunResult:
    project_id: uuid.UUID
    developers: int
    log_rows_added: int
    changed: tuple[uuid.UUID, ...]


# --------------------------------------------------------------------------- reviews (§9.14)


async def member_timing(
    db: AsyncSession, project: Project, developer_id: uuid.UUID, joined: datetime | None
) -> tuple[int, date | None]:
    """D228: t from the member's first assigned milestone's start to their last one's finish
    (assigned = in its split, recorded on the milestone rating), at least 1 day; and that first
    start. Without an assigned milestone: from joining to the project's completion."""
    rows = (
        await db.execute(
            select(Milestone.actual_start, Milestone.actual_finish)
            .join(MilestoneRating, MilestoneRating.milestone_id == Milestone.id)
            .where(
                MilestoneRating.project_id == project.id,
                MilestoneRating.developer_ids.contains([developer_id]),
            )
        )
    ).all()
    starts = [r[0] for r in rows if r[0] is not None]
    finishes = [r[1] for r in rows if r[1] is not None]
    if starts and finishes:
        return max(1, (max(finishes) - min(starts)).days), min(starts)
    begin = weeks.dhaka_date(joined) if joined else None
    end = weeks.dhaka_date(project.completed_at) if project.completed_at else None
    if begin is None or end is None:
        return 1, None
    return max(1, (end - begin).days), None


async def _pi_hat(db: AsyncSession, project_id: uuid.UUID, developer_id: uuid.UUID
                  ) -> Decimal | None:  # fmt: skip
    """Π̂ over the developer's payouts in the project (D188, D255)."""
    policies: Any = await db.scalars(
        select(Payout.policy).where(Payout.project_id == project_id,
                                    Payout.developer_id == developer_id)
    )  # fmt: skip
    values = [Decimal(str(p["pi_hat"])) for p in policies.all() if p.get("pi_hat") is not None]
    return (sum(values, ZERO) / len(values)) if values else None


async def weigh_reviews(
    db: AsyncSession,
    project: Project,
    *,
    trust: dict[uuid.UUID, Decimal],
    state: integrity.FlagState,
    settings: PlatformSettingsValues,
    timing: dict[uuid.UUID, int],
    now: datetime,
) -> list[Review]:
    """Store each revealed review's final weight and flags (§9.14 rules 3, 4, 6)."""
    rows = list(
        await db.scalars(
            select(Review)
            .where(Review.project_id == project.id, Review.visibility == ReviewVisibility.VISIBLE)
            .order_by(Review.id)
        )
    )
    peers: dict[uuid.UUID, list[Decimal]] = defaultdict(list)
    for r in rows:
        if r.kind is ReviewKind.DEV_TO_DEV and r.status is not ReviewStatus.INVALIDATED:
            peers[r.reviewee_id].append(rr.normalize(r.overall))
    replication = Mode(settings.algorithm.mode) is Mode.PCS_REPLICATION
    for r in rows:
        if r.status is ReviewStatus.INVALIDATED:
            weight, flags = ZERO, ["INVALIDATED"]
        elif replication:  # §9.0: no evidence-based weighting in replication mode
            weight, flags = Decimal(1), []
        else:
            inconsistent = outlier = False
            if r.kind is ReviewKind.CLIENT_TO_DEV:
                measured = rr.eq11_term(timing.get(r.reviewee_id, 1), project.deadline_days)
                check = rr.consistency(
                    timeliness_stars=int(r.scores["timeliness"]),
                    quality_stars=int(r.scores["quality"]),
                    measured_t=measured,
                    pi_hat=await _pi_hat(db, project.id, r.reviewee_id),
                    threshold=settings.consistency.threshold,
                )
                inconsistent = check.inconsistent
                if check.raise_flag:
                    await integrity.upsert_flag(
                        db, FlagRule.CONSISTENCY, "REVIEW", [r.id],
                        {"project_id": str(project.id), "diff": str(q4(check.diff)),
                         "measured_timeliness": str(q4(measured))},
                        now=now,
                    )  # fmt: skip
            elif r.kind is ReviewKind.DEV_TO_DEV:
                outlier = rr.is_outlier(rr.normalize(r.overall), peers[r.reviewee_id],
                                        has_comment=bool(r.comment))  # fmt: skip
            flagged = r.id in state.open_reviews or r.reviewer_id in state.open_users
            result = rr.final_weight(
                trust.get(r.reviewer_id, Decimal(1)), inconsistent=inconsistent, outlier=outlier,
                contested=r.status is ReviewStatus.CONTESTED, flagged=flagged,
            )  # fmt: skip
            weight, flags = result.weight, list(result.flags)
        weight = q4(weight)
        if r.weight != weight or list(r.flags) != flags:
            r.weight = weight
            r.flags = flags
    await db.flush()
    return rows


# --------------------------------------------------------------------------- the record


async def _evidence(
    db: AsyncSession,
    project: Project,
    member: TeamMember,
    first_start: date | None,
) -> tuple[comm.CommunicationEvidence, int]:
    """§9.1.4's evidence and §9.1.5's blockers answered, from Phase 9's records only."""
    dev = member.developer_id
    end = project.review_window_opens_at or project.completed_at
    expected: list[date] = []
    if member.joined_at is not None and end is not None:
        expected = weeks.finished_weeks(member.joined_at, end, end)
    on_time = await db.scalar(
        select(func.count()).select_from(Checkin).where(
            Checkin.team_member_id == member.id, Checkin.on_time.is_(True),
            Checkin.week_start.in_(expected or [date.min]),
        )
    )  # fmt: skip
    events = (
        await db.execute(
            select(ActivityEvent.type, ActivityEvent.entity_id, ActivityEvent.data,
                   ActivityEvent.at, ActivityEvent.actor_id)
            .where(
                ActivityEvent.project_id == project.id,
                ActivityEvent.type.in_(("comment.replied", "task.done", "task.reopened",
                                        "work.started", "blocker.answered")),
            )
            .order_by(ActivityEvent.at, ActivityEvent.id)
        )
    ).all()  # fmt: skip
    replies: list[int] = []
    done_by_me: set[uuid.UUID] = set()
    reopened: set[uuid.UUID] = set()
    started: datetime | None = None
    answered = 0
    for kind, entity, data, at, actor in events:
        if kind == "task.reopened" and entity is not None:
            reopened.add(entity)
        if actor != dev:
            continue
        if kind == "comment.replied":
            replies.append(int(data.get("response_seconds", 0)))
        elif kind == "task.done" and entity is not None:
            done_by_me.add(entity)
        elif kind == "work.started" and started is None:
            started = at
        elif kind == "blocker.answered":
            answered += 1
    assigned = await db.scalar(
        select(func.count()).select_from(Task).where(Task.project_id == project.id,
                                                     Task.assignee_id == dev)
    )  # fmt: skip
    if not assigned:
        on_time_start: bool | None = None
    elif started is None or first_start is None:
        on_time_start = started is not None
    else:
        on_time_start = weeks.dhaka_date(started) <= first_start + timedelta(days=START_GRACE_DAYS)
    ev = comm.CommunicationEvidence(
        expected_weeks=len(expected), on_time_checkins=int(on_time or 0),
        reply_seconds=tuple(replies), done_tasks=len(done_by_me),
        done_kept=len(done_by_me - reopened), started_on_time=on_time_start,
    )  # fmt: skip
    return ev, answered


async def _reviews_on_teammates(db: AsyncSession, project: Project, member: TeamMember) -> int:
    """§9.1.5's `code_reviews_given_on_teammates_PRs`, from the last GitHub sync (D332); 0 without
    a repository. Syncs end with the review window, so the number is final here."""
    team = set(await db.scalars(
        select(TeamMember.developer_id).where(TeamMember.team_id == member.team_id)
    ))  # fmt: skip
    events = await github_sync.stored_events(db, project.id)
    return reviews_on_teammates(events, team, member.developer_id)


async def _internal_slots(
    db: AsyncSession,
    project: Project,
    developer_id: uuid.UUID,
    client_weight: Decimal,
    reviews: list[Review],
    *,
    state: integrity.FlagState,
) -> tuple[Decimal, ...]:
    """D227, D245, D256: milestone ratings in approval order (dropped while the client weighs
    0), then the client's one-voice project-end overall over 12 months."""
    slots: list[Decimal] = []
    if client_weight > 0:
        ratings = await db.scalars(
            select(MilestoneRating.rating)
            .where(MilestoneRating.project_id == project.id,
                   MilestoneRating.developer_ids.contains([developer_id]))
            .order_by(MilestoneRating.at, MilestoneRating.id)
        )  # fmt: skip
        slots.extend(rr.normalize(r) for r in ratings.all())
    as_of = project.completed_at
    if as_of is None:  # run() already refuses a COMPLETED project without its date
        raise ValueError(f"project {project.id} has no completion date")
    earlier = (
        await db.execute(
            select(Review.id, Review.overall, Review.weight, Project.completed_at)
            .join(Project, Project.id == Review.project_id)
            .where(
                Review.reviewer_id == project.client_id,
                Review.reviewee_id == developer_id,
                Review.kind == ReviewKind.CLIENT_TO_DEV,
                Review.visibility == ReviewVisibility.VISIBLE,
                Project.status == ProjectStatus.COMPLETED,
                Project.id != project.id,
            )
        )
    ).all()
    # An earlier project's stored weight dates from its own last update: a flag raised since
    # weighs it 0 now, as weigh_reviews does here, so the result doesn't depend on update order.
    dated = [rr.DatedRating(at, rr.normalize(o), ZERO if client_weight == 0
                            or rid in state.open_reviews else w)
             for rid, o, w, at in earlier if at is not None]  # fmt: skip
    dated += [rr.DatedRating(as_of, rr.normalize(r.overall), r.weight) for r in reviews
              if r.kind is ReviewKind.CLIENT_TO_DEV and r.reviewee_id == developer_id]  # fmt: skip
    final = rr.one_voice(dated, as_of)
    if final is not None:
        slots.append(final)
    return tuple(q4(s) for s in slots)


async def _external_slots(
    db: AsyncSession, developer_id: uuid.UUID, start: date | None, end: date | None
) -> tuple[Decimal, ...]:
    """A8: admin-verified external reviews dated inside the project's period."""
    if start is None or end is None:
        return ()
    rows = await db.scalars(
        select(ExternalReview.rating_norm)
        .where(ExternalReview.developer_id == developer_id,
               ExternalReview.status == VerificationStatus.VERIFIED,
               ExternalReview.project_date.between(start, end))
        .order_by(ExternalReview.project_date, ExternalReview.id)
    )  # fmt: skip
    return tuple(q4(Decimal(v)) for v in rows.all())


async def project_record(
    db: AsyncSession,
    project: Project,
    member: TeamMember,
    *,
    reviews: list[Review],
    trust: dict[uuid.UUID, Decimal],
    state: integrity.FlagState,
    t_days: int,
    first_start: date | None,
) -> ProjectRecord:
    """§9.1.1 for one member of one completed project (D228), every number `Decimal` to 4
    places."""
    dev = member.developer_id
    domain = await db.scalar(
        select(Skill.domain).join(ProjectSlot, ProjectSlot.skill_id == Skill.id)
        .where(ProjectSlot.id == member.slot_id)
    )  # fmt: skip
    ev, answered = await _evidence(db, project, member, first_start)
    e_comm = comm.evidence_score(ev)
    about = [r for r in reviews if r.reviewee_id == dev]
    client_review = next((r for r in about if r.kind is ReviewKind.CLIENT_TO_DEV), None)
    r_comm = None
    if client_review is not None and client_review.weight > 0:
        r_comm = rr.normalize(int(client_review.scores["communication"]))
    peer_reviews = [r for r in about if r.kind is ReviewKind.DEV_TO_DEV]
    peer = rr.trimmed_mean([rr.normalize(r.overall) for r in peer_reviews],
                           [r.weight for r in peer_reviews])  # fmt: skip
    reviewed = await _reviews_on_teammates(db, project, member)
    gamma_team = teamwork.gamma_team(peer, teamwork.help_score(answered, reviewed))
    client_weight = ZERO if (project.client_id in state.open_users
                             or project.client_id in state.colluders) else Decimal(1)  # fmt: skip
    end = weeks.dhaka_date(project.completed_at) if project.completed_at else None
    return ProjectRecord(
        history_id=f"{dev}:{project.id}",
        domain=str(domain.value if domain is not None else "FRONTEND"),
        client_key=str(project.client_id),
        t_days=t_days,
        deadline_days=project.deadline_days,
        gamma_comm=q4(comm.gamma_comm(e_comm, r_comm)),
        gamma_team=q4(gamma_team),
        internal_slots=await _internal_slots(db, project, dev, client_weight, reviews, state=state),
        external_slots=await _external_slots(db, dev, first_start, end),
    )


async def upsert_history(
    db: AsyncSession, project: Project, developer_id: uuid.UUID, record: ProjectRecord
) -> ReputationHistory:
    """One PLATFORM row per developer and project (D228); changed inputs bump the revision
    (D257), the same inputs change nothing."""
    values: dict[str, Any] = {
        "domain": record.domain, "client_key": record.client_key, "t_days": record.t_days,
        "deadline_days": record.deadline_days, "gamma_comm": record.gamma_comm,
        "gamma_team": record.gamma_team, "internal_slots": list(record.internal_slots),
        "external_slots": list(record.external_slots),
    }  # fmt: skip
    row = await db.scalar(
        select(ReputationHistory).where(
            ReputationHistory.developer_id == developer_id,
            ReputationHistory.project_id == project.id,
            ReputationHistory.source == ReputationSource.PLATFORM,
        )
    )
    if row is None:
        row = ReputationHistory(
            developer_id=developer_id, source=ReputationSource.PLATFORM, project_id=project.id,
            project_label=project.title[:120], completed_at=project.completed_at, **values,
        )  # fmt: skip
        db.add(row)
        await db.flush()
        return row
    current = {
        "domain": row.domain.value, "client_key": row.client_key, "t_days": row.t_days,
        "deadline_days": row.deadline_days, "gamma_comm": q4(row.gamma_comm),
        "gamma_team": q4(row.gamma_team),
        "internal_slots": [q4(v) for v in row.internal_slots],
        "external_slots": [q4(v) for v in row.external_slots],
    }  # fmt: skip
    if current != values:
        for key, value in values.items():
            setattr(row, key, value)
        row.inputs_revision += 1
        await db.flush()
    return row


# --------------------------------------------------------------------------- client reputation


async def client_reputation(
    db: AsyncSession, client_id: uuid.UUID, settings: PlatformSettingsValues
) -> ClientReputation:
    """D231, recomputed from the client's completed projects and decisions."""
    rows = (
        await db.execute(
            select(Review.overall, Review.weight)
            .join(Project, Project.id == Review.project_id)
            .where(Review.reviewee_id == client_id, Review.kind == ReviewKind.DEV_TO_CLIENT,
                   Review.visibility == ReviewVisibility.VISIBLE,
                   Project.status == ProjectStatus.COMPLETED)
        )
    ).all()  # fmt: skip
    values = [rr.normalize(o) for o, _w in rows]
    weights = [w for _o, w in rows]
    avg = weighted_mean(values, weights)
    decided = (
        await db.execute(
            select(MilestoneSubmission.submitted_at, MilestoneSubmission.decided_at,
                   MilestoneSubmission.auto)
            .join(Project, Project.id == MilestoneSubmission.project_id)
            .where(Project.client_id == client_id, MilestoneSubmission.decided_at.is_not(None),
                   MilestoneSubmission.decision != SubmissionDecision.PENDING)
        )
    ).all()  # fmt: skip
    window = timedelta(days=settings.pay.auto_approve_days)
    on_time = sum(1 for s, d, auto in decided if not auto and d is not None and d - s <= window)
    milestones = await db.scalar(
        select(func.count())
        .select_from(Milestone)
        .join(Project, Project.id == Milestone.project_id)
        .where(Project.client_id == client_id,
               Project.status.in_((ProjectStatus.IN_PROGRESS, ProjectStatus.REVIEW_WINDOW,
                                   ProjectStatus.COMPLETED)))
    )  # fmt: skip
    disputes = await db.scalar(
        select(func.count()).select_from(Dispute).join(Project, Project.id == Dispute.project_id)
        .where(Project.client_id == client_id, Dispute.milestone_id.is_not(None),
               Dispute.opened_by != client_id)
    )  # fmt: skip
    completed = await db.scalar(
        select(func.count()).select_from(Project)
        .where(Project.client_id == client_id, Project.status == ProjectStatus.COMPLETED)
    )  # fmt: skip
    data = {
        "avg_rating": q4(avg) if avg is not None else None,
        "rating_weight": q4(sum(weights, ZERO)),
        "on_time_approval_rate": q4(Decimal(on_time) / len(decided)) if decided else None,
        "dispute_rate": q4(min(Decimal(1), Decimal(disputes or 0) / milestones))
        if milestones
        else None,
        "completed_projects": int(completed or 0),
    }
    await db.execute(
        insert(ClientReputation)
        .values(client_id=client_id, **data)
        .on_conflict_do_update(index_elements=["client_id"], set_=data)
    )
    row = await db.scalar(select(ClientReputation).where(ClientReputation.client_id == client_id))
    if row is None:  # pragma: no cover - the upsert above wrote it
        raise RuntimeError("client reputation was not stored")
    return row


# --------------------------------------------------------------------------- the run


def _snapshot_tuple(s: ReputationSnapshot | None) -> tuple[Any, ...] | None:
    if s is None:
        return None
    return (s.omega, s.x, s.xm, s.beta, s.mu, s.t, s.c, s.p, s.completed_projects)


async def run(db: AsyncSession, project_id: uuid.UUID, *, now: datetime) -> RunResult | None:
    """The whole update in the caller's SYSTEM transaction (the caller commits). None when the
    project isn't COMPLETED."""
    key = f"reputation.update_project:{project_id}"
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))
    project = await db.get(Project, project_id)
    if project is None or project.status != ProjectStatus.COMPLETED:
        return None
    if project.completed_at is None:
        # Fail closed: without a completion date the 12-month one-voice window has no end.
        log.warning("reputation_update_skipped_no_completion_date", project_id=str(project_id))
        return None
    version, settings = await platform_settings.get_active(db)
    team = await team_of(db, project.id)
    members = list(
        await db.scalars(
            select(TeamMember)
            .where(TeamMember.team_id == team.id, TeamMember.status == MemberStatus.COMPLETED)
            .order_by(TeamMember.id)
        )
    ) if team is not None else []  # fmt: skip
    reviewers = set(
        await db.scalars(select(Review.reviewer_id).where(Review.project_id == project.id))
    )
    state = await integrity.flag_state(db)
    trust = await integrity.refresh_trust(
        db, reviewers | {project.client_id}, settings, now=now, state=state
    )
    timing: dict[uuid.UUID, int] = {}
    starts: dict[uuid.UUID, date | None] = {}
    for m in members:
        timing[m.developer_id], starts[m.developer_id] = await member_timing(
            db, project, m.developer_id, m.joined_at
        )
    reviews = await weigh_reviews(
        db, project, trust=trust, state=state, settings=settings, timing=timing, now=now
    )
    before = {
        m.developer_id: _snapshot_tuple(
            await db.scalar(select(ReputationSnapshot)
                            .where(ReputationSnapshot.developer_id == m.developer_id))
        )
        for m in members
    }  # fmt: skip
    for m in members:
        record = await project_record(
            db, project, m, reviews=reviews, trust=trust, state=state,
            t_days=timing[m.developer_id], first_start=starts[m.developer_id],
        )  # fmt: skip
        await upsert_history(db, project, m.developer_id, record)
    added = 0
    changed: list[uuid.UUID] = []
    # β for developers without internal reviews comes from every history (D98), so this project's
    # new records can move it for everyone: recalculate all developers, members first (D264).
    everyone = await reputation_engine.developers_with_history(db)
    beta0 = await reputation_engine.resolve_newcomer_review(db, everyone, settings)
    member_ids = {m.developer_id for m in members}
    for dev in everyone:
        if dev not in member_ids:
            outcome = await reputation_engine.recalculate(db, dev, settings, version, beta0)
            added += outcome.log_rows_added if outcome is not None else 0
    for m in members:
        outcome = await reputation_engine.recalculate(db, m.developer_id, settings, version, beta0)
        if outcome is not None:
            added += outcome.log_rows_added
        after = _snapshot_tuple(
            await db.scalar(select(ReputationSnapshot)
                            .where(ReputationSnapshot.developer_id == m.developer_id))
        )  # fmt: skip
        if after != before[m.developer_id]:
            changed.append(m.developer_id)
            await notifications.notify(
                db, m.developer_id, NotificationType.REPUTATION_UPDATED,
                title="Your reputation was updated",
                body=f"“{project.title}” is complete. See what changed and why.",
                link="/dev/reputation", at=now,
            )  # fmt: skip
    await client_reputation(db, project.client_id, settings)
    if added or changed:
        await write_audit(
            db, action="reputation.update_project", entity_type="project",
            entity_id=project.id, actor_role="SYSTEM",
            after={"developers": len(members), "log_rows_added": added,
                   "changed": len(changed), "settings_version": version},
        )  # fmt: skip
    return RunResult(project.id, len(members), added, tuple(changed))


async def update_project(project_id: uuid.UUID, now: datetime) -> RunResult | None:
    """The job body: one SYSTEM transaction; re-runnable at any time (D232, D234)."""
    async with open_session(DbContext.system(), job=True) as db:
        result = await run(db, project_id, now=now)
        await db.commit()
    return result


# ------------------------------------------------------------------ contribution (§13.5 #16)


async def contribution(
    db: AsyncSession, project_id: uuid.UUID, developer_id: uuid.UUID
) -> Contribution | None:
    """What one developer did on one completed project, from the same evidence the update
    reads (D228); only their own figures (D181, D220). None if they weren't a member."""
    project = await db.get(Project, project_id)
    team = await team_of(db, project_id) if project is not None else None
    if project is None or team is None:
        return None
    member = await db.scalar(
        select(TeamMember).where(TeamMember.team_id == team.id,
                                 TeamMember.developer_id == developer_id)
    )  # fmt: skip
    if member is None:
        return None
    _t, first_start = await member_timing(db, project, developer_id, member.joined_at)
    ev, _answered = await _evidence(db, project, member, first_start)
    rated = (
        await db.execute(
            select(Milestone.name, MilestoneRating.rating)
            .join(MilestoneRating, MilestoneRating.milestone_id == Milestone.id)
            .where(MilestoneRating.project_id == project_id,
                   MilestoneRating.developer_ids.contains([developer_id]))
            .order_by(MilestoneRating.at, MilestoneRating.id)
        )
    ).all()  # fmt: skip
    done_ids = list(
        await db.scalars(
            select(ActivityEvent.entity_id).where(
                ActivityEvent.project_id == project_id, ActivityEvent.type == "task.done",
                ActivityEvent.actor_id == developer_id,
            ).distinct()
        )
    )  # fmt: skip
    hours = await db.scalar(
        select(func.coalesce(func.sum(Task.estimate_hours), 0)).where(Task.id.in_(done_ids))
    ) if done_ids else 0  # fmt: skip
    paid = await db.scalar(
        select(func.coalesce(func.sum(Payout.paid_paisa), 0)).where(
            Payout.project_id == project_id, Payout.developer_id == developer_id
        )
    )
    label = await db.scalar(
        select(ProjectSlot.label).where(ProjectSlot.id == member.slot_id)
    )  # fmt: skip
    return Contribution(
        slot_label=label or "", milestones=[MilestoneWorked(name=n, rating=r) for n, r in rated],
        tasks_done=len(done_ids), task_hours=Decimal(hours or 0),
        checkins_on_time=ev.on_time_checkins, checkins_expected=ev.expected_weeks,
        paid_paisa=int(paid or 0),
    )  # fmt: skip
