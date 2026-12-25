"""Admin disputes (spec §10.2 Admin, §13.5 screen 49; D268–D271, D291). Everyone but a
TOTP-verified admin gets 404 (§14.17). Resolving needs a step-up and an `Idempotency-Key`; an
admin who is a party to the case gets 403."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Path, Query

from app.api.deps import acting, only_query, rate_limit
from app.core.money_types import DisputeCategory, DisputeStatus
from app.schemas.common import error_responses
from app.schemas.dispute_views import AdminCaseDetail
from app.schemas.disputes import (
    EX_RESOLVE_IN,
    AdminDisputeDetail,
    AdminDisputeList,
    DisputeEvidenceOut,
    EvidenceKindName,
    PreviewOut,
    ResolveIn,
)
from app.services import dispute_outcomes as svc
from app.services import dispute_views
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.dispute.read"))]
Decider = Annotated[Ctx, Depends(acting("admin.dispute.resolve"))]
IdempotencyKey = Annotated[
    uuid.UUID,
    Header(alias="Idempotency-Key", description="A UUID per decision; a repeat returns it."),
]
_D = "3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b"
_P = "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a"
EX_ITEM = {
    "id": _D, "project_id": _P, "project_title": "Inventory dashboard",
    "milestone_name": "Inventory API", "category": "PAYMENT_SPLIT", "status": "UNDER_REVIEW",
    "origin": "PARTY", "opener": "Imran Kabir", "amount_paisa": 2280000,
    "evidence_deadline": "2026-12-07T06:00:00Z", "created_at": "2026-12-04T06:00:00Z",
}  # fmt: skip
EX_EVIDENCE = {
    "kind": "SUBMISSIONS",
    "as_of": "2026-12-04T06:00:00Z",
    "source": "OPENING",
    "total": 1,
    "truncated": False,
    "note": None,
    "items": [{"round": 1, "description": "Delivered as agreed.", "decision": "DISPUTED"}],
}
EX_DETAIL = {
    **EX_ITEM,
    "project_status": "IN_PROGRESS",
    "milestone_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "milestone_status": "SUBMITTED",
    "review_id": None,
    "respondent": "Arif Hossain",
    "subject": None,
    "claim": "I finished the stock screens; the split leaves me far too little.",
    "requested_outcome": "A different split",
    "escrow_status": "FROZEN",
    "statements": [],
    "evidence": [{"kind": "SPLIT", "captured": True, "total": 1, "truncated": False}],
    "allowed_outcomes": ["NEW_SPLIT"],
    "split_members": [],
    "new_split_note": None,
    "outcome": None,
    "can_decide": True,
    "cannot_decide_reason": None,
    "server_time": "2026-12-07T07:00:00Z",
}
EX_PREVIEW = {
    "outcome": "PARTIAL",
    "postings": [
        {"account": "ESCROW", "user_id": None, "name": "Inventory API", "amount_paisa": -2280000},
        {"account": "MEMBER", "user_id": "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f",
         "name": "Arif Hossain", "amount_paisa": 820800},
        {"account": "MEMBER", "user_id": "6b4e7d9f-2a8c-4d0e-9f1a-4b5c6d7e8f9a",
         "name": "Imran Kabir", "amount_paisa": 547200},
        {"account": "CLIENT", "user_id": "7c5f8e0a-3b9d-4e1f-8a2b-5c6d7e8f9a0b",
         "name": "Rahim Uddin", "amount_paisa": 912000},
    ],
    "changes": [{"entity": "ESCROW", "before": "FROZEN", "after": "PARTIALLY_RELEASED"},
                {"entity": "MILESTONE", "before": "DISPUTED", "after": "PAID"},
                {"entity": "DISPUTE", "before": "UNDER_REVIEW", "after": "RESOLVED"}],
    "released_paisa": 1368000, "refund_paisa": 912000, "preview_hash": "0" * 64,
}  # fmt: skip


def _ok(example: object, *errors: int) -> dict[int | str, dict[str, object]]:
    return {
        200: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/disputes",
    summary="The dispute queue",
    response_model=AdminDisputeList,
    responses=_ok(
        {"items": [EX_ITEM], "total": 1, "next_cursor": None}, 400, 401, 403, 404, 422, 429
    ),
    dependencies=[
        Depends(rate_limit("admin")),
        Depends(only_query("status", "category", "show", "q", "cursor")),
    ],
)
async def list_disputes(  # noqa: PLR0917 - query parameters, passed by name
    ctx: Reader,
    status: Annotated[DisputeStatus | None, Query()] = None,
    category: Annotated[DisputeCategory | None, Query()] = None,
    show: Annotated[
        Literal["MINE", "UNASSIGNED", "SENIOR_REVIEW", "OVERDUE"] | None,
        Query(description="Open cases that need something"),
    ] = None,
    q: Annotated[
        str | None,
        Query(max_length=100, description="Project title", pattern=r"^[^\x00-\x1f\x7f]*$"),
    ] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> AdminDisputeList:
    """Oldest first, so the longest-waiting case is decided first. `status=OPEN` is every case
    not yet decided or withdrawn."""
    return await svc.admin_list(
        ctx, status=status, category=category, show=show, q=q, cursor=cursor
    )


@router.get(
    "/disputes/{dispute_id}",
    summary="A dispute case",
    response_model=AdminCaseDetail,
    responses=_ok({**EX_DETAIL, "process": None}, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_dispute(dispute_id: uuid.UUID, ctx: Reader) -> AdminCaseDetail:
    """The whole case (policy 14.2): claim, statements, offers, evidence, decisions, appeals, notes
    and assignments, the outcomes it allows, and what you may do next."""
    return await dispute_views.admin_case(ctx, dispute_id)


@router.get(
    "/disputes/{dispute_id}/evidence/{kind}",
    summary="A dispute's evidence (admin view)",
    response_model=DisputeEvidenceOut,
    responses=_ok(EX_EVIDENCE, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_evidence(
    dispute_id: uuid.UUID, kind: Annotated[EvidenceKindName, Path()], ctx: Reader
) -> DisputeEvidenceOut:
    """Everything captured at opening, including deleted and edited discussion (D146, D267)."""
    return await svc.admin_evidence(ctx, dispute_id, kind)


@router.post(
    "/disputes/{dispute_id}/preview",
    summary="Preview a decision",
    response_model=PreviewOut,
    responses={
        200: {"content": {"application/json": {"example": EX_PREVIEW}}},
        **error_responses(401, 403, 404, 409, 422, 429),
    },
    openapi_extra={"requestBody": {"content": {"application/json": {"example": EX_RESOLVE_IN}}}},
    dependencies=[Depends(rate_limit("admin"))],
)
async def preview(dispute_id: uuid.UUID, body: ResolveIn, ctx: Reader) -> PreviewOut:
    """Runs the decision in a transaction that is rolled back: who gets what in paisa, and every
    state change. Nothing is written."""
    return await svc.preview(ctx, dispute_id, body)


@router.post(
    "/disputes/{dispute_id}/resolve",
    summary="Decide a dispute",
    response_model=AdminDisputeDetail,
    responses=_ok(
        {**EX_DETAIL, "status": "RESOLVED", "can_decide": False}, 401, 403, 404, 409, 422, 429
    ),
    openapi_extra={"requestBody": {"content": {"application/json": {"example": EX_RESOLVE_IN}}}},
    dependencies=[Depends(rate_limit("admin"))],
)
async def resolve(
    dispute_id: uuid.UUID, body: ResolveIn, ctx: Decider, idempotency_key: IdempotencyKey
) -> AdminDisputeDetail:
    """Step-up required. Send the preview's hash: if anything changed since, 409 PREVIEW_STALE
    and nothing is written. One transaction: the money, the states, the reason (20–2000)."""
    return await svc.resolve(ctx, dispute_id, body, str(idempotency_key))
