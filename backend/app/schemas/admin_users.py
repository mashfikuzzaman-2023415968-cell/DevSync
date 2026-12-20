"""Users for admins (§13.5 screen 44; D275, D294): search, a user's detail, suspend and restore,
create an admin, and the verification of certificates and external reviews. Phone numbers are
for admins only; nothing here carries a session token, a password hash or TOTP material."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import StrictRequest

UserRoleName = Literal["CLIENT", "DEVELOPER", "ADMIN"]
UserStatusName = Literal["PENDING", "ACTIVE", "SUSPENDED", "DELETED"]
AccountReason = Annotated[str, Field(min_length=20, max_length=500)]
VerifyReason = Annotated[str, Field(min_length=20, max_length=500)]


class AdminUserItem(BaseModel):
    id: uuid.UUID
    display_name: str
    email: str
    phone: str | None
    role: UserRoleName
    status: UserStatusName
    created_at: datetime
    last_seen_at: datetime | None


class AdminUserList(BaseModel):
    items: list[AdminUserItem]
    total: int = Field(ge=0)
    next_cursor: str | None


class AdminSession(BaseModel):
    """A live session as the screen shows it: device, address, last seen (no token)."""

    id: uuid.UUID
    device: str
    ip: str | None
    created_at: datetime
    last_seen_at: datetime | None


class AdminUserProject(BaseModel):
    id: uuid.UUID
    title: str
    status: str
    as_role: Literal["CLIENT", "MEMBER"]
    member_status: str | None


class AuditLine(BaseModel):
    seq: int
    at: datetime
    action: str
    actor_role: str | None
    by_this_user: bool


class ReputationSummary(BaseModel):
    """From the latest snapshot (0–1 scores; the screen shows them ×100)."""

    performance: str | None
    competency: str | None
    teamwork: str | None
    is_newcomer: bool | None


class AdminUserDetail(BaseModel):
    user: AdminUserItem
    reputation: ReputationSummary | None
    projects: list[AdminUserProject]
    sessions: list[AdminSession]
    audit: list[AuditLine]
    can_suspend: bool
    can_restore: bool
    cannot_reason: str | None


class AccountActionIn(StrictRequest):
    reason: AccountReason


class AccountActionOut(BaseModel):
    user_id: uuid.UUID
    status: UserStatusName
    sessions_revoked: int = Field(ge=0)


class CreateAdminIn(StrictRequest):
    email: EmailStr = Field(max_length=254)
    display_name: str = Field(min_length=1, max_length=80)


class CreateAdminOut(BaseModel):
    """The same answer whether the email was new or already registered (as registration's)."""

    message: str


class VerificationItem(BaseModel):
    id: uuid.UUID
    kind: Literal["CERTIFICATE", "EXTERNAL_REVIEW"]
    developer_id: uuid.UUID
    developer_name: str
    title: str
    detail: str
    file_id: uuid.UUID
    status: Literal["PENDING", "VERIFIED", "REJECTED"]
    reason: str | None
    created_at: datetime


class VerificationList(BaseModel):
    items: list[VerificationItem]
    pending: int = Field(ge=0)


class VerifyIn(StrictRequest):
    """A reason is required to reject; optional to verify."""

    reason: VerifyReason | None = None
