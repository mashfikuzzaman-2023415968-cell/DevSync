"""Platform settings for admins (spec §10.2 Admin, §13.5 screen 54; D277). Everyone but a
TOTP-verified admin gets 404 (§14.17). Saving needs a step-up, If-Match (428 without it, 409
when another admin saved first) and a reason; per-field errors are 422 INVALID_SETTINGS."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response

from app.api.deps import acting, only_query, rate_limit
from app.schemas.admin_settings import SettingsDiff, SettingsHistory, SettingsIn, SettingsOut
from app.schemas.common import error_responses
from app.services import admin_settings as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.settings.read"))]
Writer = Annotated[Ctx, Depends(acting("admin.settings.update"))]
Version = Annotated[int, Query(ge=1, le=1_000_000_000)]
EX_SETTINGS = {
    "version": 7, "values": {"alerts": {"auto_approval_spike": 10}, "newcomer": {"threshold": 3}},
    "changed_at": "2026-12-04T06:00:00Z", "changed_by": "Tahmid Rahman",
    "reason": "Phase 12: the auto-approval spike alert.",
    "fields_schema": {"type": "object", "properties": {}},
}  # fmt: skip


def _ok(example: object, *errors: int) -> dict[int | str, dict[str, object]]:
    return {
        200: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/settings",
    summary="The active platform settings",
    response_model=SettingsOut,
    responses=_ok(EX_SETTINGS, 401, 403, 404, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_settings(ctx: Reader, response: Response) -> SettingsOut:
    """Every §6.2 key. The `ETag` is the version: send it back in `If-Match` to save."""
    out = await svc.current(ctx)
    response.headers["ETag"] = f'"{out.version}"'
    return out


@router.put(
    "/settings",
    summary="Save new platform settings",
    response_model=SettingsOut,
    responses=_ok({**EX_SETTINGS, "version": 8}, 401, 403, 404, 409, 422, 428, 429),
    openapi_extra={
        "requestBody": {
            "content": {
                "application/json": {
                    "example": {
                        "values": EX_SETTINGS["values"],
                        "reason": "Automatic approvals are normal now; raise the alert threshold.",
                    }
                }
            }
        }
    },
    dependencies=[Depends(rate_limit("admin"))],
)
async def put_settings(
    body: SettingsIn,
    ctx: Writer,
    response: Response,
    if_match: Annotated[str | None, Header(alias="If-Match", max_length=20)] = None,
) -> SettingsOut:
    """Step-up required. A new version is stored; jobs and requests use it within a minute."""
    out = await svc.save(ctx, body.values, body.reason, if_match)
    response.headers["ETag"] = f'"{out.version}"'
    return out


@router.get(
    "/settings/history",
    summary="Settings versions",
    response_model=SettingsHistory,
    responses=_ok({"items": [], "next_before": None}, 400, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin")), Depends(only_query("before"))],
)
async def get_history(ctx: Reader, before: Version | None = None) -> SettingsHistory:
    """Newest first, 25 a page; `before` continues from a version."""
    return await svc.history(ctx, before)


@router.get(
    "/settings/diff",
    summary="Compare two settings versions",
    response_model=SettingsDiff,
    responses=_ok(
        {
            "a": 6,
            "b": 7,
            "changes": [{"key": "alerts.auto_approval_spike", "before": None, "after": 10}],
        },
        400,
        401,
        403,
        404,
        422,
        429,
    ),
    dependencies=[Depends(rate_limit("admin")), Depends(only_query("a", "b"))],
)
async def get_diff(ctx: Reader, a: Version, b: Version) -> SettingsDiff:
    """Every key whose value differs between version `a` and version `b`."""
    return await svc.diff(ctx, a, b)
