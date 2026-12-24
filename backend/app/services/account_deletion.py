"""Deleting your own account (spec §14.12, §13.5 screen 19 danger zone; D282).

`POST /me/delete` with your password and "DELETE" typed (admins also a step-up). Refused (409,
saying why) while you are an active member of a project whose work is on, a client with such a
project or money in escrow, a party to an open dispute, or the reviewee of an open contest; the
last active admin can't leave. A positive wallet balance is forfeited: you type the amount, it is
audited, and it stays on the pseudonymous account (the ledger still balances).

Then, in one SYSTEM transaction: the account is anonymised (email `deleted+<id>@invalid`, no
phone, "Deleted user", an unusable password, status DELETED), profiles emptied, skills,
portfolio, certificates, external reviews, two-step credentials and preferences removed, your
own files deleted (project files and dispute statements stay under the pseudonym), every session
ends. Ledger rows, reviews and the audit chain are kept, pseudonymous, for integrity.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, func, select, update

from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition
from app.core.money_types import OPEN_DISPUTES, AccountOwnerType, EscrowStatus
from app.core.review_types import ContestStatus
from app.core.security import generate_token, hash_password_async, verify_password_async
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.identity import RecoveryCode, TotpCredential, User, UserRole, UserStatus
from app.models.money import Account, Dispute, Escrow, LedgerEntry
from app.models.profiles import (
    Certificate,
    ClientProfile,
    DeveloperProfile,
    DeveloperSkill,
    ExternalReview,
    FileKind,
    PortfolioItem,
    StoredFile,
)
from app.models.projects import Milestone, Project, ProjectStatus
from app.models.reviews import Review, ReviewContest
from app.models.workspace import NotificationPreference
from app.services import admin_users, sanctions
from app.services.context import Ctx, require_step_up
from app.uploads.storage import Storage

CONFIRM = "DELETE"
WORKING = (ProjectStatus.IN_PROGRESS, ProjectStatus.ON_HOLD)
KEPT_FILE_KINDS = {FileKind.PROJECT_FILE}  # the project's record, under the pseudonym


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


async def _why_not(db: Any, user: User) -> str | None:
    """The first reason this account can't be deleted now, in words (None: it can)."""
    uid = user.id
    working = await db.scalar(
        select(Project.title).join(Team, Team.project_id == Project.id)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(TeamMember.developer_id == uid, TeamMember.status == MemberStatus.ACTIVE,
               Project.status.in_(WORKING)).limit(1))  # fmt: skip
    if working:
        return f"You're on the team of “{working}”, whose work is on. Leave the team first."
    owned = await db.scalar(select(Project.title).where(
        Project.client_id == uid, Project.status.in_(WORKING)).limit(1))  # fmt: skip
    if owned:
        return f"“{owned}” is in progress. Finish or cancel it first."
    held = await db.scalar(
        select(func.count()).select_from(Escrow)
        .join(Milestone, Milestone.id == Escrow.milestone_id)
        .join(Project, Project.id == Milestone.project_id)
        .where(Project.client_id == uid,
               Escrow.status.in_([EscrowStatus.FUNDED, EscrowStatus.FROZEN])))  # fmt: skip
    if held:
        return "Money of yours is still in escrow. It has to be paid out or refunded first."
    disputed = await db.scalar(select(func.count()).select_from(Dispute).where(
        Dispute.status.in_(list(OPEN_DISPUTES)),
        (Dispute.opened_by == uid) | (Dispute.respondent_id == uid)
        | (Dispute.subject_user_id == uid)))  # fmt: skip
    if disputed:
        return "A dispute you are part of is still open."
    contested = await db.scalar(
        select(func.count()).select_from(ReviewContest).join(Review, Review.id ==
                                                             ReviewContest.review_id)
        .where(ReviewContest.status == ContestStatus.OPEN,
               (Review.reviewee_id == uid) | (Review.reviewer_id == uid)))  # fmt: skip
    if contested:
        return "A review contest about your review is still open."
    return None


async def balance(db: Any, uid: uuid.UUID) -> int:
    acct = select(Account.id).where(Account.owner_type == AccountOwnerType.USER,
                                    Account.owner_id == uid)  # fmt: skip
    return int(await db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_paisa), 0))
                               .where(LedgerEntry.account_id.in_(acct))) or 0)  # fmt: skip


async def delete_account(ctx: Ctx, password: str, confirm: str, forfeit_paisa: int) -> None:
    """`POST /me/delete` (D282)."""
    if confirm.strip() != CONFIRM:
        raise DomainError(f"Type {CONFIRM} to confirm.", code=ErrorCode.VALIDATION_ERROR,
                          fields={"confirm": "Mismatch"})  # fmt: skip
    if ctx.principal.role == UserRole.ADMIN.value:
        require_step_up(ctx)
    async with _system() as db:
        user = await db.scalar(select(User).where(User.id == ctx.uid).with_for_update())
        if user is None or user.status is UserStatus.DELETED:
            raise InvalidStateTransition("DELETED", [], "This account is already deleted.")
        check = await verify_password_async(user.password_hash, password)
        if not check.ok:
            raise DomainError("That password isn't right.", code=ErrorCode.VALIDATION_ERROR,
                              fields={"password": "Incorrect"})  # fmt: skip
        if user.role is UserRole.ADMIN:
            admins = await admin_users._active_admins(db, lock=True)  # the admins' lock, in order
            if admins == [user.id]:
                raise DomainError(code=ErrorCode.LAST_ADMIN)
        why = await _why_not(db, user)
        if why:
            raise InvalidStateTransition(user.status.value, [], why)
        held = await balance(db, user.id)
        if held > 0 and forfeit_paisa != held:
            raise DomainError(
                "Your wallet still holds money. Withdraw it first, or type the amount to give it "
                "up.", code=ErrorCode.VALIDATION_ERROR,
                fields={"forfeit_paisa": "Must equal your balance"}, extra={"balance_paisa": held},
            )  # fmt: skip
        await _anonymise(db, user, ctx)
        await write_audit(db, action="user.delete", entity_type="user", entity_id=user.id,
                          actor_id=user.id, actor_role=ctx.principal.role,
                          after={"status": "DELETED", "forfeited_paisa": max(held, 0)})  # fmt: skip
        await admin_users._end_sessions(db, user.id, "DELETED", ctx.now)
        await db.commit()


async def _anonymise(db: Any, user: User, ctx: Ctx) -> None:
    uid = user.id
    await sanctions.on_deletion(db, user, ctx.now)
    user.email = f"deleted+{uid}@invalid"
    user.phone_e164 = None
    user.display_name = "Deleted user"
    user.password_hash = await hash_password_async(generate_token(32))
    user.status = UserStatus.DELETED
    user.deleted_at = ctx.now
    await db.execute(update(DeveloperProfile).where(DeveloperProfile.user_id == uid).values(
        headline="", bio="", github_username=None))  # fmt: skip
    await db.execute(update(ClientProfile).where(ClientProfile.user_id == uid).values(
        organization="", description="", website=None))  # fmt: skip
    for model, column in ((DeveloperSkill, DeveloperSkill.user_id),
                          (PortfolioItem, PortfolioItem.user_id),
                          (Certificate, Certificate.user_id),
                          (ExternalReview, ExternalReview.developer_id),
                          (TotpCredential, TotpCredential.user_id),
                          (RecoveryCode, RecoveryCode.user_id),
                          (NotificationPreference, NotificationPreference.user_id)):  # fmt: skip
        await db.execute(delete(model).where(column == uid))
    storage = Storage(get_settings().UPLOAD_DIR)
    own = list(await db.scalars(select(StoredFile).where(
        StoredFile.owner_id == uid, StoredFile.deleted_at.is_(None),
        StoredFile.kind.notin_(list(KEPT_FILE_KINDS)))))  # fmt: skip
    for f in own:
        f.deleted_at = ctx.now
        storage.delete(f.storage_key)
    await db.flush()
