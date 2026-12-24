"""The caller's own account (spec §10.2 Me)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.deps import DbSession, acting, app_settings, rate_limit, redis_client, require
from app.core.authz import Principal
from app.core.config import Settings
from app.schemas.auth import MeResponse, MeUpdateRequest
from app.schemas.common import error_responses
from app.schemas.me_data import DeleteAccountIn, ExportStatus
from app.services import account_deletion, data_export
from app.services.auth import account
from app.services.auth.common import AuthDeps
from app.services.context import Ctx

router = APIRouter(tags=["me"])
SettingsDep = Annotated[Settings, Depends(app_settings)]
EXAMPLE = {
    "id": "6f1c3a52-6a3e-4c0e-9d4c-2f1b0b6e2a11",
    "email": "rahim@devsync.local",
    "phone_e164": "+8801712345678",
    "display_name": "Rahim",
    "role": "CLIENT",
    "status": "ACTIVE",
    "email_verified": True,
    "phone_verified": True,
    "totp_enabled": False,
    "totp_verified": False,
    "payment_verified": False,
    "policies_accepted": True,
    "created_at": "2026-10-17T05:00:00Z",
}


@router.get(
    "/me",
    summary="My account",
    response_model=MeResponse,
    responses={
        200: {"content": {"application/json": {"example": EXAMPLE}}},
        **error_responses(401, 403, 404),
    },
)
async def get_me(
    db: DbSession,
    settings: SettingsDep,
    principal: Annotated[Principal, Depends(require("account.read"))],
) -> MeResponse:
    """Works for PENDING accounts too (the verification screen needs it)."""
    return await account.get_me(AuthDeps(db, settings, redis_client()), principal)


@router.patch(
    "/me",
    summary="Update my account basics",
    response_model=MeResponse,
    responses={
        200: {"content": {"application/json": {"example": EXAMPLE}}},
        **error_responses(401, 403, 404, 422),
    },
)
async def patch_me(
    body: MeUpdateRequest,
    db: DbSession,
    settings: SettingsDep,
    principal: Annotated[Principal, Depends(require("account.update"))],
) -> MeResponse:
    """Only the display name is editable in Phase 1 (role, status, email are server-owned)."""
    deps = AuthDeps(db, settings, redis_client())
    await account.update_me(deps, principal, body.display_name)
    return await account.get_me(deps, principal)


# --------------------------------------------------------------------------- your data (D282)

Owner = Annotated[Ctx, Depends(acting("account.update"))]
EX_EXPORT = {
    "status": "SUCCEEDED", "requested_at": "2026-12-06T06:00:00Z",
    "finished_at": "2026-12-06T06:00:20Z", "url": "/api/v1/files/blob/…",
    "expires_at": "2026-12-07T06:00:20Z",
}  # fmt: skip


@router.post(
    "/me/export",
    summary="Start a data export",
    status_code=202,
    response_model=ExportStatus,
    responses={
        202: {
            "content": {
                "application/json": {"example": {**EX_EXPORT, "status": "QUEUED", "url": None}}
            }
        },
        **error_responses(401, 403, 404, 429),
    },
    dependencies=[Depends(rate_limit("data_export"))],
)
async def start_export(ctx: Owner) -> ExportStatus:
    """A ZIP of your own data and files, ready in a few minutes; two a day."""
    return await data_export.start(ctx)


@router.get(
    "/me/export",
    summary="Your latest data export",
    response_model=ExportStatus,
    responses={
        200: {"content": {"application/json": {"example": EX_EXPORT}}},
        **error_responses(401, 403, 404, 429),
    },
)
async def get_export(ctx: Owner) -> ExportStatus:
    """Its status and, once ready, a link valid for 5 minutes (ask again for a fresh one). The
    export is deleted 24 hours after it was made."""
    return await data_export.status(ctx)


@router.post(
    "/me/delete",
    summary="Delete your account",
    status_code=204,
    responses=error_responses(401, 403, 404, 409, 422, 429),
    openapi_extra={
        "requestBody": {
            "content": {
                "application/json": {
                    "example": {
                        "password": "correct horse battery staple",
                        "confirm": "DELETE",
                        "forfeit_paisa": 0,
                    }
                }
            }
        }
    },
    dependencies=[Depends(rate_limit("login"))],
)
async def delete_me(body: DeleteAccountIn, ctx: Owner) -> Response:
    """Your password and DELETE typed (admins: also a recent authenticator code). Refused while
    work or money is still running through you; a wallet balance is given up only when you type
    its amount. Your account is anonymised and you are signed out everywhere."""
    await account_deletion.delete_account(ctx, body.password, body.confirm, body.forfeit_paisa)
    return Response(status_code=204)
