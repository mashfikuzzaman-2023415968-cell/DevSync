"""A client's one public answer to a review about them (§25.3.5, D377): within 30 days of the
reveal, plain text, never changed afterwards. It can't hide or remove the review."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core import content_checks
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.notification_types import NotificationType
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import ReviewResponse
from app.models.projects import Project
from app.models.reviews import Review, ReviewKind, ReviewStatus, ReviewVisibility
from app.schemas.client_trust import ReviewResponseIn, ReviewResponseOut
from app.services import platform_settings
from app.services.context import Ctx
from app.services.notifications import notify


def check_text(text: str | None, field: str) -> None:
    """Refuse credentials and private information, naming the kind and never the value."""
    problems = content_checks.find_problems(text or "")
    if problems:
        said = content_checks.message(problems)
        raise DomainError(said, code=ErrorCode.CONTENT_REJECTED, fields={field: said})


def may_respond(
    review: Review, project: Project, *, uid: uuid.UUID, now: datetime, days: int, answered: bool
) -> bool:
    """The rule both the button and the write use."""
    return (
        review.reviewee_id == uid
        and review.kind is ReviewKind.DEV_TO_CLIENT
        and review.visibility is ReviewVisibility.VISIBLE
        and review.status is not ReviewStatus.INVALIDATED
        and not answered
        and project.reviews_revealed_at is not None
        and now <= project.reviews_revealed_at + timedelta(days=days)
    )


async def respond(ctx: Ctx, review_id: uuid.UUID, body: ReviewResponseIn) -> ReviewResponseOut:
    authorize(ctx.principal, "review.respond")
    async with open_session(DbContext.system(), job=True) as db:
        found = (
            await db.execute(
                select(Review, Project)
                .join(Project, Project.id == Review.project_id)
                .where(
                    Review.id == review_id,
                    Review.reviewee_id == ctx.uid,
                    Review.kind == ReviewKind.DEV_TO_CLIENT,
                    Review.visibility == ReviewVisibility.VISIBLE,
                )
                .with_for_update(of=Review)
            )
        ).one_or_none()
        if found is None:  # someone else's review, or a hidden one, isn't admitted to exist
            raise NotFoundError
        review, project = found
        answered = await db.scalar(
            select(ReviewResponse.id).where(ReviewResponse.review_id == review_id)
        )
        if answered is not None:
            raise InvalidStateTransition("ANSWERED", [], "You already responded to this review.")
        _version, settings = await platform_settings.get_active(db)
        days = settings.review.response_days
        if not may_respond(review, project, uid=ctx.uid, now=ctx.now, days=days, answered=False):
            raise InvalidStateTransition(
                review.status.value, [],
                f"A review can be answered for {days} days after it is revealed.",
            )  # fmt: skip
        check_text(body.body, "body")
        row = ReviewResponse(
            review_id=review.id, author_id=ctx.uid, body=body.body, created_at=ctx.now
        )
        db.add(row)
        try:
            await db.flush()
        except IntegrityError as exc:  # two sends at once
            raise InvalidStateTransition(
                "ANSWERED", [], "You already responded to this review."
            ) from exc
        await write_audit(
            db, action="review.respond", entity_type="review_response", entity_id=row.id,
            actor_id=ctx.uid, actor_role=ctx.principal.role, after={"review_id": str(review.id)},
        )  # fmt: skip
        await notify(
            db, review.reviewer_id, NotificationType.REVIEW_RESPONSE,
            title="The client responded to your review",
            body=f"The client of “{project.title}” responded to your review.",
            link=f"/clients/{ctx.uid}", at=ctx.now,
        )  # fmt: skip
        out = ReviewResponseOut(
            id=row.id, body=row.body, hidden_reason=None, created_at=row.created_at
        )
        await db.commit()
    return out
