"""Voiding a scored coding session (D331): its evidence stops counting, its 30-day slot is released
and its developer is told. Always an admin's decision: by hand from the review screen, or by
confirming a CODE_SIMILARITY flag, which also pauses new sessions for 180 days."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.coding_rules import SIMILARITY_BLOCK_DAYS
from app.core.errors import NotFoundError
from app.core.notification_types import NotificationType
from app.models.coding import CodingAttempt
from app.models.profiles import Skill
from app.models.reviews import IntegrityFlag
from app.services.notifications import notify_users


@dataclass(frozen=True)
class Voided:
    attempt_id: uuid.UUID
    developer_id: uuid.UUID
    skill: str


def lifts_at(confirmed_at: datetime) -> datetime:
    """When a developer with a confirmed CODE_SIMILARITY flag may start a session again."""
    return confirmed_at + timedelta(days=SIMILARITY_BLOCK_DAYS)


async def void_in(
    db: AsyncSession, attempt_id: uuid.UUID, reason: str, *, admin_id: uuid.UUID, now: datetime
) -> Voided | None:
    """Void in the caller's admin or SYSTEM transaction. None when it already is, or when it was
    never judged: then there is nothing to take back."""
    a = await db.scalar(select(CodingAttempt).where(
        CodingAttempt.id == attempt_id, CodingAttempt.scored.is_(True))
        .execution_options(populate_existing=True))  # fmt: skip
    if a is None:
        raise NotFoundError
    if a.judged_at is None or a.voided_at is not None:
        return None
    developer, skill_id = (
        await db.execute(
            select(func.void_coding_attempt(attempt_id, cast(reason, Text), now).table_valued(
                "user_id", "skill_id"))
        )
    ).one()  # fmt: skip
    skill = await db.get_one(Skill, skill_id)
    await write_audit(
        db, action="coding_session.void", entity_type="coding_attempt", entity_id=attempt_id,
        actor_id=admin_id, actor_role="ADMIN", after={"reason_length": len(reason)},
    )  # fmt: skip
    return Voided(attempt_id, developer, skill.name)


async def for_flag(
    db: AsyncSession, flag: IntegrityFlag, *, admin_id: uuid.UUID, now: datetime
) -> Voided | None:
    """The session a CODE_SIMILARITY flag is about; None when its account is gone or it was voided
    by hand before."""
    attempt_id = uuid.UUID(str(flag.details["attempt_id"]))
    if await db.get(CodingAttempt, attempt_id) is None:
        return None
    return await void_in(db, attempt_id, flag.reason or "", admin_id=admin_id, now=now)


async def tell(v: Voided, *, blocked_until: datetime | None = None) -> None:
    """After the commit, like a voided role assessment."""
    then = (
        "You can take the assessment again now."
        if blocked_until is None
        else "Scored coding assessments are paused for your account until "
        f"{blocked_until:%d %b %Y}."
    )
    await notify_users(
        [v.developer_id],
        NotificationType.CODING_ASSESSMENT_VOIDED,
        title="Your coding assessment was voided",
        body=f"An admin voided your scored {v.skill} coding assessment, so its score no longer "
        f"counts. {then}",
        link=f"/dev/challenges/code/attempt/{v.attempt_id}",
    )
