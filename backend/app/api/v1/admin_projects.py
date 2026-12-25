"""Projects for admins (spec §10.2 Admin, §13.5 screen 45; D276, D303). Everyone but a
TOTP-verified admin gets 404 (§14.17). Cancelling needs a step-up and an `Idempotency-Key`; a
project whose work is on is refused (409) while something is waiting on someone, and the message
says what to finish first."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query

from app.api.deps import acting, only_query, rate_limit
from app.schemas.admin_projects import (
    AdminCancelIn,
    AdminProjectDetail,
    AdminProjectList,
    CancelOut,
    ProjectStatusName,
)
from app.schemas.common import error_responses
from app.services import admin_projects as svc
from app.services import project_cancel
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.project.read"))]
Canceller = Annotated[Ctx, Depends(acting("admin.project.cancel"))]
IdempotencyKey = Annotated[
    uuid.UUID,
    Header(alias="Idempotency-Key", description="A UUID per cancellation; a repeat returns it."),
]
_P = "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a"
EX_ITEM = {
    "id": _P, "title": "Inventory dashboard", "client": "Rahim Uddin", "status": "IN_PROGRESS",
    "budget_paisa": 12000000, "team_size": 3, "open_disputes": 0,
    "created_at": "2026-11-20T06:00:00Z",
}  # fmt: skip
EX_DETAIL = {
    "project": EX_ITEM, "client_id": "7c5f8e0a-3b9d-4e1f-8a2b-5c6d7e8f9a0b",
    "start_date": "2026-11-25", "deadline_days": 30, "cancel_reason": None,
    "cancelled_at": None, "on_hold_since": None,
    "team": [{"user_id": "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f", "name": "Arif Hossain",
              "skill": "React", "status": "ACTIVE", "is_lead": True}],
    "milestones": [{"id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d", "name": "Inventory API",
                    "status": "ACTIVE", "payment_stage": "IN_ESCROW", "escrow_status": "FUNDED",
                    "amount_paisa": 2280000}],
    "disputes": [], "released_paisa": 0, "committed_paisa": 2280000,
    "bonus_remaining_paisa": 0, "can_cancel": True, "cannot_cancel_reason": None,
}  # fmt: skip
EX_REASON = {"reason": "The client's company closed; nothing more can be delivered."}
EX_CANCEL = {
    "project_id": _P, "status": "CANCELLED", "refunded_milestones": 2,
    "refunded_paisa": 4560000, "disputes": ["3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b"],
    "bonus_returned_paisa": 0, "team_released": False,
}  # fmt: skip


def _ok(example: object, *errors: int) -> dict[int | str, dict[str, object]]:
    return {
        200: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/projects",
    summary="Search projects",
    response_model=AdminProjectList,
    responses=_ok(
        {"items": [EX_ITEM], "total": 1, "next_cursor": None}, 400, 401, 403, 404, 422, 429
    ),
    dependencies=[Depends(rate_limit("admin")), Depends(only_query("q", "status", "cursor"))],
)
async def list_projects(
    ctx: Reader,
    q: Annotated[
        str | None, Query(max_length=100, description="Title", pattern=r"^[^\x00-\x1f\x7f]*$")
    ] = None,
    status: Annotated[ProjectStatusName | None, Query()] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> AdminProjectList:
    """Newest first, 25 a page, with each project's open disputes."""
    return await svc.list_projects(ctx, q=q, status=status, cursor=cursor)


@router.get(
    "/projects/{project_id}",
    summary="A project",
    response_model=AdminProjectDetail,
    responses=_ok(EX_DETAIL, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_project(project_id: uuid.UUID, ctx: Reader) -> AdminProjectDetail:
    """Read-only: client, team, milestones with their escrow, disputes, money totals, and
    whether it can be cancelled now."""
    return await svc.project_detail(ctx, project_id)


@router.post(
    "/projects/{project_id}/cancel",
    summary="Cancel a project",
    response_model=CancelOut,
    responses=_ok(EX_CANCEL, 401, 403, 404, 409, 422, 429),
    openapi_extra={
        "requestBody": {
            "content": {
                "application/json": {
                    "example": {
                        "reason": "The client's company closed; nothing more can be delivered."
                    }
                }
            }
        }
    },
    dependencies=[Depends(rate_limit("admin"))],
)
async def cancel_project(
    project_id: uuid.UUID, body: AdminCancelIn, ctx: Canceller, idempotency_key: IdempotencyKey
) -> CancelOut:
    """Step-up required; reason 20–500. Before the work starts it is free (§8). While it is on:
    un-started funded milestones are refunded, each active one is frozen and goes to an admin
    as a dispute, the bonus pool goes back, and the team is released once the last such case is
    decided (D276)."""
    return await project_cancel.cancel(ctx, project_id, body.reason, str(idempotency_key))
