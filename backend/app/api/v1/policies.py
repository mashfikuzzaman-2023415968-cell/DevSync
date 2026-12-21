"""Public policy pages and a person's acceptances (§25.4). The documents need no sign-in."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response

from app.api.deps import DbSession, acting, rate_limit
from app.core.auth_middleware import client_ip
from app.core.fair_work_types import PolicyKind
from app.schemas.common import error_responses
from app.schemas.policies import PolicyAcceptIn, PolicyDocumentOut, PolicyList, PolicyStatusOut
from app.services import policies as svc
from app.services.context import Ctx

router = APIRouter(tags=["policies"])
VersionPath = Annotated[int, Path(ge=1, le=1_000_000)]
Signed = Annotated[Ctx, Depends(acting("policy.accept"))]

EX_VERSION = {
    "kind": "RIGHTS_POLICY",
    "version": 1,
    "title": "Worker & Client Rights, Responsibilities and Dispute Resolution Policy",
    "summary_of_changes": "",
    "material": True,
    "published_at": "2026-12-21T06:00:00Z",
    "effective_at": "2026-12-21T06:00:00Z",
    "current": True,
    "legal_review": "PENDING",
}
EX_POLICY = {
    **EX_VERSION,
    "sections": [
        {
            "id": "2.5",
            "heading": "Right to a fair process",
            "blocks": [{"type": "p", "text": "Everyone may answer before a decision is made."}],
        }
    ],
    "sha256": "0" * 64,
    "legal_reviewed_at": None,
    "versions": [1],
}
EX_LIST = {
    "items": [EX_VERSION],
    "acceptance": [
        {
            "role": "CLIENT",
            "policy": "I have read and understood the policy.",
            "acknowledgement": "As a client, I acknowledge:",
            "items": [{"key": "payment", "text": "My payment responsibilities."}],
        }
    ],
}
EX_STATUS = {
    "satisfied": True,
    "required": [],
    "upcoming": [],
    "acceptances": [
        {
            "kind": "RIGHTS_POLICY",
            "version": 1,
            "title": EX_VERSION["title"],
            "role": "CLIENT",
            "accepted_at": "2026-12-21T06:00:00Z",
        }
    ],
}
VERSIONS = {"RIGHTS_POLICY": 1, "TERMS_OF_USE": 1, "PRIVACY_NOTICE": 1}


def _ok(example: object, *errors: int) -> dict[int | str, dict[str, object]]:
    return {
        200: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/policies",
    summary="Current policies and the words to accept",
    response_model=PolicyList,
    responses=_ok(EX_LIST, 429),
)
async def list_policies(db: DbSession) -> PolicyList:
    """The current version of each document, and the text of the acceptance boxes per role."""
    return await svc.current_list(db)


@router.get(
    "/policies/{kind}",
    summary="A policy's current version",
    response_model=PolicyDocumentOut,
    responses=_ok(EX_POLICY, 404, 422, 429),
)
async def current_policy(kind: PolicyKind, db: DbSession) -> PolicyDocumentOut:
    return await svc.read(db, kind)


@router.get(
    "/policies/{kind}/versions/{version}",
    summary="One published version of a policy",
    response_model=PolicyDocumentOut,
    responses=_ok(EX_POLICY, 404, 422, 429),
)
async def policy_version(
    kind: PolicyKind, version: VersionPath, db: DbSession
) -> PolicyDocumentOut:
    """Older versions stay readable for ever."""
    return await svc.read(db, kind, version)


@router.get(
    "/policies/{kind}/versions/{version}/download",
    summary="Download a policy as plain text",
    response_class=Response,
    responses={
        200: {
            "description": "A text file with the version, dates and SHA-256 at the top",
            "content": {
                "text/plain": {
                    "schema": {"type": "string"},
                    "example": "Privacy notice\nVersion: 1",
                }
            },
        },
        **error_responses(404, 422, 429),
    },
)
async def download_policy(kind: PolicyKind, version: VersionPath, db: DbSession) -> Response:
    name, text = await svc.download(db, kind, version)
    return Response(
        text,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/me/policy-status",
    summary="What I accepted and what I still have to",
    response_model=PolicyStatusOut,
    responses=_ok(EX_STATUS, 401, 403, 404, 429),
)
async def policy_status(ctx: Signed) -> PolicyStatusOut:
    return await svc.status(ctx)


@router.post(
    "/me/policy-acceptances",
    summary="Accept the policies",
    response_model=PolicyStatusOut,
    responses=_ok(EX_STATUS, 401, 403, 404, 409, 422, 429),
    openapi_extra={
        "requestBody": {
            "content": {
                "application/json": {
                    "example": {"versions": VERSIONS, "accept_policy": True, "accept_role": True}
                }
            }
        }
    },
    dependencies=[Depends(rate_limit("policy_acceptance"))],
)
async def accept_policies(body: PolicyAcceptIn, request: Request, ctx: Signed) -> PolicyStatusOut:
    """The versions that were on the page: 409 `POLICY_VERSION_OUTDATED` when one isn't current
    any more. A published version may be accepted before it takes effect."""
    return await svc.accept(
        ctx, body, ip=client_ip(request.scope), user_agent=request.headers.get("user-agent")
    )
