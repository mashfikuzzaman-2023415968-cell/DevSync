"""Sanctions: issuing, lifting, ending and finalising them (spec §25.7; D386, D387, D410).

One service writes every sanction, whatever it came from (a decision, a report, an integrity flag or
an admin directly), so each has the same record, effect, notice and end:

- a warning is a record the person can read; a restriction stops the writes of its scopes;
- a suspension or a ban sets the account to SUSPENDED and ends its sessions. The person can still
  sign in to restricted mode (`core/restricted.py`);
- a ban needs a senior admin, acts as a suspension while it can be appealed, and is FINAL after.

The caller holds the transaction and has checked who may act; `lock_user` and `check_target` are the
rules that hold for every source. Notices never say who decided or who reported.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.clock import display_time
from app.core.config import get_settings
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.fair_work_labels import SANCTION_LABELS, SCOPE_LABELS
from app.core.fair_work_types import (
    AppealResult,
    AppealStatus,
    BannedKind,
    PolicyKind,
    SanctionKind,
    SanctionScope,
    SanctionSource,
    SanctionStatus,
)
from app.core.legal_text import LEGAL_BOUNDARY
from app.core.notification_types import NotificationType
from app.core.redis import get_redis
from app.core.security import derive_key, hmac_sha256
from app.core.sessions import SessionPolicy, SessionStore
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import Appeal, BannedIdentity, UserSanction
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.identity import Notification, User, UserRole, UserStatus
from app.models.policies import PolicyDocument
from app.models.projects import Project, ProjectStatus
from app.schemas.platform_settings import PlatformSettingsValues
from app.schemas.sanctions import REASON_MIN, SanctionIn
from app.services import policies
from app.services.context import Ctx
from app.services.notifications import EmailSpec, notify

LOCKS_ACCOUNT = (SanctionKind.SUSPENSION, SanctionKind.BAN)
IN_FORCE = (SanctionStatus.ACTIVE, SanctionStatus.FINAL)
PAGE = "/sanctions"
BANNED_KEY = "banned-identity:v1"
ENDING_NOTICE = timedelta(hours=24)
BATCH = 200


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def link(sanction_id: uuid.UUID) -> str:
    return f"{PAGE}?sanction={sanction_id}"


def bad(name: str, message: str) -> DomainError:
    return DomainError(message, code=ErrorCode.VALIDATION_ERROR, fields={name: message})


# --------------------------------------------------------------------------- who may be sanctioned


async def lock_admins(db: AsyncSession) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    """The active admins and the senior ones, locked in one order: two actions at once can't leave
    the platform without either."""
    rows = (
        await db.execute(
            select(User.id, User.admin_senior)
            .where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
            .order_by(User.id)
            .with_for_update()
        )
    ).all()
    return [r.id for r in rows], [r.id for r in rows if r.admin_senior]


async def is_senior(db: AsyncSession, admin_id: uuid.UUID) -> bool:
    return bool(await db.scalar(select(User.admin_senior).where(User.id == admin_id)))


async def lock_user(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.scalar(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )  # fmt: skip
    if user is None:
        raise NotFoundError
    return user


async def check_target(
    db: AsyncSession, admin_id: uuid.UUID, user_ids: Iterable[uuid.UUID], kinds: set[SanctionKind]
) -> None:
    """Refuse before anything is written: yourself, a ban by an admin who isn't senior, and taking
    out the last admin or the last senior admin. Takes the admins' lock."""
    ids = set(user_ids)
    if admin_id in ids:
        raise ForbiddenError("You can't sanction your own account.")
    admins, seniors = await lock_admins(db)
    if SanctionKind.BAN in kinds and admin_id not in seniors:
        raise ForbiddenError("Only a senior admin can ban someone.")
    if kinds & set(LOCKS_ACCOUNT):
        if ids & set(admins) and not set(admins) - ids:
            raise ForbiddenError("This would leave no active admin. Add another admin first.",
                                 code=ErrorCode.LAST_ADMIN)  # fmt: skip
        if ids & set(seniors) and not set(seniors) - ids:
            raise ForbiddenError("This would leave no senior admin. Make another one first.",
                                 code=ErrorCode.LAST_ADMIN)  # fmt: skip


async def current_sections(db: AsyncSession, now: datetime) -> dict[str, str]:
    """The rights policy's sections in force now, id → heading."""
    doc = await db.scalar(
        select(PolicyDocument)
        .where(PolicyDocument.kind == PolicyKind.RIGHTS_POLICY, policies.in_force(now))
        .order_by(PolicyDocument.version.desc())
        .limit(1)
    )
    return {str(s["id"]): str(s["heading"]) for s in (doc.sections if doc is not None else [])}


async def check_sections(db: AsyncSession, sections: Iterable[str], now: datetime) -> None:
    if not set(sections) <= set(await current_sections(db, now)):
        raise bad("policy_sections", "Name sections of the current rights policy.")


# --------------------------------------------------------------------------- issuing


async def issue(
    db: AsyncSession, user: User, body: SanctionIn, *, source: SanctionSource,
    source_id: uuid.UUID | None, admin_id: uuid.UUID, now: datetime,
    settings: PlatformSettingsValues, protective: bool = False, appealable: bool = True,
) -> UserSanction:  # fmt: skip
    """Write the sanction, apply it and tell the person. `user` is locked by the caller, after
    `check_target`. `appealable` is False for one that comes after an appeal: a milder replacement,
    an appeal's own result, or the final decision of a returned case."""
    if user.status not in (UserStatus.ACTIVE, UserStatus.SUSPENDED):
        raise InvalidStateTransition(user.status.value, [], "This account can't be sanctioned.")
    if body.days is not None and body.days > settings.sanction.max_days:
        raise bad("days", f"The longest is {settings.sanction.max_days} days.")
    row = UserSanction(
        id=uuid.uuid4(), user_id=user.id, kind=body.kind,
        scopes=[s.value for s in dict.fromkeys(body.scopes)], starts_at=now,
        ends_at=now + timedelta(days=body.days) if body.days is not None else None,
        reason=body.reason.strip(), policy_sections=list(dict.fromkeys(body.policy_sections)),
        factors=body.factors.model_dump(), source=source.value, source_id=source_id,
        protective=protective, decided_by=admin_id, status=SanctionStatus.ACTIVE, created_at=now,
    )  # fmt: skip
    db.add(row)
    await db.flush()
    revoked = await _lock_account(db, user, now) if body.kind in LOCKS_ACCOUNT else 0
    await write_audit(
        db, action="user.sanction", entity_type="user", entity_id=user.id, actor_id=admin_id,
        actor_role="ADMIN",
        after={"sanction_id": str(row.id), "kind": row.kind.value, "scopes": row.scopes,
               "ends_at": row.ends_at.isoformat() if row.ends_at else None, "source": row.source,
               "protective": protective, "status": user.status.value,
               "sessions_revoked": revoked},
    )  # fmt: skip
    await _tell(
        db, user, NotificationType.SANCTION_ISSUED, row,
        title=_issued_title(row), now=now,
        body=_issued_body(row, settings, appealable=appealable),
    )  # fmt: skip
    return row


async def _lock_account(db: AsyncSession, user: User, now: datetime) -> int:
    """SUSPENDED, every session ended, and the leads of the person's running projects told."""
    if user.status is UserStatus.ACTIVE:
        user.status = UserStatus.SUSPENDED
        await db.flush()
        await _tell_leads(db, user, now)
    store = SessionStore(get_redis(), SessionPolicy(get_settings()))
    revoked = await store.revoke_all(db, user.id, now)
    await store.end_step_up(db, user.id)
    await store.refresh_status(user.id, UserStatus.SUSPENDED.value)
    return revoked


async def _tell_leads(db: AsyncSession, user: User, now: datetime) -> None:
    """D136/D275: the lead of every running project the member is active on is told, not why."""
    rows = (await db.execute(
        select(Project.id, Project.title, Team.id).join(Team, Team.project_id == Project.id)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(TeamMember.developer_id == user.id, TeamMember.status == MemberStatus.ACTIVE,
               Project.status.in_([ProjectStatus.IN_PROGRESS, ProjectStatus.ON_HOLD]))
    )).all()  # fmt: skip
    for pid, title, team_id in rows:
        lead = await db.scalar(select(TeamMember.developer_id).where(
            TeamMember.team_id == team_id, TeamMember.is_lead,
            TeamMember.status == MemberStatus.ACTIVE))  # fmt: skip
        if lead is not None and lead != user.id:
            await notify(db, lead, NotificationType.MEMBER_SUSPENDED,
                         title="A team member can't work for now",
                         body=f"{user.display_name} can't take part for now. Plan “{title}” "
                              "without them, or ask the client to request a replacement.",
                         link=f"/w/{pid}/team", at=now)  # fmt: skip
            await db.flush()


# --------------------------------------------------------------------------- the words


def _issued_title(row: UserSanction) -> str:
    return {
        SanctionKind.INFORMAL_WARNING: "You received an informal warning",
        SanctionKind.FORMAL_WARNING: "You received a formal warning",
        SanctionKind.RESTRICTION: "Some actions are limited on your account",
        SanctionKind.SUSPENSION: "Your account is suspended",
        SanctionKind.BAN: "Your account is banned",
    }[row.kind]


def _effect(row: UserSanction, *, appealable: bool) -> str:
    until = f" until {display_time(row.ends_at)}" if row.ends_at else ""
    if row.kind is SanctionKind.INFORMAL_WARNING:
        return "It is a note between you and DevSync. It changes nothing on your account."
    if row.kind is SanctionKind.FORMAL_WARNING:
        return "It is recorded on your account. You can keep working as before."
    if row.kind is SanctionKind.RESTRICTION:
        names = ", ".join(SCOPE_LABELS[SanctionScope(s)].lower() for s in row.scopes)
        return f"You can't use these{until}: {names}. Everything else stays as it was."
    can = "You can still sign in to read this, appeal, answer an open case and get your data."
    if row.kind is SanctionKind.SUSPENSION:
        return f"The suspension lasts{until}. {can}"
    if not appealable:
        return f"The ban is final. {can}"
    return f"The ban becomes final when your time to appeal ends or the appeal is decided. {can}"


def _issued_body(row: UserSanction, settings: PlatformSettingsValues, *, appealable: bool) -> str:
    sections = ", ".join(row.policy_sections)
    effect = _effect(row, appealable=appealable)
    text = f"{effect} Reason: {row.reason[:600]} Policy sections: {sections}."
    if row.protective:
        text += " This protects people while the case is looked into. It is not a finding."
    if row.kind is SanctionKind.INFORMAL_WARNING:
        return text
    if not appealable:
        return f"{text} This follows an appeal, so it can't be appealed again. {LEGAL_BOUNDARY}"
    if row.source == SanctionSource.DISPUTE.value and not row.protective:
        return (
            f"{text} You can appeal it with the decision, on the dispute's page. {LEGAL_BOUNDARY}"
        )
    until = display_time(row.created_at + timedelta(days=settings.dispute.appeal_days))
    return f"{text} You can appeal until {until}. {LEGAL_BOUNDARY}"


async def _tell(
    db: AsyncSession, user: User, kind: NotificationType, row: UserSanction, *, title: str,
    body: str, now: datetime,
) -> None:  # fmt: skip
    if user.status is UserStatus.DELETED:
        return  # nobody is left to read it
    await notify(db, user.id, kind, title=title, body=body, link=link(row.id), at=now,
                 email=EmailSpec("sanction_notice", {"title": title, "detail": body}))  # fmt: skip
    await db.flush()


# --------------------------------------------------------------------------- ending


async def unlock_account(db: AsyncSession, user: User) -> bool:
    """Back to ACTIVE when no suspension or ban is left. A deleted account stays deleted."""
    if user.status is not UserStatus.SUSPENDED:
        return False
    left = await db.scalar(
        select(UserSanction.id)
        .where(UserSanction.user_id == user.id, UserSanction.kind.in_(LOCKS_ACCOUNT),
               UserSanction.status.in_(IN_FORCE))
        .limit(1)
    )  # fmt: skip
    if left is not None:
        return False
    user.status = UserStatus.ACTIVE
    await db.flush()
    await SessionStore(get_redis(), SessionPolicy(get_settings())).refresh_status(
        user.id, UserStatus.ACTIVE.value
    )
    return True


async def end(
    db: AsyncSession, user: User, row: UserSanction, to: SanctionStatus, *, now: datetime,
    actor_id: uuid.UUID | None, reason: str | None = None, tell: bool = True,
) -> None:  # fmt: skip
    """EXPIRED, LIFTED or OVERTURNED, once: the caller holds the user's lock and read the row under
    it. A digest kept for a ban goes with the ban (D410)."""
    before = row.status
    row.status = to
    if to is SanctionStatus.LIFTED:
        row.lifted_reason = reason
    await db.flush()
    if row.kind is SanctionKind.BAN:
        await db.execute(delete(BannedIdentity).where(BannedIdentity.sanction_id == row.id))
    back = await unlock_account(db, user) if row.kind in LOCKS_ACCOUNT else False
    await write_audit(
        db, action=f"user.sanction_{to.value.lower()}", entity_type="user", entity_id=user.id,
        actor_id=actor_id, actor_role="ADMIN" if actor_id is not None else "SYSTEM",
        before={"status": before.value},
        after={"sanction_id": str(row.id), "kind": row.kind.value, "account": user.status.value,
               "reason": reason},
    )  # fmt: skip
    if not tell:
        return
    name = SANCTION_LABELS[row.kind]
    title = f"Your {name.lower()} has ended"
    if to is SanctionStatus.EXPIRED:
        body, kind = "Its time is over.", NotificationType.SANCTION_ENDED
    else:
        body = f"An admin ended it early. {reason[:600]}" if reason else "It no longer applies."
        kind = NotificationType.SANCTION_LIFTED
    if back:
        body += " Your account is active again. Sign in as usual."
    elif row.kind in LOCKS_ACCOUNT and user.status is UserStatus.SUSPENDED:
        body += " Another measure still applies to your account."
    await _tell(db, user, kind, row, title=title, body=body, now=now)


async def close_appeal(
    db: AsyncSession, row: UserSanction, admin_id: uuid.UUID, reason: str, now: datetime
) -> None:
    """Lifting a sanction gives its appellant what they asked for, so the open appeal ends too."""
    appeal = await db.scalar(
        select(Appeal).where(
            Appeal.sanction_id == row.id,
            Appeal.status.in_([AppealStatus.FILED.value, AppealStatus.UNDER_REVIEW.value]),
        ).with_for_update()
    )  # fmt: skip
    if appeal is not None:
        appeal.status, appeal.reviewer_id = AppealStatus.DECIDED.value, admin_id
        appeal.result, appeal.decided_at = AppealResult.REVERSED.value, now
        appeal.result_reason = reason if len(reason) >= REASON_MIN else None
        await db.flush()


async def expire_due(now: datetime) -> dict[str, int]:
    """`sanctions.expire`, every 15 minutes: what has ended, what ends within a day (told once), and
    bans whose time to appeal is over. One transaction per person; safe to repeat."""
    from app.services import platform_settings  # noqa: PLC0415

    async with _system() as db:
        _version, settings = await platform_settings.get_active(db)
        ended = list((await db.execute(
            select(UserSanction.id, UserSanction.user_id)
            .where(UserSanction.status == SanctionStatus.ACTIVE, UserSanction.ends_at <= now)
            .order_by(UserSanction.ends_at, UserSanction.id).limit(BATCH))).all())  # fmt: skip
        ending = list((await db.execute(
            select(UserSanction.id, UserSanction.user_id)
            .where(UserSanction.status == SanctionStatus.ACTIVE, UserSanction.ends_at > now,
                   UserSanction.ends_at <= now + ENDING_NOTICE,
                   UserSanction.starts_at < now - ENDING_NOTICE)
            .order_by(UserSanction.ends_at, UserSanction.id).limit(BATCH))).all())  # fmt: skip
        window = now - timedelta(days=settings.dispute.appeal_days)
        bans = list((await db.execute(
            select(UserSanction.id, UserSanction.user_id)
            .where(UserSanction.status == SanctionStatus.ACTIVE,
                   UserSanction.kind == SanctionKind.BAN, UserSanction.created_at < window,
                   UserSanction.source != SanctionSource.DISPUTE.value)
            .order_by(UserSanction.created_at, UserSanction.id).limit(BATCH))).all())  # fmt: skip
    return {
        "ended": sum([await _expire_one(s, u, now) for s, u in ended]),
        "reminded": sum([await _remind_one(s, u, now) for s, u in ending]),
        "bans_final": sum([await _final_one(s, u, now) for s, u in bans]),
    }


async def _locked(
    db: AsyncSession, sanction_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[User, UserSanction] | None:
    """The person, then the sanction, both locked; None if it isn't active any more."""
    user = await lock_user(db, user_id)
    row = await db.scalar(
        select(UserSanction).where(UserSanction.id == sanction_id).with_for_update()
        .execution_options(populate_existing=True)
    )  # fmt: skip
    if row is None or row.status is not SanctionStatus.ACTIVE:
        return None
    return user, row


async def _expire_one(sanction_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> int:
    async with _system() as db:
        found = await _locked(db, sanction_id, user_id)
        if found is None:
            return 0
        user, row = found
        await end(db, user, row, SanctionStatus.EXPIRED, now=now, actor_id=None)
        await db.commit()
    return 1


async def _remind_one(sanction_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> int:
    async with _system() as db:
        found = await _locked(db, sanction_id, user_id)
        if found is None:
            return 0
        user, row = found
        told = await db.scalar(
            select(Notification.id).where(
                Notification.user_id == user_id, Notification.link_path == link(sanction_id),
                Notification.type == NotificationType.SANCTION_ENDING.value,
            ).limit(1)
        )  # fmt: skip
        if told is not None or row.ends_at is None or user.status is UserStatus.DELETED:
            return 0
        name = SANCTION_LABELS[row.kind].lower()
        await _tell(
            db, user, NotificationType.SANCTION_ENDING, row, title=f"Your {name} ends soon",
            body=f"It ends on {display_time(row.ends_at)}. You don't need to do anything.",
            now=now,
        )  # fmt: skip
        await db.commit()
    return 1


async def _final_one(sanction_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> int:
    async with _system() as db:
        found = await _locked(db, sanction_id, user_id)
        if found is None or await open_appeal(db, sanction_id) is not None:
            return 0
        user, row = found
        await finalise(db, user, row, now)
        await db.commit()
    return 1


async def open_appeal(db: AsyncSession, sanction_id: uuid.UUID) -> Appeal | None:
    return await db.scalar(
        select(Appeal).where(
            Appeal.sanction_id == sanction_id,
            Appeal.status.in_([AppealStatus.FILED.value, AppealStatus.UNDER_REVIEW.value]),
        )
    )


# --------------------------------------------------------------------------- final bans


def digests(email: str | None, phone: str | None) -> list[tuple[BannedKind, bytes]]:
    """Keyed digests of a verified email and phone: enough to recognise them at registration, and
    useless without the server's key."""
    key = derive_key(get_settings().SECRET_KEY, BANNED_KEY)
    found = []
    if email:
        found.append((BannedKind.EMAIL, hmac_sha256(key, f"email:{email.strip().lower()}")))
    if phone:
        found.append((BannedKind.PHONE, hmac_sha256(key, f"phone:{phone.strip()}")))
    return found


async def keep_digests(db: AsyncSession, user: User, sanction_id: uuid.UUID, now: datetime) -> None:
    """Only what the person proved is theirs: someone else's address must never be blocked."""
    email = str(user.email) if user.email_verified_at is not None else None
    phone = user.phone_e164 if user.phone_verified_at is not None else None
    for kind, digest in digests(email, phone):
        await db.execute(
            insert(BannedIdentity)
            .values(id=uuid.uuid4(), kind=kind.value, digest=digest, sanction_id=sanction_id,
                    created_at=now)
            .on_conflict_do_nothing(constraint="uq_banned_identities_digest")
        )  # fmt: skip


async def finalise(db: AsyncSession, user: User, row: UserSanction, now: datetime) -> None:
    """A ban nobody can change any more. A deleted account left its digests when it was deleted."""
    row.status, row.final_at = SanctionStatus.FINAL, now
    await db.flush()
    if user.status is not UserStatus.DELETED:
        await keep_digests(db, user, row.id, now)
    await write_audit(
        db, action="user.sanction_final", entity_type="user", entity_id=user.id, actor_id=None,
        actor_role="SYSTEM", before={"status": "ACTIVE"},
        after={"sanction_id": str(row.id), "kind": row.kind.value},
    )  # fmt: skip


async def on_deletion(db: AsyncSession, user: User, now: datetime) -> None:
    """D410: deleting an account doesn't escape a ban that can still become final. Called before the
    email and the phone are cleared."""
    ban = await db.scalar(
        select(UserSanction.id)
        .where(UserSanction.user_id == user.id, UserSanction.kind == SanctionKind.BAN,
               UserSanction.status == SanctionStatus.ACTIVE)
        .order_by(UserSanction.created_at).limit(1)
    )  # fmt: skip
    if ban is not None:
        await keep_digests(db, user, ban, now)


async def is_banned(email: str, phone: str) -> bool:
    """Whether a registration uses a banned identity. The web role can't read the table."""
    async with _system() as db:
        # An indexed lookup of (kind, HMAC digest) pairs in the database: nothing secret is
        # compared in Python, so no constant-time comparison applies.
        pairs = [(kind.value, value) for kind, value in digests(email, phone)]
        found = await db.scalar(
            select(BannedIdentity.id)
            .where(tuple_(BannedIdentity.kind, BannedIdentity.digest).in_(pairs))
            .limit(1)
        )
        return found is not None


# --------------------------------------------------------------------------- restrictions


async def require_not_restricted(ctx: Ctx, scope: SanctionScope) -> None:
    """403 `RESTRICTED`, naming the limit and its end, while a restriction covers this scope."""
    until = await ctx.db.scalar(
        select(func.max(UserSanction.ends_at)).where(
            UserSanction.user_id == ctx.uid,
            UserSanction.kind == SanctionKind.RESTRICTION,
            UserSanction.status == SanctionStatus.ACTIVE,
            UserSanction.starts_at <= ctx.now,
            UserSanction.ends_at > ctx.now,
            UserSanction.scopes.contains([scope.value]),
        )
    )
    if until is not None:
        raise DomainError(
            f"{SCOPE_LABELS[scope]} is limited on your account until {display_time(until)}.",
            code=ErrorCode.RESTRICTED,
            extra={"scope": scope.value, "ends_at": until.isoformat()},
        )
