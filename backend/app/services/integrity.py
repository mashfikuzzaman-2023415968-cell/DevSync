"""Integrity flags and reviewer trust (spec §9.14–9.15, §7.7; D229, D230, D246, D251, D256).

- **Flags are explanations, not verdicts** (D230): each names its rule, its subjects and the
  evidence; an OPEN flag for the same rule and subjects is refreshed, never duplicated (D251);
  admins are told once per new flag. Only Phase 12's admin confirms or dismisses one.
- **Reviewer trust** (§9.14) from real inputs: account age, completed projects, verified
  (D246), the share of the reviewer's earlier reviews not marked INCONSISTENT (1 for a first
  review), × 0 for a confirmed colluder, × 0.5 with an open flag. Stored with its components in
  `reviewer_trust`, refreshed by `integrity.scan` and before each reputation update.

Everything here runs in the caller's SYSTEM session.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.trust import Reviewer, TrustParams, reviewer_trust
from app.core.notification_types import NotificationType
from app.models.formation import MemberStatus, TeamMember
from app.models.identity import User, UserRole, UserStatus
from app.models.profiles import Certificate, DeveloperProfile, VerificationStatus
from app.models.projects import Project, ProjectStatus
from app.models.reviews import FlagRule, FlagStatus, IntegrityFlag, Review, ReviewerTrust
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import notifications

Q4 = Decimal("0.0001")
# Rules whose confirmation marks the accounts as colluders (trust × 0, §9.14).
COLLUSION_RULES = frozenset({FlagRule.R1, FlagRule.R2, FlagRule.R3, FlagRule.R4,
                             FlagRule.SELF_DEALING})  # fmt: skip


def subject_key(ids: Iterable[uuid.UUID]) -> str:
    """The flag's identity beside its rule (D251): the sorted subject ids."""
    return "|".join(sorted(str(i) for i in set(ids)))


async def upsert_flag(
    db: AsyncSession,
    rule: FlagRule,
    subject_type: str,
    subject_ids: Sequence[uuid.UUID],
    details: dict[str, Any],
    *,
    now: datetime,
) -> tuple[uuid.UUID, bool]:
    """Raise a flag, or refresh the OPEN one for the same rule and subjects (D251). Returns
    (flag id, created); admins are told only about a new flag."""
    ids = sorted(set(subject_ids), key=str)
    key = subject_key(ids)
    existing = await db.scalar(
        select(IntegrityFlag).where(
            IntegrityFlag.rule == rule,
            IntegrityFlag.subject_key == key,
            IntegrityFlag.status == FlagStatus.OPEN,
        )
    )
    if existing is not None:
        existing.details = details
        existing.last_seen_at = now
        await db.flush()
        return existing.id, False
    flag = IntegrityFlag(rule=rule, subject_type=subject_type, subject_ids=ids, subject_key=key,
                         details=details, last_seen_at=now)  # fmt: skip
    db.add(flag)
    await db.flush()
    admins = await db.scalars(
        select(User.id).where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
    )
    for admin in admins.all():
        await notifications.notify(
            db, admin, NotificationType.INTEGRITY_FLAG,
            title="New integrity flag to review",
            body="A pattern worth a look was found. It changes nothing until you decide.",
            link="/admin/flags", at=now,
        )  # fmt: skip
    return flag.id, True


@dataclass(frozen=True)
class FlagState:
    """Who and what is under an OPEN flag, and who is a confirmed colluder."""

    open_users: frozenset[uuid.UUID]
    open_reviews: frozenset[uuid.UUID]
    colluders: frozenset[uuid.UUID]


async def flag_state(db: AsyncSession) -> FlagState:
    rows = await db.execute(
        select(IntegrityFlag.rule, IntegrityFlag.subject_type, IntegrityFlag.subject_ids,
               IntegrityFlag.status)
        .where(IntegrityFlag.status.in_((FlagStatus.OPEN, FlagStatus.CONFIRMED)))
    )  # fmt: skip
    open_users: set[uuid.UUID] = set()
    open_reviews: set[uuid.UUID] = set()
    colluders: set[uuid.UUID] = set()
    for rule, subject_type, subjects, status in rows.all():
        if status is FlagStatus.OPEN:
            (open_reviews if subject_type == "REVIEW" else open_users).update(
                subjects if subject_type in ("REVIEW", "USER") else ()
            )
        elif rule in COLLUSION_RULES and subject_type == "USER":
            colluders.update(subjects)
    return FlagState(frozenset(open_users), frozenset(open_reviews), frozenset(colluders))


def trust_params(settings: PlatformSettingsValues) -> TrustParams:
    t = settings.trust
    return TrustParams(
        age_weight=t.age_weight, age_full_days=t.age_full_days,
        completed_weight=t.completed_weight, completed_full=t.completed_full,
        verified_weight=t.verified_weight, consistency_weight=t.consistency_weight,
        min_trust=t.min_trust, open_flag_factor=t.open_flag_factor,
    )  # fmt: skip


async def _verified(db: AsyncSession, user: User) -> bool:
    """D246: phone and email verified, and a complete profile or a verified certificate (a
    developer) or a verified payment method (a client)."""
    if user.phone_verified_at is None or user.email_verified_at is None:
        return False
    if user.role == UserRole.CLIENT:
        return user.payment_verified_at is not None
    profile = await db.scalar(select(DeveloperProfile).where(DeveloperProfile.user_id == user.id))
    if profile is not None and (profile.headline or profile.bio):
        return True
    cert = await db.scalar(
        select(Certificate.id)
        .where(Certificate.user_id == user.id, Certificate.status == VerificationStatus.VERIFIED)
        .limit(1)
    )
    return cert is not None


async def _completed(db: AsyncSession, user: User) -> int:
    if user.role == UserRole.CLIENT:
        n = await db.scalar(
            select(func.count())
            .select_from(Project)
            .where(Project.client_id == user.id, Project.status == ProjectStatus.COMPLETED)
        )
    else:
        n = await db.scalar(
            select(func.count())
            .select_from(TeamMember)
            .where(TeamMember.developer_id == user.id, TeamMember.status == MemberStatus.COMPLETED)
        )
    return int(n or 0)


async def _consistency_history(db: AsyncSession, user_id: uuid.UUID) -> Decimal:
    """The share of the reviewer's reviews not marked INCONSISTENT; 1 with none yet."""
    rows = list(await db.scalars(select(Review.flags).where(Review.reviewer_id == user_id)))
    if not rows:
        return Decimal(1)
    kept = sum(1 for flags in rows if "INCONSISTENT" not in (flags or []))
    return (Decimal(kept) / Decimal(len(rows))).quantize(Q4)


async def refresh_trust(
    db: AsyncSession,
    user_ids: Iterable[uuid.UUID],
    settings: PlatformSettingsValues,
    *,
    now: datetime,
    state: FlagState | None = None,
) -> dict[uuid.UUID, Decimal]:
    """Compute and store each user's §9.14 trust; returns {user: trust}."""
    flags = state or await flag_state(db)
    params = trust_params(settings)
    out: dict[uuid.UUID, Decimal] = {}
    for uid in sorted(set(user_ids), key=str):
        user = await db.get(User, uid)
        if user is None:
            continue
        reviewer = Reviewer(
            age_days=max(0, (now - user.created_at).days),
            completed=await _completed(db, user),
            verified=await _verified(db, user),
            consistency_history=await _consistency_history(db, uid),
            confirmed_colluder=uid in flags.colluders,
            open_flag=uid in flags.open_users,
        )
        value = reviewer_trust(reviewer, params).quantize(Q4)
        components = {
            "age_days": reviewer.age_days, "completed": reviewer.completed,
            "verified": reviewer.verified,
            "consistency_history": str(reviewer.consistency_history),
            "confirmed_colluder": reviewer.confirmed_colluder, "open_flag": reviewer.open_flag,
        }  # fmt: skip
        await db.execute(
            insert(ReviewerTrust)
            .values(user_id=uid, value=value, components=components, computed_at=now)
            .on_conflict_do_update(
                index_elements=["user_id"],
                set_={"value": value, "components": components, "computed_at": now},
            )
        )
        out[uid] = value
    return out
