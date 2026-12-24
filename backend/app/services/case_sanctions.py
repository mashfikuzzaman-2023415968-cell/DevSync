"""Sanctions inside a dispute's decision and its appeal (spec §25.6.3 stage 4–5, §25.7; D384, D386).

They apply at once and are appealed with the decision. A ban acts as a suspension until the case
ends, then becomes final. A protective measure lasts until the decision, which replaces it."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fair_work_types import AppealResult, SanctionKind, SanctionSource, SanctionStatus
from app.models.fair_work import UserSanction
from app.models.money import Dispute
from app.schemas.dispute_process import AppealDecisionIn
from app.schemas.platform_settings import PlatformSettingsValues
from app.schemas.sanctions import DecisionSanctionIn
from app.services import sanctions

PROTECTION_OVER = "The case was decided, so the measure that protected people meanwhile has ended."


async def apply(
    db: AsyncSession, d: Dispute, items: list[DecisionSanctionIn], *, admin_id: uuid.UUID,
    now: datetime, settings: PlatformSettingsValues, appealable: bool,
) -> list[dict[str, Any]]:  # fmt: skip
    """Issue the decision's sanctions; returns them as its record keeps them. `appealable` is
    False when no appeal can follow this decision."""
    from app.services.dispute_decisions import policy_sections  # noqa: PLC0415 - it calls this

    if not items:
        return []
    await sanctions.check_target(db, admin_id, [i.user_id for i in items], {i.kind for i in items})
    known = set(await policy_sections(db, d))
    if not {s for i in items for s in i.policy_sections} <= known:
        raise sanctions.bad("sanctions", "Name sections of the policy that applies to this case.")
    record = []
    for item in sorted(items, key=lambda i: str(i.user_id)):  # one lock order
        user = await sanctions.lock_user(db, item.user_id)
        row = await sanctions.issue(
            db, user, item, source=SanctionSource.DISPUTE, source_id=d.id, admin_id=admin_id,
            now=now, settings=settings, appealable=appealable,
        )  # fmt: skip
        record.append({
            "id": str(row.id), "user_id": str(user.id), "kind": row.kind.value,
            "scopes": row.scopes, "ends_at": row.ends_at.isoformat() if row.ends_at else None,
        })  # fmt: skip
    return record


async def _of_case(
    db: AsyncSession, dispute_id: uuid.UUID, *, protective: bool
) -> list[UserSanction]:
    return list(
        await db.scalars(
            select(UserSanction)
            .where(UserSanction.source == SanctionSource.DISPUTE.value,
                   UserSanction.source_id == dispute_id,
                   UserSanction.protective.is_(protective),
                   UserSanction.status == SanctionStatus.ACTIVE)
            .order_by(UserSanction.user_id, UserSanction.id)
        )
    )  # fmt: skip


async def _end(
    db: AsyncSession, rows: list[UserSanction], to: SanctionStatus, *, admin_id: uuid.UUID,
    reason: str, now: datetime,
) -> list[str]:  # fmt: skip
    ended = []
    for found in rows:
        user = await sanctions.lock_user(db, found.user_id)
        row = await db.scalar(
            select(UserSanction).where(UserSanction.id == found.id).with_for_update()
            .execution_options(populate_existing=True)
        )  # fmt: skip
        if row is not None and row.status is SanctionStatus.ACTIVE:
            await sanctions.close_appeal(db, row, admin_id, reason, now)
            await sanctions.end(db, user, row, to, now=now, actor_id=admin_id, reason=reason)
            ended.append(str(row.id))
    return ended


async def end_protection(
    db: AsyncSession, dispute_id: uuid.UUID, admin_id: uuid.UUID, now: datetime
) -> None:
    rows = await _of_case(db, dispute_id, protective=True)
    await _end(db, rows, SanctionStatus.LIFTED, admin_id=admin_id, reason=PROTECTION_OVER,
               now=now)  # fmt: skip


async def overturn(
    db: AsyncSession, dispute_id: uuid.UUID, body: AppealDecisionIn, admin_id: uuid.UUID,
    now: datetime, *, keep: Collection[str],
) -> list[str]:  # fmt: skip
    """What the appeal ends of the first decision's sanctions; `keep` names the new ones."""
    rows = [r for r in await _of_case(db, dispute_id, protective=False) if str(r.id) not in keep]
    if body.result is AppealResult.CONFIRMED:
        return []
    if body.result is AppealResult.MODIFIED:
        if not set(body.overturn_sanctions) <= {r.id for r in rows}:
            raise sanctions.bad("overturn_sanctions", "Name active sanctions of this decision.")
        rows = [r for r in rows if r.id in body.overturn_sanctions]
    return await _end(db, rows, SanctionStatus.OVERTURNED, admin_id=admin_id,
                      reason=body.summary.strip(), now=now)  # fmt: skip


async def finalise(db: AsyncSession, dispute_id: uuid.UUID, now: datetime) -> None:
    """The case is over: its bans can't be appealed any more."""
    for found in await _of_case(db, dispute_id, protective=False):
        if found.kind is SanctionKind.BAN:
            user = await sanctions.lock_user(db, found.user_id)
            await sanctions.finalise(db, user, found, now)
