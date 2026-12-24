"""Platform alerts (spec §7.7, §13.5 screen 48; D190, D274).

- `raise_alert`: one OPEN alert per (type, entity); a repeat refreshes `last_seen_at` and the
  details, never a second row (the partial unique index backs it). Returns whether it is new, so
  callers tell admins once per new alert (`alerts.tell_admins`, after their commit).
- The queue: open ones first by severity (critical first), newest first within a severity;
  filters by status, severity, type and dates (Asia/Dhaka day bounds through `utc_bound`).
- Resolve: an admin's reason (20–2000), no step-up (it changes no money or reputation).
- `housekeeping`: disputes open longer than 7 days (`dispute.unresolved`, one per dispute) and a
  spike of automatic approvals (more than `alerts.auto_approval_spike` in 24 hours,
  `approvals.spike`, one for the platform).
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, select

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.clock import dhaka_day_after, dhaka_day_start
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.money_types import OPEN_DISPUTES, AlertSeverity, AlertStatus, SubmissionDecision
from app.core.settings_cache import active_settings
from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User
from app.models.money import Dispute, MilestoneSubmission, PlatformAlert
from app.schemas.admin_alerts import AlertDetail, AlertItem, AlertList
from app.services.context import Ctx

PAGE = 25
UNRESOLVED_DAYS = 7
RANK = {AlertSeverity.CRITICAL: 0, AlertSeverity.HIGH: 1, AlertSeverity.MEDIUM: 2,
        AlertSeverity.LOW: 3}  # fmt: skip
LINKS = {"dispute": "/admin/disputes/{id}", "project": "/admin/projects/{id}",
         "user": "/admin/users/{id}", "integrity_flag": "/admin/flags/{id}",
         "report": "/admin/reports/{id}"}  # fmt: skip


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


async def raise_alert(
    db: Any, *, type_: str, severity: AlertSeverity, entity_type: str,
    entity_id: uuid.UUID | None, message: str, details: dict[str, Any], now: datetime,
) -> tuple[PlatformAlert, bool]:  # fmt: skip
    """Open an alert, or refresh the open one for the same type and entity (D190)."""
    existing = await db.scalar(
        select(PlatformAlert).where(
            PlatformAlert.type == type_, PlatformAlert.entity_type == entity_type,
            PlatformAlert.entity_id.is_(None) if entity_id is None
            else PlatformAlert.entity_id == entity_id,
            PlatformAlert.status == AlertStatus.OPEN,
        ).with_for_update()
    )  # fmt: skip
    if existing is not None:
        existing.details = details
        existing.last_seen_at = now
        return existing, False
    alert = PlatformAlert(type=type_, severity=severity, entity_type=entity_type,
                          entity_id=entity_id, message=message[:1000], details=details,
                          last_seen_at=now)  # fmt: skip
    db.add(alert)
    await db.flush()
    return alert, True


def _item(a: PlatformAlert) -> AlertItem:
    return AlertItem(id=a.id, type=a.type, severity=a.severity.value, status=a.status.value,
                     entity_type=a.entity_type, entity_id=a.entity_id, message=a.message,
                     created_at=a.created_at, last_seen_at=a.last_seen_at)  # fmt: skip


def _rank() -> Any:
    return case(*((PlatformAlert.severity == s, r) for s, r in RANK.items()), else_=9) + case(
        (PlatformAlert.status == AlertStatus.OPEN, 0), else_=10
    )


def _cursor(rank: int, at: datetime, aid: uuid.UUID) -> str:
    raw = json.dumps([rank, at.isoformat(), str(aid)]).encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode(cursor: str) -> tuple[int, datetime, uuid.UUID]:
    try:
        rank, at, aid = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return int(rank), datetime.fromisoformat(at), uuid.UUID(str(aid))
    except (ValueError, TypeError, binascii.Error) as exc:
        raise DomainError("That page link is invalid.", code=ErrorCode.BAD_REQUEST,
                          fields={"cursor": "Invalid"}) from exc  # fmt: skip


async def list_alerts(
    ctx: Ctx, *, status: str | None = None, severity: str | None = None,
    type_: str | None = None, date_from: date | None = None,
    date_to: date | None = None, cursor: str | None = None,
) -> AlertList:  # fmt: skip
    """`GET /admin/alerts`: open first by severity, newest first within a severity."""
    authorize(ctx.principal, "admin.alert.read")
    async with _system() as db:
        cond: list[Any] = []
        if status:
            cond.append(PlatformAlert.status == AlertStatus(status))
        if severity:
            cond.append(PlatformAlert.severity == AlertSeverity(severity))
        if type_:
            cond.append(PlatformAlert.type == type_)
        if date_from:
            cond.append(PlatformAlert.created_at >= dhaka_day_start(date_from))
        if date_to:
            cond.append(PlatformAlert.created_at < dhaka_day_after(date_to))
        total = await db.scalar(select(func.count()).select_from(PlatformAlert).where(*cond))
        counts = dict((await db.execute(
            select(PlatformAlert.severity, func.count())
            .where(PlatformAlert.status == AlertStatus.OPEN)
            .group_by(PlatformAlert.severity))).tuples().all())  # fmt: skip
        rank = _rank()
        q = select(PlatformAlert, rank).where(*cond)
        if cursor:
            r, at, aid = _decode(cursor)
            q = q.where((rank > r) | ((rank == r) & (PlatformAlert.created_at < at))
                        | ((rank == r) & (PlatformAlert.created_at == at)
                           & (PlatformAlert.id > aid)))  # fmt: skip
        q = q.order_by(rank, PlatformAlert.created_at.desc(), PlatformAlert.id).limit(PAGE + 1)
        rows = list((await db.execute(q)).all())
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        last = rows[-1] if rows else None
        return AlertList(
            items=[_item(a) for a, _r in rows],
            open_by_severity={s.value: int(n) for s, n in counts.items()},
            total=int(total or 0),
            next_cursor=_cursor(int(last[1]), last[0].created_at, last[0].id)
            if more and last else None,
        )  # fmt: skip


async def alert_detail(ctx: Ctx, alert_id: uuid.UUID) -> AlertDetail:
    """`GET /admin/alerts/{id}`."""
    authorize(ctx.principal, "admin.alert.read")
    async with _system() as db:
        a = await db.get(PlatformAlert, alert_id)
        if a is None:
            raise NotFoundError
        by = await db.scalar(select(User.display_name).where(User.id == a.resolved_by)) \
            if a.resolved_by else None  # fmt: skip
        template = LINKS.get(a.entity_type)
        link = template.format(id=a.entity_id) if template and a.entity_id else None
        return AlertDetail(alert=_item(a), details=dict(a.details), link=link, resolved_by=by,
                           resolved_at=a.resolved_at,
                           resolution_reason=a.resolution_reason)  # fmt: skip


async def resolve(ctx: Ctx, alert_id: uuid.UUID, reason: str) -> AlertDetail:
    """`POST /admin/alerts/{id}/resolve` (no step-up, D274)."""
    authorize(ctx.principal, "admin.alert.resolve")
    async with _system() as db:
        a = await db.scalar(select(PlatformAlert).where(PlatformAlert.id == alert_id)
                            .with_for_update())  # fmt: skip
        if a is None:
            raise NotFoundError
        if a.status is not AlertStatus.OPEN:
            raise InvalidStateTransition(a.status.value, [], "This alert was already resolved.")
        a.status = AlertStatus.RESOLVED
        a.resolved_by, a.resolved_at, a.resolution_reason = ctx.uid, ctx.now, reason.strip()
        await write_audit(db, action="alert.resolve", entity_type="platform_alert",
                          entity_id=a.id, actor_id=ctx.uid, actor_role="ADMIN",
                          after={"status": "RESOLVED", "type": a.type})  # fmt: skip
        await db.commit()
    return await alert_detail(ctx, alert_id)


async def housekeeping(now: datetime) -> dict[str, int]:
    """`admin.housekeeping` (D274): long-open disputes and a spike of automatic approvals.
    Returns how many alerts are new; admins are told once for all of them."""
    new = 0
    async with _system() as db:
        settings = await active_settings(db)
        stale = list((await db.execute(
            select(Dispute.id, Dispute.project_id, Dispute.created_at)
            .where(Dispute.status.in_(list(OPEN_DISPUTES)),
                   Dispute.created_at < now - timedelta(days=UNRESOLVED_DAYS))
            .order_by(Dispute.created_at).limit(500))).all())  # fmt: skip
        for did, pid, opened in stale:
            _a, created = await raise_alert(
                db, type_="dispute.unresolved", severity=AlertSeverity.MEDIUM,
                entity_type="dispute", entity_id=did,
                message=f"A dispute has been open for more than {UNRESOLVED_DAYS} days.",
                details={"project_id": str(pid), "days_open": (now - opened).days}, now=now,
            )  # fmt: skip
            new += created
        limit = settings.alerts.auto_approval_spike
        autos = int(await db.scalar(
            select(func.count()).select_from(MilestoneSubmission)
            .where(MilestoneSubmission.decision == SubmissionDecision.AUTO_APPROVED,
                   MilestoneSubmission.decided_at >= now - timedelta(hours=24))) or 0)  # fmt: skip
        if autos > limit:
            _a, created = await raise_alert(
                db, type_="approvals.spike", severity=AlertSeverity.HIGH, entity_type="platform",
                entity_id=None,
                message=f"{autos} milestones were approved automatically in the last 24 hours "
                f"(the alert threshold is {limit}).",
                details={"count": autos, "threshold": limit}, now=now,
            )  # fmt: skip
            new += created
        await db.commit()
    if new:
        from app.services import alerts  # noqa: PLC0415

        await alerts.tell_admins(new, now)
    return {"unresolved_disputes": len(stale), "new_alerts": new}


async def failed_logins(user_id: uuid.UUID, now: datetime) -> int:
    """`auth.failed_logins` (D274): one open alert per locked account, refreshed by later locks.
    Raised by a job queued after the sign-in answered, so it never changes the answer or its
    timing. Returns 1 when the alert is new."""
    async with _system() as db:
        _a, created = await raise_alert(
            db, type_="auth.failed_logins", severity=AlertSeverity.MEDIUM, entity_type="user",
            entity_id=user_id,
            message="An account was locked after repeated failed sign-ins.",
            details={}, now=now,
        )  # fmt: skip
        await db.commit()
    if created:
        from app.services import alerts  # noqa: PLC0415

        await alerts.tell_admins(1, now)
    return int(created)
