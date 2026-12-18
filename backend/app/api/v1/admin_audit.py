"""The audit log for admins (spec §10.2 Admin, §13.5 screen 55; D278). Everyone but a
TOTP-verified admin gets 404 (§14.17). Read-only: the log is append-only."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.api.deps import acting, only_query, rate_limit
from app.schemas.admin_audit import AuditPage, ChainCheck
from app.schemas.common import error_responses
from app.services import admin_audit as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.audit.read"))]
FILTERS = ("action", "actor_id", "entity_type", "entity_id", "from", "to")
Action = Annotated[str | None, Query(max_length=60, pattern=r"^[a-z_.]+$",
                                     description="A prefix, e.g. `dispute.`")]  # fmt: skip
ActorId = Annotated[uuid.UUID | None, Query()]
EntityType = Annotated[str | None, Query(max_length=40, pattern=r"^[a-z_:]+$")]
# No control characters: a NUL can never match and Postgres rejects it (500 → 422).
EntityId = Annotated[str | None, Query(max_length=64, pattern=r"^[^\x00-\x1f\x7f]+$")]
From = Annotated[date | None, Query(alias="from", description="A day in Asia/Dhaka")]
To = Annotated[date | None, Query(alias="to", description="A day in Asia/Dhaka (included)")]
EX_ENTRY = {
    "seq": 4211, "at": "2026-12-05T06:00:00Z", "action": "dispute.resolve",
    "actor_id": "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f", "actor": "Tahmid Rahman",
    "actor_role": "ADMIN", "entity_type": "dispute",
    "entity_id": "3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b", "before": {"status": "UNDER_REVIEW"},
    "after": {"status": "RESOLVED", "outcome": "PARTIAL"}, "request_id": "req_abc",
}  # fmt: skip


@router.get(
    "/audit",
    summary="The audit log",
    response_model=AuditPage,
    responses={
        200: {
            "content": {"application/json": {"example": {"items": [EX_ENTRY], "next_cursor": None}}}
        },
        **error_responses(400, 401, 403, 404, 422, 429),
    },
    dependencies=[Depends(rate_limit("admin")), Depends(only_query(*FILTERS, "cursor"))],
)
async def list_audit(
    ctx: Reader,
    *,
    action: Action = None,
    actor_id: ActorId = None,
    entity_type: EntityType = None,
    entity_id: EntityId = None,
    date_from: From = None,
    date_to: To = None,
    cursor: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
) -> AuditPage:
    """Newest first, 50 a page; `cursor` continues from an entry's `seq`."""
    f = svc.AuditFilters(action=action, actor_id=actor_id, entity_type=entity_type,
                         entity_id=entity_id, date_from=date_from, date_to=date_to)  # fmt: skip
    return await svc.entries(ctx, f, cursor)


@router.get(
    "/audit.csv",
    summary="The audit log as CSV",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/csv": {"schema": {"type": "string"}}}},
        **error_responses(400, 401, 403, 404, 422, 429),
    },
    dependencies=[Depends(rate_limit("admin")), Depends(only_query(*FILTERS))],
)
async def audit_csv(
    ctx: Reader,
    *,
    action: Action = None,
    actor_id: ActorId = None,
    entity_type: EntityType = None,
    entity_id: EntityId = None,
    date_from: From = None,
    date_to: To = None,
) -> StreamingResponse:
    """The same filters, newest first, at most 10,000 rows; spreadsheet-safe cells."""
    f = svc.AuditFilters(action=action, actor_id=actor_id, entity_type=entity_type,
                         entity_id=entity_id, date_from=date_from, date_to=date_to)  # fmt: skip
    lines = await svc.entries_csv(ctx, f)
    return StreamingResponse(
        lines,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="devsync-audit.csv"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/audit/verify",
    summary="Check the audit hash chain",
    response_model=ChainCheck,
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "intact": True,
                        "rows": 9005,
                        "first_broken_seq": None,
                        "checked_at": "2026-12-06T06:00:00Z",
                    }
                }
            }
        },
        **error_responses(401, 403, 404, 429),
    },
    dependencies=[Depends(rate_limit("admin"))],
)
async def verify(ctx: Reader) -> ChainCheck:
    """Recomputes every row's hash from the first: intact, or the first broken row."""
    return await svc.check(ctx)
