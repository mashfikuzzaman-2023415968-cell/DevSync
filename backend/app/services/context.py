"""The acting context passed to Phase 3+ services: who acts, through which DB session, when."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authz import Principal
from app.core.config import Settings
from app.core.errors import DomainError, ErrorCode


@dataclass(frozen=True)
class Ctx:
    """Who is acting, with what, at what time."""

    db: AsyncSession
    settings: Settings
    principal: Principal
    now: datetime

    @property
    def uid(self) -> uuid.UUID:
        return self.principal.user_id


def require_step_up(ctx: Ctx) -> None:
    """§14.4 step-up (TOTP within the last 10 minutes), enforced in the service so jobs and
    scripts that reuse it can't skip it (D270). 403 `STEP_UP_REQUIRED` otherwise."""
    if not ctx.principal.has_step_up(ctx.now):
        raise DomainError(code=ErrorCode.STEP_UP_REQUIRED)
