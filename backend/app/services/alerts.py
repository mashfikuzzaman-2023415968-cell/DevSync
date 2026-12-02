"""Platform alerts for admins (spec §7.7, §12 "Integrity flag / platform alert"; D190).

`ledger.verify` writes the alerts; this tells every active admin in-app that new ones opened.
The admin viewer of `platform_alerts` is Phase 12's (screen 51); the link points at the admin
dashboard until then.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User, UserRole, UserStatus
from app.services.notifications import notify


async def tell_admins(new_alerts: int, now: datetime) -> int:
    """One in-app notification per active admin; returns how many were told."""
    async with open_session(DbContext.system(), job=True) as db:
        admins = list(
            await db.scalars(
                select(User.id).where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
            )
        )
        word = "alert" if new_alerts == 1 else "alerts"
        for admin in admins:
            await notify(
                db,
                admin,
                "PLATFORM_ALERT",
                title=f"{new_alerts} new critical platform {word}",
                body="The nightly ledger check found a problem. Open the admin dashboard.",
                link="/admin",
                at=now,
            )
            # Write each row now: `notify` checks the admin's preferences on another connection,
            # so holding every row until the commit leaves this transaction idle long enough to
            # pass the 10 s idle limit when there are many admins (D263, D264).
            await db.flush()
        await db.commit()
    return len(admins)
