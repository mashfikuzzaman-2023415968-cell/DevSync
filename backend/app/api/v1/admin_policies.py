"""Policies for admins (screen 57, §25.4.1). Everyone but a TOTP-verified admin gets 404.
Publishing and recording the legal review need a step-up."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import acting, rate_limit
from app.api.v1.policies import EX_POLICY, EX_VERSION
from app.schemas.common import error_responses
from app.schemas.policies import (
    AdminPolicyList,
    AdminPolicyOut,
    LegalReviewIn,
    PolicyDraftIn,
    PolicyEditIn,
    PolicyPublishIn,
)
from app.services import admin_policies as svc
from app.services.context import Ctx

router = APIRouter(
    prefix="/admin/policies", tags=["admin"], dependencies=[Depends(rate_limit("admin"))]
)
Reader = Annotated[Ctx, Depends(acting("admin.policy.read"))]
Writer = Annotated[Ctx, Depends(acting("admin.policy.update"))]

EX_ROW = {
    **EX_VERSION,
    "id": "5f0c2b7e-3d4a-4e8b-9c1d-2a3b4c5d6e7f",
    "version": 2,
    "status": "DRAFT",
    "published_at": None,
    "effective_at": None,
    "current": False,
    "legal_review_note": None,
    "legal_reviewed_at": None,
    "accepted_count": 0,
    "updated_at": "2026-12-21T06:00:00Z",
}
EX_FULL = {**EX_ROW, "sections": EX_POLICY["sections"], "sha256": "0" * 64}


def _ok(example: object, *errors: int, status: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        status: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


def _body(example: object) -> dict[str, object]:
    return {"requestBody": {"content": {"application/json": {"example": example}}}}


@router.get(
    "",
    summary="Every version of every policy",
    response_model=AdminPolicyList,
    responses=_ok({"items": [EX_ROW], "min_notice_days": 14}, 401, 403, 404, 429),
)
async def list_versions(ctx: Reader) -> AdminPolicyList:
    return await svc.listing(ctx)


@router.post(
    "",
    summary="Start a draft",
    status_code=201,
    response_model=AdminPolicyOut,
    responses=_ok(EX_FULL, 401, 403, 404, 409, 422, 429, status=201),
    openapi_extra=_body({"kind": "RIGHTS_POLICY"}),
)
async def create_draft(body: PolicyDraftIn, ctx: Writer) -> AdminPolicyOut:
    """Copied from the latest version. 409 while the document already has a draft."""
    return await svc.create_draft(ctx, body)


@router.get(
    "/{document_id}",
    summary="One version with its text",
    response_model=AdminPolicyOut,
    responses=_ok(EX_FULL, 401, 403, 404, 422, 429),
)
async def get_version(document_id: uuid.UUID, ctx: Reader) -> AdminPolicyOut:
    return await svc.one(ctx, document_id)


@router.patch(
    "/{document_id}",
    summary="Save a draft",
    response_model=AdminPolicyOut,
    responses=_ok(EX_FULL, 401, 403, 404, 409, 422, 429),
    openapi_extra=_body(
        {
            "title": EX_VERSION["title"],
            "sections": EX_POLICY["sections"],
            "summary_of_changes": "Section 2.5 names the appeal period.",
            "updated_at": "2026-12-21T06:00:00Z",
        }
    ),
)
async def save_draft(document_id: uuid.UUID, body: PolicyEditIn, ctx: Writer) -> AdminPolicyOut:
    """409 for a published version, or when another admin saved the draft first."""
    return await svc.edit(ctx, document_id, body)


@router.post(
    "/{document_id}/publish",
    summary="Publish a draft",
    response_model=AdminPolicyOut,
    responses=_ok(EX_FULL, 401, 403, 404, 409, 422, 429),
    openapi_extra=_body({"material": True, "effective_at": "2027-01-10T00:00:00+06:00"}),
)
async def publish(document_id: uuid.UUID, body: PolicyPublishIn, ctx: Writer) -> AdminPolicyOut:
    """Step-up required. A material change needs the notice period and a new acceptance."""
    return await svc.publish(ctx, document_id, body)


@router.post(
    "/{document_id}/legal-review",
    summary="Record the legal review",
    response_model=AdminPolicyOut,
    responses=_ok(EX_FULL, 401, 403, 404, 409, 422, 429),
    openapi_extra=_body({"note": "Reviewed by an advocate of the Dhaka bar on 4 January 2027."}),
)
async def legal_review(document_id: uuid.UUID, body: LegalReviewIn, ctx: Writer) -> AdminPolicyOut:
    """Step-up required; recorded once per version."""
    return await svc.legal_review(ctx, document_id, body)
