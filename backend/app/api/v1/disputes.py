"""Disputes for their parties (spec §10.2 Disputes; D189, D212, D266–D269, D292–D295).

Opening (every category), the party or observer view, the evidence by kind, statements and
withdrawal. Admins read and decide cases through `/admin/disputes` (admin_disputes.py)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query

from app.api.deps import acting, only_query, rate_limit
from app.schemas.common import error_responses
from app.schemas.disputes import (
    EX_STATEMENT_IN,
    DisputeEvidenceOut,
    DisputeList,
    DisputeView,
    EvidenceKindName,
    StatementIn,
    StatementOut,
)
from app.schemas.money import EX_DISPUTE, DisputeIn, DisputeOut
from app.services import disputes as svc
from app.services.context import Ctx

router = APIRouter(tags=["disputes"])

Opener = Annotated[Ctx, Depends(acting("dispute.open"))]
Reader = Annotated[Ctx, Depends(acting("dispute.read"))]
Mine = Annotated[Ctx, Depends(acting("dispute.mine"))]
Speaker = Annotated[Ctx, Depends(acting("dispute.statement"))]
Withdrawer = Annotated[Ctx, Depends(acting("dispute.withdraw"))]
Cursor = Annotated[str | None, Query(max_length=200, description="From the previous page")]
IdempotencyKey = Annotated[
    uuid.UUID,
    Header(
        alias="Idempotency-Key",
        description="A UUID per intent; a withdrawal can release money (D295).",
    ),
]

EX_VIEW = {
    "view": "PARTY", "id": EX_DISPUTE["id"], "project_id": EX_DISPUTE["project_id"],
    "project_title": "Inventory dashboard", "milestone_id": EX_DISPUTE["milestone_id"],
    "milestone_name": "Inventory API", "review_id": None, "category": "PAYMENT_SPLIT",
    "status": "EVIDENCE", "origin": "PARTY", "side": "OPENER", "opener": "Imran Kabir",
    "respondent": "Arif Hossain", "subject": None,
    "claim": "I finished the stock screens; the split leaves me far too little.",
    "requested_outcome": "A different split", "evidence_deadline": "2026-12-07T06:00:00Z",
    "statements": [], "statements_left": 20,
    "evidence": [{"kind": "SPLIT", "captured": True, "total": 1, "truncated": False}],
    "outcome": None, "your_amount_paisa": None, "blocks_project": False,
    "can_post_statement": True, "can_withdraw": True,
    "created_at": "2026-12-04T06:00:00Z", "server_time": "2026-12-04T07:00:00Z",
}  # fmt: skip


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.post(
    "/disputes",
    summary="Open a dispute",
    status_code=201,
    response_model=DisputeOut,
    responses=_ok(EX_DISPUTE, 401, 403, 404, 409, 422, 429, code=201),
    dependencies=[Depends(rate_limit("dispute"))],
)
async def open_dispute(body: DisputeIn, ctx: Opener) -> DisputeOut:
    """The client disputes a milestone in review; a member objects to a split; the reviewee
    disputes a revealed review; the client or lead raises a member who left (the project pauses);
    the client or a member raises anything else, with or without a milestone. The evidence is
    captured now and the parties have 72 hours for statements. Five a day."""
    return await svc.open_dispute(ctx, body)


@router.get(
    "/me/disputes",
    summary="My disputes",
    response_model=DisputeList,
    responses=_ok(
        {"items": [], "open_count": 0, "next_cursor": None}, 400, 401, 403, 404, 422, 429
    ),
    dependencies=[Depends(only_query("cursor"))],
)
async def my_disputes(ctx: Mine, cursor: Cursor = None) -> DisputeList:
    """Cases you are a party to, and (clients) every case on your projects; newest first."""
    return await svc.my_disputes(ctx, cursor)


@router.get(
    "/projects/{project_id}/disputes",
    summary="A project's disputes",
    response_model=DisputeList,
    responses=_ok(
        {"items": [], "open_count": 0, "next_cursor": None}, 400, 401, 403, 404, 422, 429
    ),
    dependencies=[Depends(only_query("cursor"))],
)
async def project_disputes(
    project_id: uuid.UUID, ctx: Reader, cursor: Cursor = None
) -> DisputeList:
    """For the project's participants (the workspace's Disputes tab)."""
    return await svc.project_disputes(ctx, project_id, cursor)


@router.get(
    "/disputes/{dispute_id}",
    summary="A dispute",
    response_model=DisputeView,
    responses=_ok(EX_VIEW, 401, 403, 404, 422, 429),
)
async def get_dispute(dispute_id: uuid.UUID, ctx: Reader) -> DisputeView:
    """The parties' view (claim, statements, evidence tabs), or the observer view for the
    project's other participants (category, state, outcome and reason)."""
    return await svc.get_dispute(ctx, dispute_id)


@router.get(
    "/disputes/{dispute_id}/evidence/{kind}",
    summary="A dispute's evidence of one kind",
    response_model=DisputeEvidenceOut,
    responses=_ok(
        {
            "kind": "SPLIT",
            "as_of": "2026-12-04T06:00:00Z",
            "source": "OPENING",
            "total": 0,
            "truncated": False,
            "note": None,
            "items": [],
        },
        401,
        403,
        404,
        422,
        429,
    ),
)
async def get_evidence(
    dispute_id: uuid.UUID, kind: Annotated[EvidenceKindName, Path()], ctx: Reader
) -> DisputeEvidenceOut:
    """As captured when the dispute opened, reduced for the parties."""
    return await svc.get_evidence(ctx, dispute_id, kind)


@router.post(
    "/disputes/{dispute_id}/statements",
    summary="Add a statement",
    status_code=201,
    response_model=StatementOut,
    responses={
        201: {
            "content": {
                "application/json": {
                    "example": {
                        "id": "4a3b2c1d-0e9f-4a8b-9c7d-6e5f4a3b2c1d",
                        "author": "Imran Kabir",
                        "side": "OPENER",
                        "mine": True,
                        "body": EX_STATEMENT_IN["body"],
                        "file_ids": [],
                        "created_at": "2026-12-04T07:00:00Z",
                    }
                }
            }
        },
        **error_responses(401, 403, 404, 409, 422, 429),
    },
    dependencies=[Depends(rate_limit("api_authenticated"))],
)
async def add_statement(dispute_id: uuid.UUID, body: StatementIn, ctx: Speaker) -> StatementOut:
    """A party, while the evidence window is open; up to 20 each and ten project files."""
    return await svc.add_statement(ctx, dispute_id, body)


@router.post(
    "/disputes/{dispute_id}/withdraw",
    summary="Withdraw a dispute",
    response_model=DisputeOut,
    responses=_ok({**EX_DISPUTE, "status": "WITHDRAWN"}, 401, 403, 404, 409, 422, 429),
)
async def withdraw(
    dispute_id: uuid.UUID, ctx: Withdrawer, idempotency_key: IdempotencyKey
) -> DisputeOut:
    """The person who opened it, before an admin takes it: everything it held goes back as it
    was (a split gets a fresh objection window)."""
    return await svc.withdraw(ctx, dispute_id, str(idempotency_key))
