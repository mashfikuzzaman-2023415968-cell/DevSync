"""A case's evidence: the manifest, verifying it, the lawful-request export and the retention dry
run (spec §25.9, policy 11.3; D389)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import acting, rate_limit
from app.api.v1.admin_disputes import IdempotencyKey
from app.schemas.case_evidence import (
    CaseExportIn,
    CaseExportOut,
    Manifest,
    RetentionList,
    VerifyOut,
)
from app.schemas.common import error_responses
from app.services import case_export, case_manifest, retention
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.dispute.read"))]

_D = "3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b"
_SHA = "9f2c" + "0" * 60
EX_MANIFEST = {"dispute_id": _D, "items": [{
    "id": "5b0a9c8d-7e6f-4a5b-9c8d-7e6f5a4b3c2d", "kind": "STATEMENT", "detail": "EVIDENCE",
    "project_id": None, "actor_id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "at": "2026-12-21T04:00:00Z", "sha256": _SHA, "removed": False,
}]}  # fmt: skip
EX_VERIFY = {"ok": True, "checked": 14, "skipped": 2, "mismatches": []}
EX_EXPORT = {
    "id": "7c6b5a4f-3e2d-4c1b-8a9f-8e7d6c5b4a3f", "job_id": "8d7c6b5a-4f3e-4d2c-9b1a-0f9e8d7c6b5a",
    "status": "QUEUED", "download_url": None, "expires_at": None,
    "created_at": "2026-12-21T04:00:00Z",
}  # fmt: skip
EX_EXPORT_IN = {
    "reason": "Request from the investigating authority, reference 2026/114, received today."
}
EX_RETENTION = {"years": 5, "items": [{
    "dispute_id": _D, "project_title": "Inventory dashboard",
    "closed_at": "2021-12-30T04:00:00Z", "purge_on": "2026-12-30T04:00:00Z",
}]}  # fmt: skip


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {code: {"content": {"application/json": {"example": example}}},
            **error_responses(*errors)}  # fmt: skip


@router.get(
    "/disputes/{dispute_id}/manifest",
    summary="A case's evidence manifest",
    response_model=Manifest,
    responses=_ok(EX_MANIFEST, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_manifest(dispute_id: uuid.UUID, ctx: Reader) -> Manifest:
    """Every record of the case with its SHA-256. Reading it is logged once a day."""
    return await case_manifest.manifest(ctx, dispute_id)


@router.post(
    "/disputes/{dispute_id}/verify",
    summary="Verify a case's evidence",
    response_model=VerifyOut,
    responses=_ok(EX_VERIFY, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def verify(dispute_id: uuid.UUID, ctx: Reader) -> VerifyOut:
    """Recomputes every hash. A record that no longer matches raises a critical alert."""
    return await case_manifest.verify(ctx, dispute_id)


@router.post(
    "/disputes/{dispute_id}/export",
    summary="Export a case for a lawful request",
    status_code=202,
    response_model=CaseExportOut,
    responses=_ok(EX_EXPORT, 401, 403, 404, 422, 429, code=202),
    openapi_extra={"requestBody": {"content": {"application/json": {"example": EX_EXPORT_IN}}}},
    dependencies=[Depends(rate_limit("admin"))],
)
async def start_export(
    dispute_id: uuid.UUID, body: CaseExportIn, ctx: Reader, idempotency_key: IdempotencyKey
) -> CaseExportOut:
    """Senior admins only, with a step-up. The ZIP holds every record, the manifest and the
    attached files; its link works for one hour."""
    return await case_export.start(ctx, dispute_id, body, str(idempotency_key))


@router.get(
    "/disputes/{dispute_id}/export",
    summary="Your latest export of a case",
    response_model=CaseExportOut,
    responses=_ok({**EX_EXPORT, "status": "READY"}, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_export(dispute_id: uuid.UUID, ctx: Reader) -> CaseExportOut:
    """Its state, and a fresh five-minute download link while the hour lasts."""
    return await case_export.latest(ctx, dispute_id)


@router.get(
    "/retention/upcoming",
    summary="Cases whose texts are removed in the next 30 days",
    response_model=RetentionList,
    responses=_ok(EX_RETENTION, 401, 403, 404, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def upcoming(ctx: Reader) -> RetentionList:
    """The retention dry run: nothing is removed here."""
    return await retention.upcoming(ctx)
