"""Client trust (§25.3; D374–D376, D408, D424): the summary every screen shows about a client,
computed from revealed reviews and verified payment records, and its history.

`refresh` recomputes everything from the records, so it can run any number of times, in any
order. It runs after each change that matters (`touch`), inside the reputation update of a
completed project, and nightly for every client, when waiting records become late and the
platform's average moves the display. Every screen reads the stored row (D408), so a card, a
filter and the profile can't disagree. None of it feeds §9's equations.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms import client_payments as cp
from app.algorithms.review_rules import bayes_display, normalize
from app.algorithms.trust import weighted_mean
from app.core import task_queue
from app.core.fair_work_types import FindingAgainst
from app.core.money_types import (
    HOLDING_DISPUTES,
    OPEN_DISPUTES,
    DisputeCategory,
    DisputeOrigin,
    EscrowStatus,
    SubmissionDecision,
)
from app.core.review_types import CLIENT_CATEGORIES, client_scores
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import ClientReputationHistory, DisputeDecision
from app.models.money import Dispute, Escrow, MilestoneSubmission
from app.models.projects import Milestone, Project, ProjectStatus
from app.models.reviews import ClientReputation, Review, ReviewKind, ReviewVisibility
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import platform_settings

STARTED = (
    ProjectStatus.IN_PROGRESS,
    ProjectStatus.REVIEW_WINDOW,
    ProjectStatus.COMPLETED,
    ProjectStatus.CANCELLED,
)
PAYMENT_CATEGORIES = (DisputeCategory.MILESTONE_QUALITY, DisputeCategory.PAYMENT)
AT_FAULT = frozenset({FindingAgainst.CLIENT.value, FindingAgainst.BOTH.value})
RELEASES = frozenset({"RELEASE_FULL", "PARTIAL"})
JOB_TYPE = "client_trust.refresh"
ZERO = Decimal(0)
Q4 = Decimal("0.0001")
Q2 = Decimal("0.01")
OVERALL = "overall"


def stars(normalised: Decimal) -> Decimal:
    """0–1 back to the 1–5 star scale, to 2 places."""
    return (Decimal(1) + normalised * 4).quantize(Q2)


def one_decimal(value: Decimal | None) -> Decimal | None:
    """Stars as every screen shows them."""
    return value.quantize(Decimal("0.1"), ROUND_HALF_UP) if value is not None else None


def review_count(row: ClientReputation) -> int:
    return int(row.category_avgs.get(OVERALL, {}).get("n", 0))


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def touch(project_id: uuid.UUID) -> None:
    """After a transaction that changed a payment, a dispute or a review committed: refresh the
    project's client."""
    task_queue.enqueue(JOB_TYPE, str(project_id))


# --------------------------------------------------------------------------- facts


def _outcome(
    cases: Sequence[Dispute], decisions: dict[uuid.UUID, DisputeDecision], client_id: uuid.UUID
) -> cp.DisputeOutcome | None:
    """What the last ended case about a milestone says about its client (D424): a case between
    developers says nothing, and neither does one the client opened and withdrew, or opening a
    case would be a way to hide a late payment."""
    ended = []
    for case in cases:
        at = case.resolved_at or case.withdrawn_at
        withdrew = case.withdrawn_at is not None and case.opened_by == client_id
        if at is None or withdrew or client_id not in (case.opened_by, case.respondent_id):
            continue
        ended.append((at, case))
    if not ended:
        return None
    at, case = max(ended, key=lambda e: (e[0], str(e[1].id)))
    decision = decisions.get(case.id)
    fault = (
        case.withdrawn_at is None
        and decision is not None
        and decision.finding_against in AT_FAULT
        and decision.outcome.get("kind") in RELEASES
    )
    return cp.DisputeOutcome(at, client_at_fault=fault)


async def _facts(
    db: AsyncSession, client_id: uuid.UUID, projects: Sequence[Project]
) -> dict[uuid.UUID, list[tuple[Milestone, cp.MilestoneFacts]]]:
    """Each project's milestones in plan order, as the pure rules take them."""
    ids = [p.id for p in projects]
    if not ids:
        return {}
    milestones = list(
        await db.scalars(
            select(Milestone)
            .where(Milestone.project_id.in_(ids))
            .order_by(Milestone.position, Milestone.id)
        )
    )
    escrows = {
        e.milestone_id: e
        for e in await db.scalars(select(Escrow).where(Escrow.project_id.in_(ids)))
    }
    rounds: dict[uuid.UUID, list[MilestoneSubmission]] = defaultdict(list)
    for s in await db.scalars(
        select(MilestoneSubmission)
        .where(MilestoneSubmission.project_id.in_(ids))
        .order_by(MilestoneSubmission.round)
    ):
        rounds[s.milestone_id].append(s)
    cases: dict[uuid.UUID, list[Dispute]] = defaultdict(list)
    for d in await db.scalars(
        select(Dispute).where(
            Dispute.project_id.in_(ids),
            Dispute.milestone_id.is_not(None),
            Dispute.category.in_(HOLDING_DISPUTES),
        )
    ):
        if d.milestone_id is not None:
            cases[d.milestone_id].append(d)
    decisions = {  # the newest wins: an appeal's record replaces the first decision
        r.dispute_id: r
        for r in await db.scalars(
            select(DisputeDecision)
            .where(DisputeDecision.dispute_id.in_([d.id for ds in cases.values() for d in ds]))
            .order_by(DisputeDecision.created_at, DisputeDecision.id)
        )
    }
    out: dict[uuid.UUID, list[tuple[Milestone, cp.MilestoneFacts]]] = {i: [] for i in ids}
    by_id = {p.id: p for p in projects}
    kinds = {
        SubmissionDecision.APPROVED: cp.Decision.APPROVED,
        SubmissionDecision.CHANGES: cp.Decision.CHANGES,
    }
    for m in milestones:
        project, escrow = by_id[m.project_id], escrows.get(m.id)
        about = cases.get(m.id, [])
        out[m.project_id].append((m, cp.MilestoneFacts(
            milestone_id=str(m.id),
            funding_days=project.funding_days,
            review_days=project.review_days,
            ready_at=m.ready_at,
            funded_at=escrow.funded_at if escrow else None,
            cancelled_at=project.cancelled_at
            if project.status == ProjectStatus.CANCELLED else None,
            submissions=tuple(
                cp.SubmissionFacts(s.submitted_at, kinds.get(s.decision, cp.Decision.PENDING),
                                   s.decided_at, s.auto)
                for s in rounds.get(m.id, [])
            ),
            disputed=any(d.status in OPEN_DISPUTES for d in about)
            or (escrow is not None and escrow.status == EscrowStatus.FROZEN),
            outcome=_outcome(about, decisions, client_id),
        )))  # fmt: skip
    return out


async def records_of(
    db: AsyncSession, client_id: uuid.UUID, projects: Sequence[Project], now: datetime
) -> dict[uuid.UUID, list[tuple[Milestone, cp.Record]]]:
    """Every payment record of these projects, with its milestone."""
    facts = await _facts(db, client_id, projects)
    return {
        pid: [(m, r) for m, f in rows for r in cp.payment_records([f], now)]
        for pid, rows in facts.items()
    }


# --------------------------------------------------------------------------- the summary


@dataclass(frozen=True)
class _Reviews:
    average: Decimal | None  # 0–1
    weight: Decimal
    categories: dict[str, dict[str, Any]]
    yes: int
    answers: int


async def _reviews(db: AsyncSession, client_id: uuid.UUID) -> _Reviews:
    """The revealed reviews that count, by the weights of D231."""
    rows = [
        r
        for r in await db.scalars(
            select(Review)
            .join(Project, Project.id == Review.project_id)
            .where(
                Review.reviewee_id == client_id,
                Review.kind == ReviewKind.DEV_TO_CLIENT,
                Review.visibility == ReviewVisibility.VISIBLE,
                Project.status == ProjectStatus.COMPLETED,
            )
        )
        if r.weight > 0
    ]
    overall = weighted_mean([normalize(r.overall) for r in rows], [r.weight for r in rows])
    scored = [(client_scores(r.scores_version, r.scores), r.weight) for r in rows]
    categories: dict[str, dict[str, Any]] = {}
    if overall is not None:  # beside the four, so the count of reviews is stored with them
        categories[OVERALL] = {"average": str(stars(overall)), "n": len(rows)}
    for key in CLIENT_CATEGORIES:
        have = [(normalize(s[key]), w) for s, w in scored if key in s]
        mean = weighted_mean([v for v, _w in have], [w for _v, w in have])
        if mean is not None:
            categories[key] = {"average": str(stars(mean)), "n": len(have)}
    answers = [r.would_work_again for r in rows if r.would_work_again is not None]
    return _Reviews(
        average=overall.quantize(Q4) if overall is not None else None,
        weight=sum((r.weight for r in rows), ZERO).quantize(Q4),
        categories=categories, yes=sum(answers), answers=len(answers),
    )  # fmt: skip


async def _open_payment_disputes(db: AsyncSession, client_id: uuid.UUID) -> int:
    n = await db.scalar(
        select(func.count())
        .select_from(Dispute)
        .where(
            Dispute.status.in_(OPEN_DISPUTES),
            or_(Dispute.opened_by == client_id, Dispute.respondent_id == client_id),
            or_(
                Dispute.category.in_(PAYMENT_CATEGORIES),
                Dispute.origin == DisputeOrigin.CANCELLATION.value,
            ),
        )
    )
    return int(n or 0)


async def _dispute_rate(db: AsyncSession, client_id: uuid.UUID, milestones: int) -> Decimal | None:
    """D231's share of started milestones a developer disputed; an internal figure."""
    if milestones == 0:
        return None
    n = await db.scalar(
        select(func.count()).select_from(Dispute).join(Project, Project.id == Dispute.project_id)
        .where(Project.client_id == client_id, Dispute.milestone_id.is_not(None),
               Dispute.opened_by != client_id, Dispute.withdrawn_at.is_(None))
    )  # fmt: skip
    return min(Decimal(1), Decimal(n or 0) / milestones).quantize(Q4)


def wwa_percent(yes: int, answers: int, minimum: int) -> int | None:
    """Shown from `minimum` answers only: fewer would tell who said what (§25.3.4)."""
    return percent(yes, answers) if answers >= max(1, minimum) else None


def percent(part: int, whole: int) -> int:
    return int((Decimal(100 * part) / whole).quantize(Decimal(1), ROUND_HALF_UP))


REASONS = {
    "PROJECT_COMPLETED": "Project completed",
    "REVIEW_PUBLISHED": "Review published",
    "REVIEW_REMOVED": "Review removed after a decision",
    "FUNDED_LATE": "Milestone funded late",
    "RELEASED_LATE": "Payment released late",
    "PAID_ON_TIME": "Payment made on time",
    "DISPUTE_OPENED": "Dispute opened",
    "DISPUTE_RESOLVED": "Dispute resolved",
    "PLATFORM_AVERAGE": "Platform average updated",
    "RECALCULATED": "Records recalculated",
}


def why(old: dict[str, Any], new: dict[str, Any], late: list[cp.Record]) -> str:
    """Which template explains the change, from the two sets of values alone, so a run delayed
    by a retry still names the right cause. Never a person or a project."""
    order = (
        ("completed_projects", "PROJECT_COMPLETED", "RECALCULATED"),
        ("open_payment_disputes", "DISPUTE_OPENED", "DISPUTE_RESOLVED"),
        ("review_count", "REVIEW_PUBLISHED", "REVIEW_REMOVED"),
    )
    for key, up, down in order:
        if new[key] != old[key]:
            return up if new[key] > old[key] else down
    if new["pay_late"] > old["pay_late"] and late:
        last = max(late, key=lambda r: r.done_at or r.due_at)
        return "FUNDED_LATE" if last.kind is cp.RecordKind.FUNDING else "RELEASED_LATE"
    if new["pay_on_time"] > old["pay_on_time"]:
        return "PAID_ON_TIME"
    return "PLATFORM_AVERAGE" if new == old else "RECALCULATED"  # only the stars moved (D408)


def _shown(row: ClientReputation, settings: PlatformSettingsValues) -> tuple[Any, ...]:
    """The values a visitor can see change; stars as shown, to one decimal."""
    return (
        one_decimal(row.display_stars), row.completed_projects, row.pay_on_time, row.pay_late,
        row.open_payment_disputes,
        wwa_percent(row.wwa_yes, row.wwa_answers, settings.client.min_answers_for_wwa),
    )  # fmt: skip


def _raw(row: ClientReputation | None) -> dict[str, Any]:
    keys = ("completed_projects", "open_payment_disputes", "pay_late", "pay_on_time")
    values = {k: getattr(row, k) if row is not None else 0 for k in keys}
    return {**values, "review_count": review_count(row) if row is not None else 0}


NOTHING = (None, 0, 0, 0, 0, None)


async def refresh(
    db: AsyncSession, client_id: uuid.UUID, settings: PlatformSettingsValues, now: datetime
) -> ClientReputation:
    """Recompute one client in the caller's SYSTEM transaction (the caller commits)."""
    key = f"client_trust:{client_id}"
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))
    row = await db.scalar(
        select(ClientReputation)
        .where(ClientReputation.client_id == client_id)
        .execution_options(populate_existing=True)
    )
    before = _shown(row, settings) if row is not None else NOTHING
    old = _raw(row)

    projects = list(
        await db.scalars(
            select(Project)
            .where(Project.client_id == client_id, Project.status.in_(STARTED))
            .order_by(Project.created_at, Project.id)
        )
    )
    by_project = await records_of(db, client_id, projects, now)
    records = [r for rows in by_project.values() for _m, r in rows]
    c = cp.counts(records)
    rate = cp.reliability(c, settings.client.min_records_for_rate)
    reviews = await _reviews(db, client_id)
    running = [p.id for p in projects if p.status != ProjectStatus.CANCELLED]
    milestones = await db.scalar(
        select(func.count()).select_from(Milestone).where(Milestone.project_id.in_(running))
    )
    data: dict[str, Any] = {
        "avg_rating": reviews.average,
        "rating_weight": reviews.weight,
        "category_avgs": reviews.categories,
        "wwa_yes": reviews.yes,
        "wwa_answers": reviews.answers,
        "pay_on_time": c.on_time,
        "pay_late": c.late,
        "pay_pending": c.pending,
        "pay_disputed": c.disputed,
        "pay_resolved": c.resolved,
        "on_time_approval_rate": (Decimal(rate.numerator) / rate.denominator).quantize(Q4)
        if rate is not None
        else None,
        "dispute_rate": await _dispute_rate(db, client_id, int(milestones or 0)),
        "open_payment_disputes": await _open_payment_disputes(db, client_id),
        "completed_projects": sum(1 for p in projects if p.status == ProjectStatus.COMPLETED),
        "last_computed_at": now,
    }
    # The platform's mean without this client's old value: the new one is in `data`.
    others = (
        await db.execute(
            select(func.sum(ClientReputation.avg_rating), func.count(ClientReputation.avg_rating))
            .where(ClientReputation.client_id != client_id)
        )
    ).one()  # fmt: skip
    data["display_stars"] = _display(reviews, others[0], int(others[1]), settings)
    await db.execute(
        insert(ClientReputation)
        .values(client_id=client_id, **data)
        .on_conflict_do_update(index_elements=["client_id"], set_=data)
    )
    row = await db.scalar(
        select(ClientReputation)
        .where(ClientReputation.client_id == client_id)
        .execution_options(populate_existing=True)
    )
    if row is None:  # pragma: no cover - the upsert above wrote it
        raise RuntimeError("client reputation was not stored")
    after = _shown(row, settings)
    if after != before:
        late = [r for r in records if r.status is cp.RecordStatus.LATE]
        reason = why(old, _raw(row), late)
        db.add(
            ClientReputationHistory(
                client_id=client_id, at=now, display_stars=row.display_stars,
                completed_projects=row.completed_projects, pay_on_time=row.pay_on_time,
                pay_late=row.pay_late, open_payment_disputes=row.open_payment_disputes,
                wwa_percent=after[-1], reason_code=reason, reason_text=REASONS[reason],
            )
        )  # fmt: skip
        await db.flush()
    return row


def _display(
    reviews: _Reviews, others: Decimal | None, n: int, settings: PlatformSettingsValues
) -> Decimal | None:
    """D231's smoothed stars; none before the first counted review."""
    if reviews.average is None:
        return None
    mu = (Decimal(others or 0) + reviews.average) / (n + 1)
    smoothed = bayes_display([reviews.average], [reviews.weight], m=settings.trust.bayes_m, mu=mu)
    return stars(smoothed) if smoothed is not None else None


async def refresh_project(project_id: uuid.UUID, now: datetime) -> bool:
    """`client_trust.refresh`: the client of this project, in its own transaction."""
    async with _system() as db:
        client_id = await db.scalar(select(Project.client_id).where(Project.id == project_id))
        if client_id is None:
            return False
        _version, settings = await platform_settings.get_active(db)
        await refresh(db, client_id, settings, now)
        await db.commit()
    return True


async def refresh_all(now: datetime) -> int:
    """`client_trust.refresh_all` (nightly): one short transaction per client, so a waiting record
    turns late on its day and one failure can't undo the others."""
    async with _system() as db:
        _version, settings = await platform_settings.get_active(db)
        ids = list(
            await db.scalars(
                select(Project.client_id)
                .where(Project.status.in_(STARTED))
                .distinct()
                .order_by(Project.client_id)
            )
        )
    for client_id in ids:
        async with _system() as db:
            await refresh(db, client_id, settings, now)
            await db.commit()
    return len(ids)
