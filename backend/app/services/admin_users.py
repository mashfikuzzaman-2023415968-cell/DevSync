"""Users for admins (spec §2.2, §8 User, §13.5 screen 44, §14.4; D136, D270, D275, D294).

- **Search** by name, email or phone (admins only), filter by role and status, 25 a page.
- **A user's detail**: profile, reputation summary, projects, live sessions (device, address, last
  seen; read as SYSTEM, since `sessions` is own-rows only under RLS) and the audit trail of and
  about them.
- **Suspend** (step-up, reason 20–500): ACTIVE → SUSPENDED; every session revoked and the cached
  status changed at once, so the next request with an old cookie is 401; a step-up ends. An admin
  never suspends themselves, and the last active admin can't be suspended: the active admins are
  locked in id order, so two admins suspending each other at once leave one. Pending invitations
  expire and repair follows (D136); an active member stays a member but can't sign in, and the
  project's lead is told. **Restore** (step-up): SUSPENDED → ACTIVE, nothing undone automatically.
  The person hears by email (account emails, always sent, D163).
- **Create admin** (step-up, §10.2 names no path: `POST /admin/admins`): a SYSTEM-session user with
  an unusable password and no TOTP; a set-password link (a RESET token) by email; sign-in then
  sends them to set up TOTP. An existing email gets the same answer.
- **Verifications** (D294): certificates and external reviews waiting, verify or reject with a
  reason; the developer is told in-app. External reviews verified here are what A8 reads.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.config import get_settings
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.notification_types import NotificationType
from app.core.redis import get_redis
from app.core.security import generate_token, hash_password_async, token_digest
from app.core.sessions import SessionPolicy, SessionStore
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.foundation import AuditLog
from app.models.identity import EmailTokenPurpose, Session, User, UserRole, UserStatus
from app.models.profiles import Certificate, ExternalReview, VerificationStatus
from app.models.projects import Project, ProjectStatus
from app.models.reputation import ReputationSnapshot
from app.repositories import users as users_repo
from app.schemas.admin_users import (
    AccountActionOut,
    AdminSession,
    AdminUserDetail,
    AdminUserItem,
    AdminUserList,
    AdminUserProject,
    AuditLine,
    CreateAdminOut,
    ReputationSummary,
    VerificationItem,
    VerificationList,
)
from app.services import outbox
from app.services.auth.common import reset_link
from app.services.context import Ctx, require_step_up
from app.services.notifications import notify

PAGE = 25
NEWCOMER_PROJECTS = 3  # §9.0: fewer completed projects than this is a newcomer
INVITE_TTL = timedelta(hours=24)  # an admin invitation's set-password link (D275)
CREATE_ADMIN_ANSWER = "If the address can receive mail, a set-up link is on its way."


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")[:100]


def _cursor(at: datetime, uid: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(json.dumps([at.isoformat(), str(uid)]).encode()).decode()


def _decode(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        at, uid = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(at), uuid.UUID(str(uid))
    except (ValueError, TypeError, binascii.Error) as exc:
        raise DomainError("That page link is invalid.", code=ErrorCode.BAD_REQUEST,
                          fields={"cursor": "Invalid"}) from exc  # fmt: skip


def _item(u: User, last_seen: datetime | None) -> AdminUserItem:
    return AdminUserItem(
        id=u.id, display_name=u.display_name, email=str(u.email), phone=u.phone_e164,
        role=u.role.value,
        status=u.status.value,
        created_at=u.created_at, last_seen_at=last_seen,
    )  # fmt: skip


async def _last_seen(db: AsyncSession, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, datetime]:
    if not ids:
        return {}
    rows = await db.execute(
        select(Session.user_id, func.max(Session.last_seen_at))
        .where(Session.user_id.in_(list(ids))).group_by(Session.user_id)
    )  # fmt: skip
    return dict(rows.tuples().all())


async def list_users(
    ctx: Ctx, *, q: str | None = None, role: str | None = None, status: str | None = None,
    cursor: str | None = None,
) -> AdminUserList:  # fmt: skip
    """`GET /admin/users`: newest first, 25 a page."""
    authorize(ctx.principal, "admin.user.read")
    async with _system() as db:
        cond: list[Any] = []
        if q:
            pat = f"%{_like(q.strip())}%"
            cond.append(or_(User.display_name.ilike(pat, escape="\\"),
                            User.email.ilike(pat, escape="\\"),
                            User.phone_e164.ilike(pat, escape="\\")))  # fmt: skip
        if role:
            cond.append(User.role == UserRole(role))
        if status:
            cond.append(User.status == UserStatus(status))
        total = await db.scalar(select(func.count()).select_from(User).where(*cond))
        page = select(User).where(*cond)
        if cursor:
            at, uid = _decode(cursor)
            page = page.where((User.created_at < at) | ((User.created_at == at) & (User.id < uid)))
        rows = list(await db.scalars(
            page.order_by(User.created_at.desc(), User.id.desc()).limit(PAGE + 1)))  # fmt: skip
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        seen = await _last_seen(db, [u.id for u in rows])
        return AdminUserList(
            items=[_item(u, seen.get(u.id)) for u in rows], total=int(total or 0),
            next_cursor=_cursor(rows[-1].created_at, rows[-1].id) if more and rows else None,
        )  # fmt: skip


async def _active_admins(db: AsyncSession, *, lock: bool) -> list[uuid.UUID]:
    q = select(User.id).where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
    q = q.order_by(User.id)
    return list(await db.scalars(q.with_for_update() if lock else q))


def _why_not(ctx: Ctx, user: User, admins: list[uuid.UUID]) -> str | None:
    if user.id == ctx.uid:
        return "You can't suspend or restore your own account."
    if user.role == UserRole.ADMIN and user.status == UserStatus.ACTIVE and admins == [user.id]:
        return "This is the last active admin; another admin must exist first."
    return None


async def user_detail(ctx: Ctx, user_id: uuid.UUID) -> AdminUserDetail:
    """`GET /admin/users/{id}`."""
    authorize(ctx.principal, "admin.user.read")
    async with _system() as db:
        user = await db.get(User, user_id)
        if user is None:
            raise NotFoundError
        seen = await _last_seen(db, [user.id])
        snap = await db.scalar(
            select(ReputationSnapshot).where(ReputationSnapshot.developer_id == user.id)
            .order_by(ReputationSnapshot.created_at.desc()).limit(1)
        )  # fmt: skip
        owned = list(await db.scalars(
            select(Project).where(Project.client_id == user.id)
            .order_by(Project.created_at.desc()).limit(50)))  # fmt: skip
        joined = (await db.execute(
            select(Project, TeamMember.status).join(Team, Team.project_id == Project.id)
            .join(TeamMember, TeamMember.team_id == Team.id)
            .where(TeamMember.developer_id == user.id)
            .order_by(Project.created_at.desc()).limit(50))).all()  # fmt: skip
        projects = [
            AdminUserProject(
                id=p.id, title=p.title, status=p.status.value, as_role="CLIENT", member_status=None
            )
            for p in owned
        ]
        projects += [
            AdminUserProject(
                id=p.id,
                title=p.title,
                status=p.status.value,
                as_role="MEMBER",
                member_status=s.value,
            )
            for p, s in joined
        ]
        sessions = list(await db.scalars(
            select(Session).where(Session.user_id == user.id, Session.revoked_at.is_(None),
                                  Session.expires_at > ctx.now)
            .order_by(Session.last_seen_at.desc()).limit(20)))  # fmt: skip
        audit = list(await db.scalars(
            select(AuditLog).where(or_(AuditLog.actor_id == user.id,
                                       (AuditLog.entity_type == "user")
                                       & (AuditLog.entity_id == str(user.id))))
            .order_by(AuditLog.seq.desc()).limit(50)))  # fmt: skip
        admins = await _active_admins(db, lock=False)
        why = _why_not(ctx, user, admins)
        return AdminUserDetail(
            user=_item(user, seen.get(user.id)),
            reputation=ReputationSummary(
                performance=str(snap.p), competency=str(snap.c), teamwork=str(snap.xm),
                is_newcomer=snap.completed_projects < NEWCOMER_PROJECTS,
            ) if snap is not None else None,
            projects=projects,
            sessions=[AdminSession(id=s.id, device=_device(s.user_agent),
                                   ip=str(s.ip) if s.ip else None, created_at=s.created_at,
                                   last_seen_at=s.last_seen_at) for s in sessions],
            audit=[AuditLine(seq=a.seq, at=a.at, action=a.action, actor_role=a.actor_role,
                             by_this_user=a.actor_id == user.id) for a in audit],
            can_suspend=why is None and user.status == UserStatus.ACTIVE,
            can_restore=why is None and user.status == UserStatus.SUSPENDED,
            cannot_reason=why,
        )  # fmt: skip


def _device(agent: str | None) -> str:
    """A short device name from the user agent (no fingerprinting beyond what is shown)."""
    if not agent:
        return "Unknown device"
    a = agent.lower()
    browser = next((b for b in ("edg", "firefox", "chrome", "safari") if b in a), "browser")
    system = next((s for s in ("android", "iphone", "ipad", "windows", "mac os", "linux")
                   if s in a), "")  # fmt: skip
    names = {"edg": "Edge", "firefox": "Firefox", "chrome": "Chrome", "safari": "Safari",
             "browser": "Browser"}  # fmt: skip
    return f"{names[browser]}{f' on {system.title()}' if system else ''}"


# --------------------------------------------------------------------------- suspend, restore


async def check_suspendable(
    db: AsyncSession, ctx: Ctx, ids: Sequence[uuid.UUID], *, lock: bool
) -> list[User]:
    """Every account can be suspended by this admin: not themselves, not the last active admin
    (counted together, under the admins' lock). Raises on the first that can't."""
    admins = await _active_admins(db, lock=lock)
    users: list[User] = []
    for uid in dict.fromkeys(ids):
        q = select(User).where(User.id == uid)
        user = await db.scalar(q.with_for_update() if lock else q)
        if user is None:
            raise NotFoundError
        users.append(user)
    if ctx.uid in ids:
        raise ForbiddenError("You can't suspend your own account.")
    leaving = {u.id for u in users if u.role == UserRole.ADMIN and u.status == UserStatus.ACTIVE}
    if admins and not (set(admins) - leaving):
        raise ForbiddenError("This would leave no active admin; another admin must exist first.",
                             code=ErrorCode.LAST_ADMIN)  # fmt: skip
    return users


async def _end_sessions(db: AsyncSession, user_id: uuid.UUID, status: str, now: datetime) -> int:
    store = SessionStore(get_redis(), SessionPolicy(get_settings()))
    revoked = await store.revoke_all(db, user_id, now)
    await store.end_step_up(db, user_id)
    await store.refresh_status(user_id, status)
    return revoked


async def _tell_leads(db: AsyncSession, user: User, now: datetime) -> None:
    """D136/D275: the lead of every IN_PROGRESS project the member is active on is told."""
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
                         title="A team member's account is suspended",
                         body=f"{user.display_name} can't sign in for now. Plan “{title}” "
                              "without them, or ask the client to request a replacement.",
                         link=f"/w/{pid}/team", at=now)  # fmt: skip
            await db.flush()


async def suspend(ctx: Ctx, user_id: uuid.UUID, reason: str) -> AccountActionOut:
    """`POST /admin/users/{id}/suspend` (step-up)."""
    authorize(ctx.principal, "admin.user.suspend")
    require_step_up(ctx)
    async with _system() as db:
        (user,) = await check_suspendable(db, ctx, [user_id], lock=True)
        out = await suspend_in(db, ctx, user, reason)
        await db.commit()
    return out


async def suspend_in(db: AsyncSession, ctx: Ctx, user: User, reason: str) -> AccountActionOut:
    """The suspension itself, after `check_suspendable(lock=True)` in the same transaction."""
    if user.status != UserStatus.ACTIVE:
        raise InvalidStateTransition(user.status.value, ["restore"] if
                                     user.status == UserStatus.SUSPENDED else [],
                                     "Only an active account can be suspended.")  # fmt: skip
    user.status = UserStatus.SUSPENDED
    await db.flush()
    revoked = await _end_sessions(db, user.id, UserStatus.SUSPENDED.value, ctx.now)
    await write_audit(
        db, action="user.suspend", entity_type="user", entity_id=user.id, actor_id=ctx.uid,
        actor_role="ADMIN", before={"status": "ACTIVE"},
        after={"status": "SUSPENDED", "sessions_revoked": revoked, "reason": reason.strip()},
    )  # fmt: skip
    await _tell_leads(db, user, ctx.now)
    await outbox.enqueue(db, to=str(user.email), template="account_suspended",
                         payload={"name": user.display_name, "reason": reason.strip()},
                         user_id=user.id)  # fmt: skip
    return AccountActionOut(user_id=user.id, status="SUSPENDED", sessions_revoked=revoked)


async def restore(ctx: Ctx, user_id: uuid.UUID, reason: str) -> AccountActionOut:
    """`POST /admin/users/{id}/restore` (step-up): SUSPENDED → ACTIVE; nothing else undone."""
    authorize(ctx.principal, "admin.user.restore")
    require_step_up(ctx)
    if user_id == ctx.uid:
        raise ForbiddenError("You can't restore your own account.")
    async with _system() as db:
        user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
        if user is None:
            raise NotFoundError
        if user.status != UserStatus.SUSPENDED:
            raise InvalidStateTransition(user.status.value, [],
                                         "Only a suspended account can be restored.")  # fmt: skip
        user.status = UserStatus.ACTIVE
        await db.flush()
        await SessionStore(get_redis(), SessionPolicy(get_settings())).refresh_status(
            user.id, UserStatus.ACTIVE.value
        )
        await write_audit(
            db, action="user.restore", entity_type="user", entity_id=user.id, actor_id=ctx.uid,
            actor_role="ADMIN", before={"status": "SUSPENDED"},
            after={"status": "ACTIVE", "reason": reason.strip()},
        )  # fmt: skip
        await outbox.enqueue(db, to=str(user.email), template="account_restored",
                             payload={"name": user.display_name}, user_id=user.id)  # fmt: skip
        await db.commit()
    return AccountActionOut(user_id=user_id, status="ACTIVE", sessions_revoked=0)


# --------------------------------------------------------------------------- create an admin


async def create_admin(ctx: Ctx, email: str, display_name: str) -> CreateAdminOut:
    """`POST /admin/admins` (step-up, FR-AUTH-1, D275)."""
    authorize(ctx.principal, "admin.admin.create")
    require_step_up(ctx)
    settings = get_settings()
    unusable = await hash_password_async(generate_token(32))
    async with _system() as db:
        taken = await db.scalar(select(User.id).where(func.lower(User.email) == email.lower()))
        if taken is not None:
            await write_audit(db, action="admin.create_refused", entity_type="user",
                              entity_id=taken, actor_id=ctx.uid, actor_role="ADMIN")  # fmt: skip
            await db.commit()
            return CreateAdminOut(message=CREATE_ADMIN_ANSWER)
        user = User(email=email, phone_e164=None, password_hash=unusable, role=UserRole.ADMIN,
                    status=UserStatus.ACTIVE, display_name=display_name.strip(),
                    email_verified_at=ctx.now)  # fmt: skip
        db.add(user)
        await db.flush()
        token = generate_token(32)
        await users_repo.add_email_token(db, user.id, EmailTokenPurpose.RESET,
                                        token_digest(token), ctx.now + INVITE_TTL)  # fmt: skip
        await outbox.enqueue(db, to=email, template="admin_invite", user_id=user.id,
                             payload={"name": user.display_name,
                                      "link": reset_link(settings, token)})  # fmt: skip
        await write_audit(
            db, action="admin.create", entity_type="user", entity_id=user.id, actor_id=ctx.uid,
            actor_role="ADMIN", after={"role": "ADMIN"},
        )  # fmt: skip
        await db.commit()
    return CreateAdminOut(message=CREATE_ADMIN_ANSWER)


# --------------------------------------------------------------------------- verifications


async def verifications(ctx: Ctx, kind: str | None = None) -> VerificationList:
    """`GET /admin/verifications` (D294): pending first, then the latest decided, 100 at most."""
    authorize(ctx.principal, "admin.user.read")
    async with _system() as db:
        items: list[VerificationItem] = []
        if kind in (None, "CERTIFICATE"):
            for c, name in (await db.execute(
                select(Certificate, User.display_name)
                .join(User, User.id == Certificate.user_id)
                .order_by(Certificate.status != VerificationStatus.PENDING, Certificate.created_at)
                .limit(100))).all():  # fmt: skip
                items.append(VerificationItem(
                    id=c.id, kind="CERTIFICATE", developer_id=c.user_id, developer_name=name,
                    title=c.title, detail=c.issuer, file_id=c.file_id,
                    status=c.status.value,
                    reason=c.reason, created_at=c.created_at,
                ))  # fmt: skip
        if kind in (None, "EXTERNAL_REVIEW"):
            for r, name in (await db.execute(
                select(ExternalReview, User.display_name)
                .join(User, User.id == ExternalReview.developer_id)
                .order_by((ExternalReview.status != VerificationStatus.PENDING),
                          ExternalReview.created_at).limit(100))).all():  # fmt: skip
                items.append(VerificationItem(
                    id=r.id, kind="EXTERNAL_REVIEW", developer_id=r.developer_id,
                    developer_name=name, title=r.source,
                    detail=f"Rating {r.rating_norm} on {r.project_date.isoformat()}",
                    file_id=r.evidence_file_id,
                    status=r.status.value,
                    reason=r.reason, created_at=r.created_at,
                ))  # fmt: skip
        items.sort(key=lambda i: (i.status != "PENDING", i.created_at))
        return VerificationList(items=items, pending=sum(1 for i in items if i.status == "PENDING"))


async def decide_verification(
    ctx: Ctx, kind: str, item_id: uuid.UUID, *, verify: bool, reason: str | None
) -> VerificationItem:
    """`POST /admin/certificates|external-reviews/{id}/verify|reject` (no step-up, D275)."""
    authorize(ctx.principal, "admin.user.verify")
    if not verify and not reason:
        raise DomainError(
            "Give the developer a reason (20 to 500 characters).",
            code=ErrorCode.VALIDATION_ERROR,
            fields={"reason": "Required"},
        )
    model: Any = Certificate if kind == "CERTIFICATE" else ExternalReview
    async with _system() as db:
        row = await db.scalar(select(model).where(model.id == item_id).with_for_update())
        if row is None:
            raise NotFoundError
        if row.status != VerificationStatus.PENDING:
            raise InvalidStateTransition(row.status.value, [], "This was already decided.")
        row.status = VerificationStatus.VERIFIED if verify else VerificationStatus.REJECTED
        row.reviewed_by, row.reviewed_at, row.reason = ctx.uid, ctx.now, reason
        await db.flush()
        owner = row.user_id if kind == "CERTIFICATE" else row.developer_id
        title = row.title if kind == "CERTIFICATE" else row.source
        await write_audit(db, action=f"{kind.lower()}.{'verify' if verify else 'reject'}",
                          entity_type=kind.lower(), entity_id=row.id, actor_id=ctx.uid,
                          actor_role="ADMIN", after={"status": row.status.value})  # fmt: skip
        what = "certificate" if kind == "CERTIFICATE" else "external review"
        await notify(db, owner,
                     NotificationType.CERTIFICATE_VERIFIED if verify
                     else NotificationType.CERTIFICATE_REJECTED,
                     title=f"Your {what} was {'verified' if verify else 'not accepted'}",
                     body=f"“{title}”" + (f": {reason}" if reason else "."),
                     link="/dev/profile", at=ctx.now)  # fmt: skip
        name = await db.scalar(select(User.display_name).where(User.id == owner))
        out = VerificationItem(
            id=row.id, kind=kind,
            developer_id=owner, developer_name=name or "",
            title=title, detail=row.issuer if kind == "CERTIFICATE" else row.source,
            file_id=row.file_id if kind == "CERTIFICATE" else row.evidence_file_id,
            status=row.status.value, reason=row.reason, created_at=row.created_at,
        )  # fmt: skip
        await db.commit()
    return out
