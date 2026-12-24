"""The last active admin is never suspended, even when two admins suspend each other at once
(spec §2.2, §14.13 row 12; D275).

The shared test database holds many admins, so the active-admin lookup is narrowed to two
admins seeded here; everything else is the real service: SYSTEM sessions, the row locks taken in
id order, the suspension itself. Two concurrent suspensions (A suspends B while B suspends A)
end with exactly one suspended and the other refused with LAST_ADMIN; neither waits forever.

Modules driven: `app/services/admin_users.py`.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authz import Principal
from app.core.config import get_settings
from app.core.errors import DomainError
from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User, UserRole, UserStatus
from app.schemas.sanctions import SuspensionIn
from app.services import admin_users, sanctions
from app.services.context import Ctx
from tests.helpers import Api
from tests.security.formation_world import _job, _sql
from tests.security.sanction_world import suspension

pytestmark = [pytest.mark.security, pytest.mark.api]


def _ctx(db: AsyncSession, uid: uuid.UUID) -> Ctx:
    now = datetime.now(UTC)
    principal = Principal(user_id=uid, role="ADMIN", status="ACTIVE", session_id=uuid.uuid4(),
                          totp_verified=True, step_up_until=now + timedelta(minutes=5))  # fmt: skip
    return Ctx(db=db, settings=get_settings(), principal=principal, now=now)


async def _suspend(actor: uuid.UUID, target: uuid.UUID) -> str:
    async with open_session(DbContext.system(), job=True) as db:
        try:
            await admin_users.suspend(_ctx(db, actor), target, SuspensionIn(**suspension()))
        except DomainError as exc:
            return str(exc.code)
    return "OK"


async def _both(a: uuid.UUID, b: uuid.UUID) -> list[str]:
    return list(await asyncio.wait_for(asyncio.gather(_suspend(a, b), _suspend(b, a)), 30))


def test_two_admins_suspending_each_other_leave_one(
    api: Api, migration_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = (uuid.UUID(api.seed("ADMIN").user_id) for _ in range(2))

    async def only_these(db: AsyncSession) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
        q = (select(User.id)
             .where(User.id.in_([a, b]), User.role == UserRole.ADMIN,
                    User.status == UserStatus.ACTIVE)
             .order_by(User.id))  # fmt: skip
        return list(await db.scalars(q.with_for_update())), []

    monkeypatch.setattr(sanctions, "lock_admins", only_these)
    results = _job(_both(a, b))
    assert sorted(results) == ["LAST_ADMIN", "OK"], results
    statuses = {r[0] for r in _sql(migration_url, "SELECT status::text FROM users WHERE id IN "
                                                  "(:a, :b)", a=str(a), b=str(b))}  # fmt: skip
    assert statuses == {"ACTIVE", "SUSPENDED"}


def test_the_last_admin_reads_as_not_suspendable(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    a = uuid.UUID(api.seed("ADMIN").user_id)
    other = uuid.UUID(api.seed("ADMIN").user_id)

    async def only_a(db: AsyncSession, *, lock: bool) -> list[uuid.UUID]:
        return [a]

    async def only_a_locked(db: AsyncSession) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
        return [a], []

    monkeypatch.setattr(admin_users, "_active_admins", only_a)
    monkeypatch.setattr(sanctions, "lock_admins", only_a_locked)

    async def detail() -> Any:
        async with open_session(DbContext.system(), job=True) as db:
            return await admin_users.user_detail(_ctx(db, other), a)

    out = _job(detail())
    assert (out.can_suspend, out.cannot_reason) == (
        False, "This is the last active admin; another admin must exist first.")  # fmt: skip
    assert _job(_suspend(other, a)) == "LAST_ADMIN"
