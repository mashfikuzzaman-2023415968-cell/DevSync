"""A client's public record (§25.3.2–25.3.6, §13.5 screens 11 and 56; D231, D240, D376, D408).

Read by any signed-in user. Everything about a client comes from the stored summary
(`client_trust.refresh`), so the project card, the filter, the bid sheet and the profile show
the same numbers. No amounts, no per-review "would work again", and nothing that says who opened
a dispute. "New client" until the first completed project.
"""

from __future__ import annotations

import base64
import binascii
import uuid
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.weeks import dhaka_date
from app.core import cache
from app.core.authz import authorize
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.fair_work_types import ResponseStatus
from app.core.redis import get_cache_redis
from app.core.review_types import CLIENT_CATEGORIES, client_scores
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import ClientReputationHistory, ReviewResponse
from app.models.identity import User, UserRole
from app.models.profiles import ClientProfile
from app.models.projects import Project, ProjectStatus
from app.models.reviews import (
    ClientReputation,
    Review,
    ReviewKind,
    ReviewStatus,
    ReviewVisibility,
)
from app.schemas.client_trust import (
    CategoryAverage,
    ClientRecordOut,
    ClientReviewOut,
    ClientTrust,
    ClientTrustHistory,
    PaymentCounts,
    PaymentRecordOut,
    ProjectPayments,
    ReviewResponseOut,
    TrustChange,
    TrustPoint,
)
from app.schemas.common import Page
from app.schemas.platform_settings import PlatformSettingsValues
from app.schemas.reviews import ClientReputationOut
from app.schemas.tasks import PersonRef
from app.services import client_trust, platform_settings, review_responses
from app.services.context import Ctx
from app.services.people import display_names

CLIENT_PROFILE_TTL = 300
MONTHS = 12
CHANGES = 20
FORMER = "Former member"


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


# --------------------------------------------------------------------------- the compact block


def trust_of(
    client_id: uuid.UUID, row: ClientReputation | None, settings: PlatformSettingsValues
) -> ClientTrust:
    """The one mapping from the stored row to what is shown."""
    if row is None:
        row = ClientReputation(
            client_id=client_id, category_avgs={}, completed_projects=0, wwa_yes=0, wwa_answers=0,
            pay_on_time=0, pay_late=0, pay_pending=0, pay_disputed=0, pay_resolved=0,
            open_payment_disputes=0,
        )  # fmt: skip
    new = row.completed_projects == 0
    counted = row.pay_on_time + row.pay_late
    minimum = settings.client.min_answers_for_wwa
    return ClientTrust(
        client_id=client_id,
        new_client=new,
        stars=None if new else row.display_stars,
        review_count=client_trust.review_count(row),
        completed_projects=row.completed_projects,
        payments=PaymentCounts(on_time=row.pay_on_time, late=row.pay_late,
                               pending=row.pay_pending, disputed=row.pay_disputed,
                               resolved=row.pay_resolved),
        payment_reliability_percent=client_trust.percent(row.pay_on_time, counted)
        if counted >= settings.client.min_records_for_rate else None,
        open_payment_disputes=row.open_payment_disputes,
        would_work_again_percent=client_trust.wwa_percent(row.wwa_yes, row.wwa_answers, minimum),
        would_work_again_answers=row.wwa_answers,
    )  # fmt: skip


async def _row(db: AsyncSession, client_id: uuid.UUID) -> ClientReputation | None:
    row: ClientReputation | None = await db.scalar(
        select(ClientReputation).where(ClientReputation.client_id == client_id)
    )
    return row


async def trust(db: AsyncSession, client_id: uuid.UUID) -> ClientTrust:
    """One client's block; the caller has admitted the reader."""
    _version, settings = await platform_settings.get_active(db)
    return trust_of(client_id, await _row(db, client_id), settings)


async def summary(db: AsyncSession, client_id: uuid.UUID) -> ClientReputationOut:
    """Phase 11's short form (D240), from the same stored row."""
    t = await trust(db, client_id)
    row = await _row(db, client_id)
    known = row is not None and not t.new_client
    return ClientReputationOut(
        client_id=client_id, new_client=t.new_client, rating_display=t.stars,
        completed_projects=t.completed_projects,
        on_time_approval_rate=row.on_time_approval_rate if known and row else None,
        dispute_rate=row.dispute_rate if known and row else None,
    )  # fmt: skip


async def _client(db: AsyncSession, client_id: uuid.UUID) -> User:
    user = await db.get(User, client_id)
    if user is None or user.role != UserRole.CLIENT or user.deleted_at is not None:
        raise NotFoundError
    return user


async def read(ctx: Ctx, client_id: uuid.UUID) -> ClientReputationOut:
    """`GET /clients/{id}/reputation` (D240): any signed-in user; 404 for a non-client."""
    authorize(ctx.principal, "client_reputation.read")
    async with _system() as db:
        await _client(db, client_id)
        return await summary(db, client_id)


# --------------------------------------------------------------------------- the profile


async def profile(ctx: Ctx, client_id: uuid.UUID) -> ClientRecordOut:
    """`GET /clients/{id}/profile` (screen 56)."""
    authorize(ctx.principal, "client_reputation.read")
    async with _system() as db:
        user = await _client(db, client_id)  # live on every request: 404 for a non-client

        async def load() -> str:
            organisation = await db.scalar(
                select(ClientProfile.organization).where(ClientProfile.user_id == client_id)
            )
            row = await _row(db, client_id)
            block = await trust(db, client_id)
            averages = row.category_avgs if row is not None else {}
            return ClientRecordOut(
                **block.model_dump(),
                name=(organisation or "").strip() or user.display_name,
                member_since=user.created_at,
                categories={
                    k: CategoryAverage(**averages[k]) for k in CLIENT_CATEGORIES if k in averages
                },
                updated_at=row.last_computed_at if row is not None else None,
                is_you=False,
            ).model_dump_json()

        # The same for every signed-in caller apart from `is_you`, added below (D454).
        text = await cache.cached(
            get_cache_redis(), name="client_public", scope="client-public",
            parts=(str(client_id),), ttl_seconds=CLIENT_PROFILE_TTL, loader=load,
        )  # fmt: skip
    out = ClientRecordOut.model_validate_json(text)
    out.is_you = client_id == ctx.uid
    return out


# --------------------------------------------------------------------------- paging


def _cursor(at: datetime, row_id: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(f"{at.isoformat()}|{row_id}".encode()).decode()


def _parse(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        at, row_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        when = datetime.fromisoformat(at)
        if when.tzinfo is None:
            raise ValueError("no time zone")
        return when, uuid.UUID(row_id)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise DomainError(
            "That page cursor is invalid.", code=ErrorCode.VALIDATION_ERROR,
            fields={"cursor": "invalid"},
        ) from exc  # fmt: skip


def _older(stmt: Any, at: Any, row_id: Any, cursor: str | None, limit: int) -> Any:
    """Newest first, one row more than asked, after the cursor's row."""
    if cursor is not None:
        when, last = _parse(cursor)
        stmt = stmt.where((at < when) | ((at == when) & (row_id < last)))
    return stmt.order_by(at.desc(), row_id.desc()).limit(limit + 1)


# --------------------------------------------------------------------------- written reviews


def response_out(row: ReviewResponse) -> ReviewResponseOut:
    hidden = row.status == ResponseStatus.HIDDEN_BY_ADMIN.value
    return ReviewResponseOut(
        id=row.id, body=None if hidden else row.body,
        hidden_reason=row.hidden_reason if hidden else None, created_at=row.created_at,
    )  # fmt: skip


async def reviews(
    ctx: Ctx, client_id: uuid.UUID, cursor: str | None, limit: int
) -> Page[ClientReviewOut]:
    """Every revealed review that wasn't removed, newest first, with the client's answer."""
    authorize(ctx.principal, "client_reputation.read")
    async with _system() as db:
        await _client(db, client_id)
        rows = (
            await db.execute(
                _older(
                    select(Review, Project)
                    .join(Project, Project.id == Review.project_id)
                    .where(
                        Review.reviewee_id == client_id,
                        Review.kind == ReviewKind.DEV_TO_CLIENT,
                        Review.visibility == ReviewVisibility.VISIBLE,
                        Review.status != ReviewStatus.INVALIDATED,
                    ),
                    Review.created_at, Review.id, cursor, limit,
                )
            )
        ).tuples().all()  # fmt: skip
        page = rows[:limit]
        answers = {
            a.review_id: a
            for a in await db.scalars(
                select(ReviewResponse).where(ReviewResponse.review_id.in_([r.id for r, _p in page]))
            )
        }
        names = await display_names(db, [r.reviewer_id for r, _p in page])
        _version, settings = await platform_settings.get_active(db)
        items = [
            ClientReviewOut(
                id=r.id,
                reviewer=PersonRef(id=r.reviewer_id, name=names.get(r.reviewer_id, FORMER)),
                project_title=p.title,
                submitted_at=r.created_at,
                overall=r.overall,
                scores=client_scores(r.scores_version, r.scores),
                comment=None if r.comment_hidden else r.comment,
                hidden_reason=r.comment_hidden_reason if r.comment_hidden else None,
                being_checked=r.status is ReviewStatus.CONTESTED,
                response=response_out(answers[r.id]) if r.id in answers else None,
                can_respond=review_responses.may_respond(
                    r, p, uid=ctx.uid, now=ctx.now, days=settings.review.response_days,
                    answered=r.id in answers,
                ),
            )
            for r, p in page
        ]  # fmt: skip
        more = len(rows) > limit
        return Page[ClientReviewOut](
            items=items, next_cursor=_cursor(page[-1][0].created_at, page[-1][0].id)
            if more else None,
        )  # fmt: skip


# --------------------------------------------------------------------------- payment records


async def payment_records(
    ctx: Ctx, client_id: uuid.UUID, cursor: str | None, limit: int
) -> Page[ProjectPayments]:
    """The records behind the counts, for completed projects only: what a running project's
    milestones are called stays with its team."""
    authorize(ctx.principal, "client_reputation.read")
    async with _system() as db:
        await _client(db, client_id)
        rows = list(
            await db.scalars(
                _older(
                    select(Project).where(
                        Project.client_id == client_id,
                        Project.status == ProjectStatus.COMPLETED,
                        Project.completed_at.is_not(None),
                    ),
                    Project.completed_at, Project.id, cursor, limit,
                )
            )
        )  # fmt: skip
        page = rows[:limit]
        found = await client_trust.records_of(db, client_id, page, ctx.now)
        items = [
            ProjectPayments(
                project_id=p.id, project_title=p.title, completed_at=p.completed_at,
                records=[
                    PaymentRecordOut(milestone_name=m.name, kind=r.kind.value,
                                     status=r.status.value, note=r.note.value if r.note else None,
                                     due_at=r.due_at, done_at=r.done_at)
                    for m, r in found.get(p.id, [])
                ],
            )
            for p in page
        ]  # fmt: skip
        last = page[-1] if len(rows) > limit else None
        return Page[ProjectPayments](
            items=items,
            next_cursor=_cursor(cast(datetime, last.completed_at), last.id) if last else None,
        )


# --------------------------------------------------------------------------- history


def last_months(today: date, n: int = MONTHS) -> list[date]:
    """The first days of the last `n` months, oldest first, this month included."""
    index = today.year * 12 + today.month - 1
    return [date((index - i) // 12, (index - i) % 12 + 1, 1) for i in reversed(range(n))]


def monthly(
    rows: Iterable[ClientReputationHistory], months: list[date]
) -> list[ClientReputationHistory | None]:
    """The last row at or before each month's end (Asia/Dhaka); None before the first row."""
    ordered = sorted(rows, key=lambda r: (r.at, str(r.id)))
    out: list[ClientReputationHistory | None] = []
    for m in months:
        until = [r for r in ordered if dhaka_date(r.at).replace(day=1) <= m]
        out.append(until[-1] if until else None)
    return out


async def history(ctx: Ctx, client_id: uuid.UUID) -> ClientTrustHistory:
    """`GET /clients/{id}/reputation/history`: the last 12 months."""
    authorize(ctx.principal, "client_reputation.read")
    model = ClientReputationHistory
    months = last_months(dhaka_date(ctx.now))
    async with _system() as db:
        await _client(db, client_id)
        # The last row of each month is all the chart needs, however often values changed.
        month = func.date_trunc("month", func.timezone("Asia/Dhaka", model.at))
        rows = list(
            await db.scalars(
                select(model)
                .where(model.client_id == client_id)
                .distinct(month)
                .order_by(month, model.at.desc(), model.id.desc())
            )
        )
        recent = list(
            await db.scalars(
                select(model)
                .where(model.client_id == client_id)
                .order_by(model.at.desc(), model.id.desc())
                .limit(CHANGES)
            )
        )
        points = [
            TrustPoint(
                month=m, stars=r.display_stars, completed_projects=r.completed_projects,
                on_time=r.pay_on_time, late=r.pay_late,
                open_payment_disputes=r.open_payment_disputes,
                would_work_again_percent=r.wwa_percent,
            )
            for m, r in zip(months, monthly(rows, months), strict=True)
            if r is not None
        ]  # fmt: skip
        return ClientTrustHistory(
            points=points, changes=[TrustChange(at=r.at, reason=r.reason_text) for r in recent]
        )
