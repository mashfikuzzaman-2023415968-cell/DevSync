"""A client's public rating (spec §7.7 `client_reputation`, §13.5 screen 11; D231, D240).

Read by any signed-in user (`GET /clients/{id}/reputation`): only safe fields. The stored
average is 0–1; the screen shows stars, smoothed for display only (§9.14 rule 7, `trust.bayes_m`
pseudo-ratings at the platform's mean client rating, 0.5 when there is none yet). "New client"
until the first completed project. The values are computed by `reputation.update_project`
(`reputation_update.client_reputation`).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.review_rules import bayes_display
from app.core.authz import authorize
from app.core.errors import NotFoundError
from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User, UserRole
from app.models.reviews import ClientReputation
from app.schemas.reviews import ClientReputationOut
from app.services import platform_settings
from app.services.context import Ctx

STARS = Decimal(4)
NEUTRAL = Decimal("0.5")


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def stars(normalised: Decimal) -> Decimal:
    """0–1 back to the 1–5 star scale, to 2 places."""
    return (Decimal(1) + normalised * STARS).quantize(Decimal("0.01"))


async def summary(db: AsyncSession, client_id: uuid.UUID) -> ClientReputationOut:
    """The one function for a client's rating (D199, D241): the route and project details use
    it. The caller has already admitted the reader."""
    row = await db.scalar(select(ClientReputation).where(ClientReputation.client_id == client_id))
    if row is None or row.completed_projects == 0:
        return ClientReputationOut(client_id=client_id, new_client=True, rating_display=None,
                                   completed_projects=0, on_time_approval_rate=None,
                                   dispute_rate=None)  # fmt: skip
    _version, settings = await platform_settings.get_active(db)
    mu = await db.scalar(
        select(func.avg(ClientReputation.avg_rating)).where(
            ClientReputation.avg_rating.is_not(None)
        )
    )
    display = None
    if row.avg_rating is not None:
        smoothed = bayes_display([row.avg_rating], [row.rating_weight], m=settings.trust.bayes_m,
                                 mu=Decimal(mu) if mu is not None else NEUTRAL)  # fmt: skip
        display = stars(smoothed) if smoothed is not None else None
    return ClientReputationOut(
        client_id=client_id, new_client=False, rating_display=display,
        completed_projects=row.completed_projects,
        on_time_approval_rate=row.on_time_approval_rate, dispute_rate=row.dispute_rate,
    )  # fmt: skip


async def read(ctx: Ctx, client_id: uuid.UUID) -> ClientReputationOut:
    """`GET /clients/{id}/reputation` (D240): any signed-in user; 404 for a non-client."""
    authorize(ctx.principal, "client_reputation.read")
    async with _system() as db:
        user = await db.get(User, client_id)
        if user is None or user.role != UserRole.CLIENT:
            raise NotFoundError
        return await summary(db, client_id)
