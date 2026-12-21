"""Reviews: the window, the expected pairs, submission, blind reveal and completion (spec §7.7,
§8 Project and Review, §9.17, §10.2 Reviews, §14.11, §17 Phase 11; D224–D225, D241, D247, D250,
D254).

- **The window** opens in the transaction that moves the project to REVIEW_WINDOW (Phase 10's
  `payouts.finish_if_all_paid` calls `open_window`): `closes_at = opens_at + review.window_days`;
  the expected pairs are frozen from the client and the members ACTIVE at that moment (D250);
  participants are told (in-app).
- **Submitting:** a client or developer on the expected list, while the window is open
  (`opens_at ≤ now < closes_at`), once per pair (409 `REVIEW_EXISTS`); a pair off the list is a
  404, a kind that isn't the pair's a 422. The service checks, then writes as SYSTEM (D254).
- **Reveal and completion are one step** (D225): when the last expected review arrives, or when
  `lifecycle.expire` finds the window closed, every review becomes VISIBLE, the project, its team
  and its ACTIVE members become COMPLETED and their CONFIRMED reservations are RELEASED (§9.17),
  in one transaction under the project's lock (re-checked inside, so the last review and the
  expiry racing give one completion). After the commit the reputation update is queued.
- **Reading:** before the reveal a caller sees only their own reviews and the counts; nobody
  sees anyone else's hidden review, admins included (D225). After it, every participant sees
  every revealed review, with weight explanations that stay neutral about integrity flags (D229).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import review_labels, task_queue
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.notification_types import NotificationType
from app.core.review_types import client_scores
from app.db.context import DbContext
from app.db.session import open_session
from app.models.bidding import AvailabilityReservation, ReservationStatus
from app.models.formation import MemberStatus, Team, TeamMember, TeamStatus
from app.models.money import MilestoneSubmission
from app.models.projects import Milestone, Project, ProjectStatus
from app.models.reviews import (
    MilestoneRating,
    Review,
    ReviewContest,
    ReviewExpectation,
    ReviewKind,
    ReviewStatus,
    ReviewVisibility,
)
from app.schemas.reviews import (
    DevToClientReviewIn,
    PendingReview,
    ReviewIn,
    ReviewList,
    ReviewOut,
    ReviewStatusOut,
)
from app.schemas.tasks import PersonRef
from app.services import integrity, notifications, platform_settings, splits
from app.services.context import Ctx
from app.services.people import display_names
from app.services.review_responses import check_text
from app.services.workspace import team_of

Viewer = Literal["CLIENT", "MEMBER", "ADMIN"]
Cause = Literal["ALL_REVIEWS_IN", "WINDOW_CLOSED"]

# §8 Project, Phase 11's part: the only transition this module makes (D224).
TRANSITIONS: dict[tuple[ProjectStatus, ProjectStatus], str] = {
    (ProjectStatus.REVIEW_WINDOW, ProjectStatus.COMPLETED): "all expected reviews in, or the "
    "window closed",
}


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def reviews_link(project_id: uuid.UUID) -> str:
    return f"/w/{project_id}/reviews"


# --------------------------------------------------------------------------- the rules (D241)


def window_open(project: Project, now: datetime) -> bool:
    """Reviews may be written: REVIEW_WINDOW and `opens_at ≤ now < closes_at` (D224)."""
    return (
        project.status == ProjectStatus.REVIEW_WINDOW
        and project.review_window_opens_at is not None
        and project.review_window_closes_at is not None
        and project.review_window_opens_at <= now < project.review_window_closes_at
    )


def can_review(project: Project, now: datetime, *, expected: bool, submitted: bool) -> bool:
    """The caller may write this review now (the same rule `submit` enforces)."""
    return expected and not submitted and window_open(project, now)


def contest_deadline(project: Project, contest_days: int) -> datetime | None:
    """`review.contest_days` after the reveal (D226); None before it."""
    if project.reviews_revealed_at is None:
        return None
    return project.reviews_revealed_at + timedelta(days=contest_days)


def can_contest(
    project: Project,
    review: Review,
    *,
    viewer_id: uuid.UUID,
    now: datetime,
    contest_days: int,
    contested: bool,
) -> bool:
    """The reviewee may contest a revealed, counting review once, before the deadline (D226)."""
    deadline = contest_deadline(project, contest_days)
    return (
        review.reviewee_id == viewer_id
        and review.visibility is ReviewVisibility.VISIBLE
        and review.status is ReviewStatus.ACTIVE
        and not contested
        and deadline is not None
        and now < deadline
    )


def expected_pairs(
    client_id: uuid.UUID, member_ids: Iterable[uuid.UUID]
) -> list[tuple[uuid.UUID, uuid.UUID, ReviewKind]]:
    """Who reviews whom (D224): the client each developer, each developer each teammate and the
    client; never oneself. Stable order (reviewer, reviewee)."""
    members = sorted(set(member_ids), key=str)
    pairs: list[tuple[uuid.UUID, uuid.UUID, ReviewKind]] = []
    for dev in members:
        pairs.append((client_id, dev, ReviewKind.CLIENT_TO_DEV))
        pairs.append((dev, client_id, ReviewKind.DEV_TO_CLIENT))
        pairs.extend((dev, mate, ReviewKind.DEV_TO_DEV) for mate in members if mate != dev)
    return sorted(pairs, key=lambda p: (str(p[0]), str(p[1])))


# --------------------------------------------------------------------------- shared lookups


async def _members(db: AsyncSession, team: Team | None, statuses: tuple[MemberStatus, ...]
                   ) -> list[TeamMember]:  # fmt: skip
    if team is None:
        return []
    rows = await db.scalars(
        select(TeamMember)
        .where(TeamMember.team_id == team.id, TeamMember.status.in_(statuses))
        .order_by(TeamMember.id)
    )
    return list(rows.all())


async def viewer_of(db: AsyncSession, project: Project, ctx: Ctx) -> Viewer:
    """The caller's place: the client, a member (ACTIVE or COMPLETED; not one who left), or an
    admin; 404 for everyone else (§14.5)."""
    if project.client_id == ctx.uid:
        return "CLIENT"
    if ctx.principal.is_admin:
        return "ADMIN"
    team = await team_of(db, project.id)
    member = None
    if team is not None:
        member = await db.scalar(
            select(TeamMember.id).where(
                TeamMember.team_id == team.id,
                TeamMember.developer_id == ctx.uid,
                TeamMember.status.in_((MemberStatus.ACTIVE, MemberStatus.COMPLETED)),
            )
        )
    if member is None:
        raise NotFoundError
    return "MEMBER"


async def counts(db: AsyncSession, project_id: uuid.UUID) -> tuple[int, int]:
    """One function for "N of M submitted" (D241): (submitted, expected)."""
    submitted = await db.scalar(
        select(func.count()).select_from(Review).where(Review.project_id == project_id)
    )
    expected = await db.scalar(
        select(func.count())
        .select_from(ReviewExpectation)
        .where(ReviewExpectation.project_id == project_id)
    )
    return int(submitted or 0), int(expected or 0)


# --------------------------------------------------------------------------- milestone ratings


async def record_milestone_rating(
    db: AsyncSession, project: Project, team: Team, milestone: Milestone, sub: MilestoneSubmission
) -> None:
    """The decided submission's rating as an internal slot (D227), in the approval's SYSTEM
    transaction: the client, the milestone's split members at approval (D187) and the time.
    Once per submission (the unique key makes a repeat a no-op)."""
    if sub.rating is None or sub.decided_at is None:
        return
    exists = await db.scalar(
        select(MilestoneRating.id).where(MilestoneRating.submission_id == sub.id)
    )
    if exists is not None:
        return
    members = await splits.split_members(db, team, milestone)
    developer_ids = sorted({m.developer_id for m in members}, key=str)
    if not developer_ids:
        return
    db.add(
        MilestoneRating(
            submission_id=sub.id, project_id=project.id, milestone_id=milestone.id,
            client_id=project.client_id, developer_ids=developer_ids, rating=sub.rating,
            at=sub.decided_at,
        )
    )  # fmt: skip
    await db.flush()


# --------------------------------------------------------------------------- the window


async def open_window(
    db: AsyncSession, project: Project, *, now: datetime, actor: uuid.UUID | None
) -> bool:
    """Open the review window in the caller's SYSTEM transaction, under the project's lock
    (D224, D250). Idempotent: a window opens once."""
    if project.status != ProjectStatus.REVIEW_WINDOW or project.review_window_opens_at is not None:
        return False
    _version, settings = await platform_settings.get_active(db)
    team = await team_of(db, project.id)
    members = await _members(db, team, (MemberStatus.ACTIVE,))
    pairs = expected_pairs(project.client_id, [m.developer_id for m in members])
    for reviewer, reviewee, kind in pairs:
        db.add(ReviewExpectation(project_id=project.id, reviewer_id=reviewer,
                                 reviewee_id=reviewee, kind=kind))  # fmt: skip
    project.review_window_opens_at = now
    project.review_window_closes_at = now + timedelta(days=settings.review.window_days)
    await db.flush()
    await write_audit(
        db, action="reviews.window_open", entity_type="project", entity_id=project.id,
        actor_id=actor, actor_role="SYSTEM",
        after={"closes_at": project.review_window_closes_at.isoformat(),
               "expected": len(pairs)},
    )  # fmt: skip
    participants = [project.client_id, *(m.developer_id for m in members)]
    for uid in dict.fromkeys(participants):
        await notifications.notify(
            db, uid, NotificationType.REVIEW_WINDOW_OPENED,
            title="Time to review your project",
            body=f"“{project.title}” is finished. Reviews stay hidden until everyone has "
                 f"reviewed or the window closes in {settings.review.window_days} days.",
            link=reviews_link(project.id), at=now,
        )  # fmt: skip
    return True


async def release_team(
    db: AsyncSession, project: Project, team_status: TeamStatus
) -> tuple[list[TeamMember], int]:
    """Release a finished project's team (completion, or a cancellation once its last dispute is
    decided, D276): ACTIVE members COMPLETED, the team `team_status`, their CONFIRMED
    reservations RELEASED. Returns the members and the number of reservations released."""
    team = await team_of(db, project.id)
    members = await _members(db, team, (MemberStatus.ACTIVE,))
    if team is not None and team.status in (TeamStatus.ACTIVE, TeamStatus.PENDING):
        team.status = team_status
    for member in members:
        member.status = MemberStatus.COMPLETED
    developer_ids = [m.developer_id for m in members]
    released = 0
    if developer_ids:
        result = await db.execute(
            update(AvailabilityReservation)
            .where(
                AvailabilityReservation.project_id == project.id,
                AvailabilityReservation.developer_id.in_(developer_ids),
                AvailabilityReservation.status == ReservationStatus.CONFIRMED,
            )
            .values(status=ReservationStatus.RELEASED)
        )
        released = int(getattr(result, "rowcount", 0) or 0)
    await db.flush()
    return members, released


async def complete(
    db: AsyncSession, project: Project, *, now: datetime, actor: uuid.UUID | None, cause: Cause
) -> bool:
    """Reveal every review and complete the project, its team and members, releasing their
    reservations (D224, D225, §9.17), in the caller's SYSTEM transaction under the project's
    lock. Idempotent: only a REVIEW_WINDOW project completes."""
    if (project.status, ProjectStatus.COMPLETED) not in TRANSITIONS:
        return False
    await db.execute(
        update(Review)
        .where(Review.project_id == project.id, Review.visibility == ReviewVisibility.HIDDEN)
        .values(visibility=ReviewVisibility.VISIBLE)
    )
    project.status = ProjectStatus.COMPLETED
    project.completed_at = now
    project.reviews_revealed_at = now
    project.version += 1
    members, released = await release_team(db, project, TeamStatus.COMPLETED)
    developer_ids = [m.developer_id for m in members]
    submitted, expected = await counts(db, project.id)
    await write_audit(
        db, action="project.complete", entity_type="project", entity_id=project.id,
        actor_id=actor, actor_role="SYSTEM",
        after={"status": "COMPLETED", "cause": cause, "submitted": submitted,
               "expected": expected, "members_completed": len(members),
               "reservations_released": released},
    )  # fmt: skip
    for uid in dict.fromkeys([project.client_id, *developer_ids]):
        await notifications.notify(
            db, uid, NotificationType.REVIEWS_REVEALED,
            title="Reviews revealed",
            body=f"“{project.title}” is complete. Every review is now visible.",
            link=reviews_link(project.id), at=now,
        )  # fmt: skip
    return True


def after_completion(project_id: uuid.UUID) -> None:
    """After the completing transaction commits: queue the project's reputation update
    (§11 `reputation.update_project`, D232)."""
    task_queue.enqueue("reputation.update_project", str(project_id))


async def expire_windows(now: datetime) -> int:
    """`lifecycle.expire` (D224): complete every REVIEW_WINDOW project whose window has closed,
    one transaction each, re-checked under the project's lock."""
    async with _system() as db:
        due = list(
            await db.scalars(
                select(Project.id)
                .where(
                    Project.status == ProjectStatus.REVIEW_WINDOW,
                    Project.review_window_closes_at <= now,
                )
                .order_by(Project.review_window_closes_at, Project.id)
            )
        )
    done = 0
    for project_id in due:
        async with _system() as db:
            project = await db.scalar(
                select(Project).where(Project.id == project_id).with_for_update()
            )
            if (
                project is None
                or project.review_window_closes_at is None
                or project.review_window_closes_at > now
            ):
                continue
            completed = await complete(db, project, now=now, actor=None, cause="WINDOW_CLOSED")
            await db.commit()
        if completed:
            after_completion(project_id)
            done += 1
    return done


# --------------------------------------------------------------------------- submitting


async def submit(ctx: Ctx, project_id: uuid.UUID, body: ReviewIn) -> ReviewOut:
    """Write one review (D224); the last expected one reveals everything and completes the
    project in the same transaction (D225)."""
    authorize(ctx.principal, "review.write")
    async with _system() as db:
        project = await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
        if project is None:
            raise NotFoundError
        expectation = await db.scalar(
            select(ReviewExpectation).where(
                ReviewExpectation.project_id == project_id,
                ReviewExpectation.reviewer_id == ctx.uid,
                ReviewExpectation.reviewee_id == body.reviewee_id,
            )
        )
        if expectation is None:
            raise NotFoundError
        if expectation.kind.value != body.kind:
            raise DomainError(
                "This review's kind doesn't match who you are reviewing.",
                code=ErrorCode.VALIDATION_ERROR,
            )
        if not window_open(project, ctx.now):
            raise InvalidStateTransition(
                project.status.value, [], "Reviews for this project are closed."
            )
        existing = await db.scalar(
            select(Review.id).where(
                Review.project_id == project_id,
                Review.reviewer_id == ctx.uid,
                Review.reviewee_id == body.reviewee_id,
            )
        )
        if existing is not None:
            raise DomainError(code=ErrorCode.REVIEW_EXISTS)
        check_text(body.comment, "comment")
        review = Review(
            project_id=project_id,
            reviewer_id=ctx.uid,
            reviewee_id=body.reviewee_id,
            kind=expectation.kind,
            scores=body.scores.model_dump(),
            overall=body.overall,
            comment=body.comment or None,
            scores_version=2 if isinstance(body, DevToClientReviewIn) else 1,
            would_work_again=body.would_work_again
            if isinstance(body, DevToClientReviewIn)
            else None,
            created_at=ctx.now,
        )
        db.add(review)
        try:
            await db.flush()
        except IntegrityError as exc:  # a double submit racing past the check
            raise DomainError(code=ErrorCode.REVIEW_EXISTS) from exc
        await write_audit(
            db, action="review.submit", entity_type="review", entity_id=review.id,
            actor_id=ctx.uid, actor_role=ctx.principal.role,
            after={"project_id": str(project_id), "kind": expectation.kind.value},
        )  # fmt: skip
        submitted, expected = await counts(db, project_id)
        completed = False
        if submitted >= expected:
            completed = await complete(
                db, project, now=ctx.now, actor=ctx.uid, cause="ALL_REVIEWS_IN"
            )
        _version, settings = await platform_settings.get_active(db)
        names = await display_names(db, [ctx.uid, body.reviewee_id])
        out = _out(review, project, names, viewer_id=ctx.uid, now=ctx.now,
                   contest_days=settings.review.contest_days, contest=None)  # fmt: skip
        await db.commit()
    await integrity.mark_dirty(ctx.now)  # D230: scan after a burst of reviews
    if completed:
        after_completion(project_id)
    return out


# --------------------------------------------------------------------------- reading


def _person(uid: uuid.UUID, names: dict[uuid.UUID, str]) -> PersonRef:
    return PersonRef(id=uid, name=names.get(uid, "Former member"))


def _out(
    review: Review,
    project: Project,
    names: dict[uuid.UUID, str],
    *,
    viewer_id: uuid.UUID,
    now: datetime,
    contest_days: int,
    contest: ReviewContest | None,
) -> ReviewOut:
    revealed = review.visibility is ReviewVisibility.VISIBLE
    weighed = revealed and project.status == ProjectStatus.COMPLETED
    return ReviewOut(
        id=review.id,
        project_id=review.project_id,
        kind=review.kind,
        reviewer=_person(review.reviewer_id, names),
        reviewee=_person(review.reviewee_id, names),
        scores=client_scores(review.scores_version, review.scores)
        if review.kind is ReviewKind.DEV_TO_CLIENT
        else dict(review.scores),
        overall=review.overall,
        comment=None if review.comment_hidden else review.comment,
        comment_hidden_reason=review.comment_hidden_reason if review.comment_hidden else None,
        visibility=review.visibility,
        status=review.status,
        submitted_at=review.created_at,
        weight=review.weight if weighed else None,
        weight_reasons=review_labels.participant_reasons(list(review.flags), review.status)
        if weighed
        else [],
        mine=review.reviewer_id == viewer_id,
        about_me=review.reviewee_id == viewer_id,
        can_contest=can_contest(project, review, viewer_id=viewer_id, now=now,
                                contest_days=contest_days, contested=contest is not None),
        contest_deadline=contest_deadline(project, contest_days)
        if review.reviewee_id == viewer_id and revealed
        else None,
        contest_status=contest.status if contest is not None and (
            viewer_id in (review.reviewee_id, review.reviewer_id)) else None,
    )  # fmt: skip


async def _load(ctx: Ctx, project_id: uuid.UUID, db: AsyncSession) -> tuple[Project, Viewer]:
    project = await db.get(Project, project_id)
    if project is None or project.status not in (
        ProjectStatus.REVIEW_WINDOW,
        ProjectStatus.COMPLETED,
    ):
        # Before the window there is nothing to show; the page's tab isn't offered (D249).
        if project is not None:
            await viewer_of(db, project, ctx)
            raise InvalidStateTransition(
                project.status.value, [], "Reviews open when every milestone is paid."
            )
        raise NotFoundError
    return project, await viewer_of(db, project, ctx)


async def status(ctx: Ctx, project_id: uuid.UUID) -> ReviewStatusOut:
    """`GET /projects/{id}/reviews/pending` (D247)."""
    authorize(ctx.principal, "review.read")
    async with _system() as db:
        project, _viewer_role = await _load(ctx, project_id, db)
        submitted, expected = await counts(db, project_id)
        mine = list(
            await db.scalars(
                select(ReviewExpectation).where(
                    ReviewExpectation.project_id == project_id,
                    ReviewExpectation.reviewer_id == ctx.uid,
                )
            )
        )
        done = set(
            await db.scalars(
                select(Review.reviewee_id).where(
                    Review.project_id == project_id, Review.reviewer_id == ctx.uid
                )
            )
        )
        names = await display_names(db, [e.reviewee_id for e in mine])
        pending = sorted(
            (
                PendingReview(
                    reviewee=_person(e.reviewee_id, names),
                    kind=e.kind,
                    categories=list(review_labels.CATEGORIES[e.kind]),
                    can_review=can_review(project, ctx.now, expected=True, submitted=False),
                )
                for e in mine
                if e.reviewee_id not in done
            ),
            key=lambda p: (p.reviewee.name.casefold(), str(p.reviewee.id)),
        )
        return ReviewStatusOut(
            project_id=project.id,
            project_status=project.status.value,
            opens_at=project.review_window_opens_at,
            closes_at=project.review_window_closes_at,
            revealed=project.reviews_revealed_at is not None,
            revealed_at=project.reviews_revealed_at,
            submitted_count=submitted,
            expected_count=expected,
            pending=pending,
            my_submitted_count=len(done),
            my_expected_count=len(mine),
        )


async def list_reviews(ctx: Ctx, project_id: uuid.UUID) -> ReviewList:
    """`GET /projects/{id}/reviews` (D225): the caller's own reviews before the reveal; every
    revealed review after it. Reviewee name, then id (D241)."""
    authorize(ctx.principal, "review.read")
    async with _system() as db:
        project, _viewer_role = await _load(ctx, project_id, db)
        revealed = project.reviews_revealed_at is not None
        query = select(Review).where(Review.project_id == project_id)
        if revealed:
            query = query.where(Review.visibility == ReviewVisibility.VISIBLE)
        else:
            query = query.where(Review.reviewer_id == ctx.uid)
        rows = list(await db.scalars(query))
        contests = {
            c.review_id: c
            for c in await db.scalars(
                select(ReviewContest).where(ReviewContest.review_id.in_([r.id for r in rows]))
            )
        }
        names = await display_names(db, [u for r in rows for u in (r.reviewer_id, r.reviewee_id)])
        _version, settings = await platform_settings.get_active(db)
        items = [
            _out(r, project, names, viewer_id=ctx.uid, now=ctx.now,
                 contest_days=settings.review.contest_days, contest=contests.get(r.id))
            for r in rows
        ]  # fmt: skip
        items.sort(key=lambda o: (o.reviewee.name.casefold(), str(o.reviewee.id),
                                  o.reviewer.name.casefold(), str(o.id)))  # fmt: skip
        return ReviewList(revealed=revealed, items=items)


__all__ = [
    "TRANSITIONS",
    "after_completion",
    "can_contest",
    "can_review",
    "complete",
    "contest_deadline",
    "counts",
    "expected_pairs",
    "expire_windows",
    "list_reviews",
    "open_window",
    "record_milestone_rating",
    "status",
    "submit",
    "window_open",
]
