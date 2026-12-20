"""Contests and the review decisions Phase 12's admin makes (spec §8 Review, §9.14 rule 6,
§10.2 `POST /reviews/{id}/contest`, §12; D226, D234, D235).

- **The reviewee contests** a revealed, counting review about them, once, within
  `review.contest_days` of the reveal, with a reason (20–2000) and up to 10 pieces of this
  project's evidence. The review becomes CONTESTED and weighs 0 until decided (rule 6); the
  project's reputation update re-runs at once (after the commit), so it drops out.
- **Who is told:** the reviewer and the admins (D226's narrower reading of §12). The reviewer
  sees that it was contested, never the evidence.
- **Phase 12's decisions** (no routes here, D235): `decide_contest` (UPHELD → the review is
  INVALIDATED; REJECTED → it counts again) and `invalidate_review` ("remove review"). Each is
  audited, re-runs the project's update after its commit and never touches the ledger.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import task_queue
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.logging import get_logger
from app.core.notification_types import NotificationType
from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User, UserRole, UserStatus
from app.models.projects import Project
from app.models.reviews import ContestStatus, Review, ReviewContest, ReviewStatus
from app.schemas.reviews import ContestIn, ContestOut
from app.services import notifications, platform_settings, reviews, submissions
from app.services.context import Ctx

log = get_logger(__name__)
EVER = datetime(2000, 1, 1, tzinfo=UTC)

# §8 Review, the part after the reveal.
TRANSITIONS: dict[tuple[ReviewStatus, ReviewStatus], str] = {
    (ReviewStatus.ACTIVE, ReviewStatus.CONTESTED): "the reviewee contests (D226)",
    (ReviewStatus.CONTESTED, ReviewStatus.ACTIVE): "an admin rejects the contest (Phase 12)",
    (ReviewStatus.CONTESTED, ReviewStatus.INVALIDATED): "an admin upholds the contest (Phase 12)",
    (ReviewStatus.ACTIVE, ReviewStatus.INVALIDATED): "an admin removes the review (Phase 12)",
}
MIN_REASON = 20


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _move(review: Review, to: ReviewStatus) -> None:
    if (review.status, to) not in TRANSITIONS:
        raise InvalidStateTransition(review.status.value, [], "This review can't change that way.")
    review.status = to


def _out(c: ReviewContest) -> ContestOut:
    return ContestOut(id=c.id, review_id=c.review_id, status=c.status, reason=c.reason,
                      evidence_ids=list(c.evidence_ids), created_at=c.created_at)  # fmt: skip


async def _admins(db: AsyncSession) -> list[uuid.UUID]:
    rows = await db.scalars(
        select(User.id).where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
        .order_by(User.id)
    )  # fmt: skip
    return list(rows.all())


async def contest(ctx: Ctx, review_id: uuid.UUID, body: ContestIn) -> ContestOut:
    """`POST /reviews/{id}/contest` (D226)."""
    authorize(ctx.principal, "review.contest")
    async with _system() as db:
        out, project_id = await file_contest(
            db, review_id, opener_id=ctx.uid, actor_role=ctx.principal.role,
            reason=body.reason, evidence_ids=body.evidence_ids, now=ctx.now,
        )  # fmt: skip
        await db.commit()
    queue_admin_notice(out.id)  # after the commit, so a request never waits on admins (D263)
    reviews.after_completion(project_id)  # re-run the update: the review drops out (D232)
    return out


async def file_contest(
    db: AsyncSession,
    review_id: uuid.UUID,
    *,
    opener_id: uuid.UUID,
    actor_role: str,
    reason: str,
    evidence_ids: list[uuid.UUID],
    now: datetime,
) -> tuple[ContestOut, uuid.UUID]:
    """The contest itself, in the caller's SYSTEM transaction (Phase 12's UNFAIR_REVIEW dispute
    files one with its claim, D269). The caller commits, then queues the admin notice and
    `reviews.after_completion(project_id)`. Returns the contest and its project's id."""
    review = await db.scalar(select(Review).where(Review.id == review_id).with_for_update())
    if review is None or review.reviewee_id != opener_id:
        raise NotFoundError  # only the reviewee may know it exists (§14.5)
    project = await db.get(Project, review.project_id)
    if project is None:
        raise NotFoundError
    existing = await db.scalar(select(ReviewContest.id).where(ReviewContest.review_id == review_id))
    if existing is not None:
        raise DomainError(code=ErrorCode.CONTEST_EXISTS)
    _version, settings = await platform_settings.get_active(db)
    if not reviews.can_contest(project, review, viewer_id=opener_id, now=now,
                               contest_days=settings.review.contest_days,
                               contested=False):  # fmt: skip
        raise InvalidStateTransition(
            review.status.value, [],
            f"Reviews can be contested for {settings.review.contest_days} days after they "
            "are revealed.",
        )  # fmt: skip
    await submissions.check_evidence(db, project.id, evidence_ids)
    row = ReviewContest(review_id=review.id, project_id=project.id, opened_by=opener_id,
                        reason=reason, evidence_ids=evidence_ids, created_at=now)  # fmt: skip
    db.add(row)
    _move(review, ReviewStatus.CONTESTED)
    try:
        await db.flush()
    except IntegrityError as exc:  # a double click racing past the check
        raise DomainError(code=ErrorCode.CONTEST_EXISTS) from exc
    await write_audit(
        db, action="review.contest", entity_type="review", entity_id=review.id,
        actor_id=opener_id, actor_role=actor_role,
        after={"contest_id": str(row.id), "evidence": len(evidence_ids)},
    )  # fmt: skip
    await notifications.notify(
        db, review.reviewer_id, NotificationType.REVIEW_CONTESTED,
        title="A review you wrote was contested",
        body=f"An admin will look at it. Until then it doesn't count. (“{project.title}”)",
        link=reviews.reviews_link(project.id), at=now,
    )  # fmt: skip
    return _out(row), project.id


def admin_contest_link(contest_id: uuid.UUID) -> str:
    return f"/admin/contests/{contest_id}"


async def tell_admins_of_contest(contest_id: uuid.UUID) -> int:
    """The `review.contest_admins` job (D263): every active admin in-app, once per contest (a
    retried job finds the earlier row). Runs after the contest committed, like Phase 10's
    dispute notice (D214)."""
    async with open_session(DbContext.system(), job=True) as db:
        title = await db.scalar(
            select(Project.title)
            .join(ReviewContest, ReviewContest.project_id == Project.id)
            .where(ReviewContest.id == contest_id)
        )
        if title is None:
            return 0
        told = 0
        for admin in await _admins(db):
            told += await notifications.notify_once(
                db, admin, NotificationType.REVIEW_CONTESTED,
                title="A review was contested",
                body=f"A review on “{title}” is waiting for a decision.",
                link=admin_contest_link(contest_id), since=EVER,
            )  # fmt: skip
        await db.commit()
    return told


def queue_admin_notice(contest_id: uuid.UUID) -> None:
    """Queue `review.contest_admins`. Failing to queue loses only the admins' in-app notice:
    the contest stands (Phase 12 lists open contests)."""
    try:
        task_queue.enqueue("review.contest_admins", str(contest_id))
    except Exception:
        log.warning("contest_admin_notice_not_queued", contest_id=str(contest_id))


# --------------------------------------------------------------------------- Phase 12 (D235)


async def decide_contest(
    review_id: uuid.UUID, outcome: ContestStatus, reason: str, admin_id: uuid.UUID, now: datetime
) -> ReviewStatus:
    """An admin decides a contest: UPHELD removes the review (INVALIDATED), REJECTED restores
    it (ACTIVE). Phase 12 adds the route and step-up; this is the whole effect."""
    async with _system() as db:
        to, project_id = await decide_contest_in(
            db, review_id, outcome, reason, actor_id=admin_id, actor_role="ADMIN", now=now
        )
        await db.commit()
    reviews.after_completion(project_id)
    return to


def _check_reason(reason: str) -> None:
    if len(reason.strip()) < MIN_REASON:
        raise DomainError("Give a reason of at least 20 characters.",
                          code=ErrorCode.VALIDATION_ERROR)  # fmt: skip


async def decide_contest_in(
    db: AsyncSession,
    review_id: uuid.UUID,
    outcome: ContestStatus,
    reason: str,
    *,
    actor_id: uuid.UUID,
    actor_role: str,
    now: datetime,
) -> tuple[ReviewStatus, uuid.UUID]:
    """`decide_contest` in the caller's SYSTEM transaction (locks review → contest, D268's order).
    The actor is the admin, or the reviewee whose withdrawn dispute filed it (D269). The caller
    commits, then runs `reviews.after_completion(project_id)`."""
    if outcome is ContestStatus.OPEN:
        raise DomainError("Choose upheld or rejected.", code=ErrorCode.VALIDATION_ERROR)
    _check_reason(reason)
    review = await db.scalar(select(Review).where(Review.id == review_id).with_for_update())
    row = await db.scalar(
        select(ReviewContest).where(ReviewContest.review_id == review_id).with_for_update()
    )
    if review is None or row is None:
        raise NotFoundError
    if row.status is not ContestStatus.OPEN:
        raise InvalidStateTransition(row.status.value, [], "This contest was already decided.")
    to = ReviewStatus.INVALIDATED if outcome is ContestStatus.UPHELD else ReviewStatus.ACTIVE
    _move(review, to)
    row.status, row.decided_by, row.decision_reason, row.decided_at = (
        outcome, actor_id, reason.strip(), now,
    )  # fmt: skip
    await db.flush()
    await write_audit(
        db, action="review.contest_decide", entity_type="review", entity_id=review.id,
        actor_id=actor_id, actor_role=actor_role,
        after={"outcome": outcome.value, "status": to.value},
    )  # fmt: skip
    return to, review.project_id


async def invalidate_review(
    review_id: uuid.UUID, reason: str, admin_id: uuid.UUID, now: datetime
) -> None:
    """Phase 12's "remove review" outcome: the review stops counting (INVALIDATED), audited,
    and the project's reputation update re-runs. An open contest of it is upheld with it."""
    async with _system() as db:
        project_id = await invalidate_review_in(
            db, review_id, reason, actor_id=admin_id, actor_role="ADMIN", now=now
        )
        await db.commit()
    if project_id is not None:
        reviews.after_completion(project_id)


async def invalidate_review_in(
    db: AsyncSession,
    review_id: uuid.UUID,
    reason: str,
    *,
    actor_id: uuid.UUID,
    actor_role: str,
    now: datetime,
) -> uuid.UUID | None:
    """`invalidate_review` in the caller's SYSTEM transaction (locks review → contest). Returns
    the project's id for the after-commit re-run, or None when it was already invalidated."""
    _check_reason(reason)
    review = await db.scalar(select(Review).where(Review.id == review_id).with_for_update())
    if review is None:
        raise NotFoundError
    if review.status is ReviewStatus.INVALIDATED:
        return None
    _move(review, ReviewStatus.INVALIDATED)
    row = await db.scalar(
        select(ReviewContest)
        .where(ReviewContest.review_id == review_id, ReviewContest.status == ContestStatus.OPEN)
        .with_for_update()
    )
    if row is not None:
        row.status, row.decided_by, row.decision_reason, row.decided_at = (
            ContestStatus.UPHELD, actor_id, reason.strip(), now,
        )  # fmt: skip
    await db.flush()
    await write_audit(
        db, action="review.invalidate", entity_type="review", entity_id=review.id,
        actor_id=actor_id, actor_role=actor_role, after={"status": "INVALIDATED"},
    )  # fmt: skip
    return review.project_id
