"""Milestone submissions and review (spec §10.2 Milestones; D185, D196)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.api.deps import acting
from app.schemas.common import error_responses
from app.schemas.money import (
    EX_APPROVAL,
    EX_SUBMISSION,
    ApprovalOut,
    ApproveIn,
    ChangesIn,
    SubmissionOut,
    SubmitIn,
)
from app.services import submissions as svc
from app.services.context import Ctx

router = APIRouter(tags=["money"])

Lead = Annotated[Ctx, Depends(acting("milestone.submit"))]
Reviewer = Annotated[Ctx, Depends(acting("milestone.review"))]
Reader = Annotated[Ctx, Depends(acting("payments.read"))]
IdempotencyKey = Annotated[
    uuid.UUID,
    Header(alias="Idempotency-Key", description="A UUID per intent; a repeat returns the stored "
           "response, the same key with another body is 409 (§10.1)."),
]  # fmt: skip


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/milestones/{milestone_id}/submissions",
    summary="A milestone's submissions",
    response_model=list[SubmissionOut],
    responses=_ok([EX_SUBMISSION], 401, 403, 404, 422, 429),
)
async def history(milestone_id: uuid.UUID, ctx: Reader) -> list[SubmissionOut]:
    """Every round, newest first, with its decision (participants and admins)."""
    return await svc.history(ctx, milestone_id)


@router.post(
    "/milestones/{milestone_id}/submissions",
    summary="Submit a milestone (the lead)",
    status_code=201,
    response_model=SubmissionOut,
    responses=_ok(EX_SUBMISSION, 401, 403, 404, 409, 422, 429, code=201),
)
async def submit(milestone_id: uuid.UUID, body: SubmitIn, ctx: Lead) -> SubmissionOut:
    """For review by the client; it approves itself automatically after 7 days unless the client
    decides first. Unfinished tasks don't block it."""
    return await svc.submit(ctx, milestone_id, body)


@router.post(
    "/submissions/{submission_id}/approve",
    summary="Approve and release payment (the client)",
    response_model=ApprovalOut,
    responses=_ok(EX_APPROVAL, 400, 401, 403, 404, 409, 422, 429),
)
async def approve(
    submission_id: uuid.UUID, body: ApproveIn, ctx: Reviewer, idempotency_key: IdempotencyKey
) -> ApprovalOut:
    """Rate the work (1–5 stars) and pay the team from the milestone's escrow, by the payment
    policy: on time and good quality can earn a reward from the bonus pool; low quality is paid
    less and the rest comes back to you."""
    return await svc.approve(ctx, submission_id, body, str(idempotency_key))


@router.post(
    "/submissions/{submission_id}/request-changes",
    summary="Request changes (the client)",
    response_model=SubmissionOut,
    responses=_ok(EX_SUBMISSION, 401, 403, 404, 409, 422, 429),
)
async def request_changes(
    submission_id: uuid.UUID, body: ChangesIn, ctx: Reviewer
) -> SubmissionOut:
    """Send the work back with a reason; the team resubmits."""
    return await svc.request_changes(ctx, submission_id, body)
