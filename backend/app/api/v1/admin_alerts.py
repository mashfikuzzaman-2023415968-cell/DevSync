"""Platform alerts for admins (spec §10.2 Admin, §13.5 screen 48; D190, D274). Everyone but a
TOTP-verified admin gets 404 (§14.17). Resolving needs a reason, not a step-up."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import acting, only_query, rate_limit
from app.schemas.admin_alerts import (
    AlertDetail,
    AlertList,
    AlertSeverityName,
    AlertStatusName,
    ResolveAlertIn,
)
from app.schemas.common import error_responses
from app.services import admin_alerts as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.alert.read"))]
Resolver = Annotated[Ctx, Depends(acting("admin.alert.resolve"))]
_A = "6c8e0a2b-4d6f-4a1c-9e3b-5d7f9a1c3e5b"
EX_ALERT = {
    "id": _A, "type": "dispute.unresolved", "severity": "MEDIUM", "status": "OPEN",
    "entity_type": "dispute", "entity_id": "3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b",
    "message": "A dispute has been open for more than 7 days.",
    "created_at": "2026-12-05T06:00:00Z", "last_seen_at": "2026-12-06T06:00:00Z",
}  # fmt: skip
EX_DETAIL = {
    "alert": EX_ALERT, "details": {"days_open": 8},
    "link": "/admin/disputes/3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b",
    "resolved_by": None, "resolved_at": None, "resolution_reason": None,
}  # fmt: skip


def _ok(example: object, *errors: int) -> dict[int | str, dict[str, object]]:
    return {
        200: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/alerts",
    summary="Platform alerts",
    response_model=AlertList,
    responses=_ok(
        {"items": [EX_ALERT], "open_by_severity": {"MEDIUM": 1}, "total": 1, "next_cursor": None},
        400,
        401,
        403,
        404,
        422,
        429,
    ),
    dependencies=[
        Depends(rate_limit("admin")),
        Depends(only_query("status", "severity", "type", "from", "to", "cursor")),
    ],
)
async def list_alerts(
    ctx: Reader,
    *,
    status: Annotated[AlertStatusName | None, Query()] = None,
    severity: Annotated[AlertSeverityName | None, Query()] = None,
    type_: Annotated[str | None, Query(alias="type", pattern=r"^[a-z_.]{1,60}$")] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> AlertList:
    """Open ones first by severity (critical first), newest first within a severity; no
    `status` lists both. `from` and `to` are whole days in Asia/Dhaka (both included)."""
    return await svc.list_alerts(ctx, status=status, severity=severity, type_=type_,
                                 date_from=date_from, date_to=date_to, cursor=cursor)  # fmt: skip


@router.get(
    "/alerts/{alert_id}",
    summary="A platform alert",
    response_model=AlertDetail,
    responses=_ok(EX_DETAIL, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_alert(alert_id: uuid.UUID, ctx: Reader) -> AlertDetail:
    """What was found, its details and a link to what it is about."""
    return await svc.alert_detail(ctx, alert_id)


@router.post(
    "/alerts/{alert_id}/resolve",
    summary="Resolve a platform alert",
    response_model=AlertDetail,
    responses=_ok(
        {**EX_DETAIL, "alert": {**EX_ALERT, "status": "RESOLVED"}}, 401, 403, 404, 409, 422, 429
    ),
    openapi_extra={
        "requestBody": {
            "content": {
                "application/json": {
                    "example": {
                        "reason": "Decided today; the parties were waiting on a bank statement."
                    }
                }
            }
        }
    },
    dependencies=[Depends(rate_limit("admin"))],
)
async def resolve_alert(alert_id: uuid.UUID, body: ResolveAlertIn, ctx: Resolver) -> AlertDetail:
    """Reason 20–2000. If the problem is still there, the next check opens a new alert."""
    return await svc.resolve(ctx, alert_id, body.reason)
