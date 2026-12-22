"""Exporting one case for a lawful request (spec §25.9, policy 11.3; D389).

A senior admin, with a step-up and a reason of 50 characters or more, queues `case.export`: a ZIP
with every record of the case as JSON, its evidence manifest and the attached files. The ZIP belongs
to the admin who asked, and its link works for one hour. Every request is audited, and so is its
`case_exports` row.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import desc, insert, select, update

from app.core import idempotency, task_queue
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.config import get_settings
from app.core.errors import DomainError, ErrorCode, ForbiddenError, NotFoundError
from app.db.context import DbContext
from app.db.session import open_session
from app.models.agreements import AgreementAcceptance, ProjectAgreement
from app.models.fair_work import (
    Appeal,
    CaseExport,
    DecisionAcceptance,
    DisputeAssignment,
    DisputeDecision,
    DisputeInfoRequest,
    DisputeNote,
    SettlementOffer,
)
from app.models.foundation import Job, JobStatus
from app.models.identity import User
from app.models.money import Dispute, DisputeEvidence, DisputeStatement
from app.models.profiles import FileKind, StoredFile
from app.schemas.case_evidence import CaseExportIn, CaseExportOut
from app.services import case_manifest, files
from app.services.context import Ctx, require_step_up
from app.uploads.storage import Storage, sanitize_name

JOB_TYPE = "case.export"
LINK_FOR = timedelta(hours=1)
FILE_CAP_BYTES = 200 * 1024 * 1024


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID | datetime):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return None
    if hasattr(value, "value"):  # enums
        return value.value
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, int | float | str | bool | type(None) | dict):
        return value
    return str(value)


def _row(obj: Any) -> dict[str, Any]:
    return {c.columns[0].name: _plain(getattr(obj, c.key)) for c in obj.__mapper__.column_attrs}


async def _senior(db: Any, uid: uuid.UUID) -> bool:
    return bool(await db.scalar(select(User.admin_senior).where(User.id == uid)))


async def start(
    ctx: Ctx, dispute_id: uuid.UUID, body: CaseExportIn, idempotency_key: str | None
) -> CaseExportOut:
    """`POST /admin/disputes/{id}/export` (senior, step-up). The same key again returns the same
    export."""
    authorize(ctx.principal, "admin.dispute.read")
    require_step_up(ctx)
    key = idempotency.parse_key(idempotency_key)
    fingerprint = idempotency.request_fingerprint(
        "POST", f"/api/v1/admin/disputes/{dispute_id}/export", body.model_dump(mode="json")
    )
    async with _system() as db:
        if not await _senior(db, ctx.uid):
            raise ForbiddenError("Only a senior admin exports a case.")
        if await db.get(Dispute, dispute_id) is None:
            raise NotFoundError
        if await idempotency.begin(db, user_id=ctx.uid, key=key, fingerprint=fingerprint,
                                   now=ctx.now) is not None:  # fmt: skip
            await db.rollback()
            return await latest(ctx, dispute_id)
        job_id = await db.scalar(insert(Job).values(
            type=JOB_TYPE, status=JobStatus.QUEUED, progress=0, requested_by=ctx.uid,
        ).returning(Job.id))  # fmt: skip
        row = CaseExport(dispute_id=dispute_id, requested_by=ctx.uid, reason=body.reason.strip(),
                         job_id=job_id, created_at=ctx.now)  # fmt: skip
        db.add(row)
        await db.flush()
        await write_audit(
            db, action="dispute.exported", entity_type="dispute", entity_id=dispute_id,
            actor_id=ctx.uid, actor_role="ADMIN",
            after={"export_id": str(row.id), "reason": row.reason},
        )  # fmt: skip
        await idempotency.complete(db, user_id=ctx.uid, key=key, status_code=202, body={})
        export_id = row.id
        await db.commit()
    task_queue.enqueue(JOB_TYPE, str(job_id), str(export_id))
    return await latest(ctx, dispute_id)


async def latest(ctx: Ctx, dispute_id: uuid.UUID) -> CaseExportOut:
    """`GET /admin/disputes/{id}/export`: this admin's newest export of the case, with a fresh
    5-minute link while the hour lasts."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        row = await db.scalar(
            select(CaseExport).where(CaseExport.dispute_id == dispute_id,
                                     CaseExport.requested_by == ctx.uid)
            .order_by(desc(CaseExport.created_at)).limit(1)
        )  # fmt: skip
        if row is None:
            raise NotFoundError
        job_status = (
            await db.scalar(select(Job.status).where(Job.id == row.job_id)) if row.job_id else None
        )
        # Read every column before the session closes: closing expires the loaded objects.
        export_id, job_id, file_id = row.id, row.job_id, row.file_id
        expires_at, created_at = row.expires_at, row.created_at
    status = "QUEUED"
    url = None
    if job_status is JobStatus.FAILED:
        status = "FAILED"
    elif file_id is not None and expires_at is not None:
        status = "READY" if ctx.now < expires_at else "EXPIRED"
        if status == "READY":
            try:
                url = await files.download_url(ctx.db, ctx.settings, file_id, ctx.now)
            except NotFoundError:
                status = "EXPIRED"
    return CaseExportOut(id=export_id, job_id=job_id, status=status, download_url=url,
                         expires_at=expires_at, created_at=created_at)  # fmt: skip


async def _collect(db: Any, d: Dispute) -> dict[str, Any]:
    out: dict[str, Any] = {"dispute": _row(d)}
    tables: tuple[tuple[str, Any], ...] = (
                        ("evidence", DisputeEvidence), ("statements", DisputeStatement),
                        ("offers", SettlementOffer), ("notes", DisputeNote),
                        ("decisions", DisputeDecision), ("appeals", Appeal),
                        ("information_requests", DisputeInfoRequest),
                        ("assignments", DisputeAssignment))  # fmt: skip
    for name, model in tables:
        when = model.at if model is DisputeAssignment else model.created_at
        rows = await db.scalars(
            select(model).where(model.dispute_id == d.id).order_by(when, model.id)
        )
        out[name] = [_row(r) for r in rows]
    decisions = [uuid.UUID(r["id"]) for r in out["decisions"]]
    accepted = select(DecisionAcceptance).where(DecisionAcceptance.decision_id.in_(decisions))
    out["decision_acceptances"] = [_row(r) for r in await db.scalars(accepted)]
    versions = select(ProjectAgreement).where(ProjectAgreement.project_id == d.project_id)
    agreements = list(await db.scalars(versions.order_by(ProjectAgreement.version)))
    out["agreements"] = [_row(a) for a in agreements]
    out["agreement_acceptances"] = [_row(r) for r in await db.scalars(
        select(AgreementAcceptance).where(
            AgreementAcceptance.agreement_id.in_([a.id for a in agreements])))]  # fmt: skip
    return out


async def build(job_id: uuid.UUID, export_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    """The job: the ZIP, stored as the requesting admin's file; the link lasts an hour."""
    settings = get_settings()
    storage = Storage(settings.UPLOAD_DIR)
    async with _system() as db:
        row = await db.get(CaseExport, export_id)
        d = await db.get(Dispute, row.dispute_id) if row else None
        if row is None or d is None:
            raise DomainError("The case is gone.", code=ErrorCode.NOT_FOUND)
        admin, dispute_id = row.requested_by, d.id
        data = await _collect(db, d)
        records = await case_manifest._records(db, d)
        manifest = [case_manifest._item(k, r, d.project_id).model_dump(mode="json")
                    for k, r in records]  # fmt: skip
        attached = [(r.id, r.storage_key, r.size_bytes, r.original_name)
                    for k, r in records if k == "FILE" and r.deleted_at is None]  # fmt: skip
    buffer = io.BytesIO()
    included = skipped = total = 0
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("case.json", json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for fid, key, size, name in attached:
            path = storage.path_for(key)
            if total + size > FILE_CAP_BYTES or not path.is_file():
                skipped += 1
                continue
            z.write(path, f"files/{fid}-{sanitize_name(name)}")
            total += size
            included += 1
        z.writestr("README.txt", (
            f"DevSync case {dispute_id}, exported {now:%Y-%m-%d %H:%M} UTC for a lawful request.\n"
            "case.json holds every record; manifest.json lists each with its sha256; files/ "
            f"holds the attached files ({included} included, {skipped} left out).\n"
        ))  # fmt: skip
    blob = buffer.getvalue()
    key = storage.save(blob)
    async with _system() as db:
        f = StoredFile(owner_id=admin, kind=FileKind.DATA_EXPORT, storage_key=key,
                       original_name=f"devsync-case-{dispute_id}.zip",
                       mime_type="application/zip", size_bytes=len(blob),
                       sha256=files_sha256(blob), attached_at=now)  # fmt: skip
        db.add(f)
        await db.flush()
        await db.execute(update(CaseExport).where(CaseExport.id == export_id)
                         .values(file_id=f.id, expires_at=now + LINK_FOR))  # fmt: skip
        await db.execute(update(Job).where(Job.id == job_id).values(result_ref=str(f.id)))
        await db.commit()
    return {"files": included, "skipped": skipped}


def files_sha256(blob: bytes) -> str:
    import hashlib  # noqa: PLC0415

    return hashlib.sha256(blob).hexdigest()
