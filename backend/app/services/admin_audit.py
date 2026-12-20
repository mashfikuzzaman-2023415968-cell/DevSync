"""The audit log for admins (spec §7.1, §13.5 screen 55, §14.11; D278).

Read as SYSTEM (the log is insert-only for everyone else under RLS): newest first, 50 a page,
filtered by action (a prefix such as `dispute.`), actor, entity and whole Asia/Dhaka days. Before
and after are redacted again on output, whatever was stored. The CSV has the same filters, at
most `CSV_MAX` rows, every cell spreadsheet-safe. The chain check runs the database's
`audit_verify_chain()` and counts the rows.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select

from app.core.audit import verify_chain
from app.core.authz import authorize
from app.core.clock import dhaka_day_start
from app.core.csv_safe import rows_to_csv
from app.core.logging import redact
from app.db.context import DbContext
from app.db.session import open_session
from app.models.foundation import AuditLog
from app.models.identity import User
from app.schemas.admin_audit import AuditEntry, AuditPage, ChainCheck
from app.services.context import Ctx

PAGE = 50
CSV_MAX = 10_000
CSV_HEADER = ("seq", "at", "action", "actor", "actor_role", "entity_type", "entity_id",
              "before", "after", "request_id")  # fmt: skip


@dataclass(frozen=True)
class AuditFilters:
    action: str | None = None
    actor_id: uuid.UUID | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    date_from: date | None = None
    date_to: date | None = None


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _where(f: AuditFilters) -> list[Any]:
    cond: list[Any] = []
    if f.action:
        cond.append(AuditLog.action.like(f"{_like(f.action)}%", escape="\\"))
    if f.actor_id:
        cond.append(AuditLog.actor_id == f.actor_id)
    if f.entity_type:
        cond.append(AuditLog.entity_type == f.entity_type)
    if f.entity_id:
        cond.append(AuditLog.entity_id == f.entity_id)
    if f.date_from:
        cond.append(AuditLog.at >= dhaka_day_start(f.date_from))
    if f.date_to:
        cond.append(AuditLog.at < dhaka_day_start(f.date_to + timedelta(days=1)))
    return cond


def _redacted(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    out = redact(doc) if doc is not None else None
    return out if isinstance(out, dict) or out is None else {"value": out}


async def _rows(db: Any, f: AuditFilters, *, before: int | None, limit: int) -> list[AuditEntry]:
    q = select(AuditLog, User.display_name).outerjoin(User, User.id == AuditLog.actor_id)
    q = q.where(*_where(f))
    if before is not None:
        q = q.where(AuditLog.seq < before)
    rows = (await db.execute(q.order_by(AuditLog.seq.desc()).limit(limit))).all()
    return [
        AuditEntry(seq=a.seq, at=a.at, action=a.action, actor_id=a.actor_id, actor=name,
                   actor_role=a.actor_role, entity_type=a.entity_type, entity_id=a.entity_id,
                   before=_redacted(a.before), after=_redacted(a.after),
                   request_id=a.request_id)
        for a, name in rows
    ]  # fmt: skip


async def entries(ctx: Ctx, f: AuditFilters, cursor: int | None = None) -> AuditPage:
    """`GET /admin/audit`: newest first, 50 a page."""
    authorize(ctx.principal, "admin.audit.read")
    async with _system() as db:
        items = await _rows(db, f, before=cursor, limit=PAGE + 1)
    more = len(items) > PAGE
    items = items[:PAGE]
    return AuditPage(items=items, next_cursor=items[-1].seq if more and items else None)


async def entries_csv(ctx: Ctx, f: AuditFilters) -> AsyncIterator[str]:
    """`GET /admin/audit.csv`: the same rows (at most `CSV_MAX`), spreadsheet-safe."""
    authorize(ctx.principal, "admin.audit.read")
    async with _system() as db:
        items = await _rows(db, f, before=None, limit=CSV_MAX)

    async def lines() -> AsyncIterator[str]:
        rows = (
            (str(e.seq), e.at.isoformat(), e.action, e.actor or "", e.actor_role or "",
             e.entity_type, e.entity_id or "",
             json.dumps(e.before, sort_keys=True) if e.before is not None else "",
             json.dumps(e.after, sort_keys=True) if e.after is not None else "",
             e.request_id or "")
            for e in items
        )  # fmt: skip
        for line in rows_to_csv(CSV_HEADER, rows):
            yield line

    return lines()


async def check(ctx: Ctx) -> ChainCheck:
    """`GET /admin/audit/verify`: "Chain intact, N rows" or the first broken row."""
    authorize(ctx.principal, "admin.audit.read")
    async with _system() as db:
        broken = await verify_chain(db)
        rows = int(await db.scalar(select(func.count()).select_from(AuditLog)) or 0)
    return ChainCheck(intact=broken is None, rows=rows, first_broken_seq=broken,
                      checked_at=ctx.now)  # fmt: skip
