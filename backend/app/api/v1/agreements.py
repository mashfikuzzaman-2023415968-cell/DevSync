"""Project agreements, plan changes and the payment timeline (spec §25.5, §25.10)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, status

from app.api.deps import acting
from app.schemas.agreements import (
    EX_AGREEMENT,
    EX_VERSIONS,
    AgreementAcceptIn,
    AgreementEditIn,
    AgreementOut,
    AgreementVersions,
)
from app.schemas.common import error_responses
from app.schemas.payment_timeline import EX_TIMELINE, PaymentTimeline
from app.schemas.plan_changes import (
    EX_PLAN_CHANGE,
    PlanChangeAnswerIn,
    PlanChangeIn,
    PlanChangeOut,
    PlanChanges,
)
from app.services import agreements, payment_timeline, plan_changes
from app.services.context import Ctx

router = APIRouter(tags=["agreements"])

Reader = Annotated[Ctx, Depends(acting("agreement.read"))]
Accepter = Annotated[Ctx, Depends(acting("agreement.accept"))]
Editor = Annotated[Ctx, Depends(acting("agreement.edit"))]
Participant = Annotated[Ctx, Depends(acting("workspace.read"))]
Proposer = Annotated[Ctx, Depends(acting("plan_change.propose"))]
Answerer = Annotated[Ctx, Depends(acting("plan_change.answer"))]
MoneyReader = Annotated[Ctx, Depends(acting("payments.read"))]
VersionPath = Annotated[int, Path(ge=1, le=1_000_000)]
IfMatch = Annotated[int | None, Header(alias="If-Match", description="Project version")]
IdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", description="A UUID; a repeat returns the first answer."),
]


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


ANSWER = _ok({**EX_PLAN_CHANGE, "status": "APPROVED"}, 400, 401, 403, 404, 409, 422, 429)


@router.get(
    "/projects/{project_id}/agreement",
    summary="The project's current agreement",
    response_model=AgreementOut,
    responses=_ok(EX_AGREEMENT, 401, 403, 404, 422, 429),
)
async def read_agreement(project_id: uuid.UUID, ctx: Reader) -> AgreementOut:
    """The client, the members, admins, and a developer who can bid on the project or is invited.
    A bidder isn't told who accepted it."""
    return await agreements.read(ctx, project_id)


@router.patch(
    "/projects/{project_id}/agreement",
    summary="Change the agreement while bidding is open (client)",
    response_model=AgreementOut,
    responses=_ok(EX_AGREEMENT, 401, 403, 404, 409, 422, 429),
)
async def edit_agreement(
    project_id: uuid.UUID, body: AgreementEditIn, ctx: Editor, if_match: IfMatch = None
) -> AgreementOut:
    """Writes a new version with the client's acceptance and tells the bidders. 422 when nothing
    would change; 409 once bidding is over."""
    return await agreements.edit(ctx, project_id, body, if_match)


@router.get(
    "/projects/{project_id}/agreement/versions",
    summary="The agreement's versions and what changed",
    response_model=AgreementVersions,
    responses=_ok(EX_VERSIONS, 401, 403, 404, 422, 429),
)
async def agreement_versions(project_id: uuid.UUID, ctx: Reader) -> AgreementVersions:
    """Newest first. A bidder sees the current version only."""
    return await agreements.versions(ctx, project_id)


@router.get(
    "/projects/{project_id}/agreement/versions/{version}",
    summary="One version of the agreement",
    response_model=AgreementOut,
    responses=_ok(EX_AGREEMENT, 401, 403, 404, 422, 429),
)
async def agreement_version(
    project_id: uuid.UUID, version: VersionPath, ctx: Reader
) -> AgreementOut:
    return await agreements.read(ctx, project_id, version)


@router.post(
    "/projects/{project_id}/agreement/accept",
    summary="Accept the current agreement (client and members)",
    response_model=AgreementOut,
    responses=_ok(EX_AGREEMENT, 401, 403, 404, 409, 422, 429),
)
async def accept_agreement(
    project_id: uuid.UUID, body: AgreementAcceptIn, ctx: Accepter
) -> AgreementOut:
    """409 `VERSION_CONFLICT` when a newer version exists. Accepting twice changes nothing."""
    return await agreements.accept(ctx, project_id, body.version)


@router.get(
    "/projects/{project_id}/plan-changes",
    summary="The project's plan changes",
    response_model=PlanChanges,
    responses=_ok(
        {"items": [EX_PLAN_CHANGE], "can_propose": False, "why_not": None}, 401, 403, 404, 422, 429
    ),
)
async def list_plan_changes(project_id: uuid.UUID, ctx: Participant) -> PlanChanges:
    """Newest first, for the client, the members and admins."""
    return await plan_changes.listing(ctx, project_id)


@router.post(
    "/projects/{project_id}/plan-changes",
    summary="Propose a plan change (client or lead)",
    status_code=status.HTTP_201_CREATED,
    response_model=PlanChangeOut,
    responses=_ok(EX_PLAN_CHANGE, 401, 403, 404, 409, 422, 429, code=201),
)
async def propose_plan_change(
    project_id: uuid.UUID, body: PlanChangeIn, ctx: Proposer
) -> PlanChangeOut:
    """More work and time on a milestone, or a new milestone with its own price. The other side
    has three working days; one request waits at a time and at most 5 are made a day."""
    return await plan_changes.propose(ctx, project_id, body)


@router.post(
    "/plan-changes/{change_id}/approve",
    summary="Approve a plan change (the other side)",
    response_model=PlanChangeOut,
    responses=ANSWER,
)
async def approve_plan_change(
    change_id: uuid.UUID,
    body: PlanChangeAnswerIn,
    ctx: Answerer,
    idempotency_key: IdempotencyKey = None,
) -> PlanChangeOut:
    """Changes the plan and writes the agreement's next version, accepted by both sides."""
    return await plan_changes.approve(ctx, change_id, body, idempotency_key)


@router.post(
    "/plan-changes/{change_id}/reject",
    summary="Reject a plan change (the other side)",
    response_model=PlanChangeOut,
    responses=ANSWER,
)
async def reject_plan_change(
    change_id: uuid.UUID,
    body: PlanChangeAnswerIn,
    ctx: Answerer,
    idempotency_key: IdempotencyKey = None,
) -> PlanChangeOut:
    """The agreement stays as it is."""
    return await plan_changes.reject(ctx, change_id, body, idempotency_key)


@router.post(
    "/plan-changes/{change_id}/withdraw",
    summary="Withdraw a plan change (the side that proposed it)",
    response_model=PlanChangeOut,
    responses=ANSWER,
)
async def withdraw_plan_change(
    change_id: uuid.UUID, ctx: Answerer, idempotency_key: IdempotencyKey = None
) -> PlanChangeOut:
    return await plan_changes.withdraw(ctx, change_id, idempotency_key)


@router.get(
    "/projects/{project_id}/payments/timeline",
    summary="The project's payment timeline",
    response_model=PaymentTimeline,
    responses=_ok(EX_TIMELINE, 401, 403, 404, 422, 429),
)
async def payments_timeline(project_id: uuid.UUID, ctx: MoneyReader) -> PaymentTimeline:
    """Every amount, submission, approval, payment, refund and freeze with its time and ledger
    transaction. A member who isn't the lead sees only what was paid to them."""
    return await payment_timeline.timeline(ctx, project_id)
