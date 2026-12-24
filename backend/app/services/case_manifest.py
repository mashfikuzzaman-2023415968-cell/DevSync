"""A case's evidence manifest and its verification (spec §25.9, policy 11.2; D389).

The manifest lists every record a case rests on: the opening, the snapshot, statements, offers, the
admins' notes, decisions, appeals, the project's agreement versions and the files attached to any
of them, each with its hash. "Verify" recomputes the hashes (`case_records`; a file's from its
stored bytes). A mismatch raises one critical `evidence.mismatch` alert. Admins only; reading a
case's evidence is audited once per admin, case and day (`viewed`).
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from typing import Any

from sqlalchemy import select

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.canonical import sha256_hex
from app.core.clock import to_display
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.core.money_types import AlertSeverity
from app.db.context import DbContext
from app.db.session import open_session
from app.models.agreements import ProjectAgreement
from app.models.fair_work import Appeal, DisputeDecision, DisputeNote, SettlementOffer
from app.models.foundation import AuditLog
from app.models.money import Dispute, DisputeEvidence, DisputeStatement
from app.models.profiles import StoredFile
from app.schemas.case_evidence import Manifest, ManifestItem, Mismatch, VerifyOut
from app.services import case_records
from app.services.context import Ctx
from app.services.files import storage_for

VIEWED = "dispute.evidence_viewed"


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


async def _records(db: Any, d: Dispute) -> list[tuple[str, Any]]:
    """(kind, row) for every hashed record of the case, oldest first within each kind."""
    out: list[tuple[str, Any]] = [("OPENING", d)]
    for kind, model in (("SNAPSHOT", DisputeEvidence), ("STATEMENT", DisputeStatement),
                        ("OFFER", SettlementOffer), ("NOTE", DisputeNote),
                        ("DECISION", DisputeDecision), ("APPEAL", Appeal)):  # fmt: skip
        rows = await db.scalars(
            select(model).where(model.dispute_id == d.id).order_by(model.created_at, model.id)
        )
        out += [(kind, r) for r in rows]
    agreements = await db.scalars(
        select(ProjectAgreement).where(ProjectAgreement.project_id == d.project_id)
        .order_by(ProjectAgreement.version)
    )  # fmt: skip
    out += [("AGREEMENT", a) for a in agreements]
    file_ids: dict[uuid.UUID, None] = dict.fromkeys(d.file_ids or [])
    for _kind, row in out:
        file_ids.update(dict.fromkeys(getattr(row, "file_ids", None) or []))
    if file_ids:
        files = await db.scalars(
            select(StoredFile).where(StoredFile.id.in_(list(file_ids))).order_by(StoredFile.id)
        )
        out += [("FILE", f) for f in files]
    return out


ACTOR = {"OPENING": "opened_by", "STATEMENT": "author_id", "OFFER": "offered_by",
         "NOTE": "author_id", "DECISION": "decided_by", "APPEAL": "appellant_id",
         "FILE": "owner_id"}  # fmt: skip


def _actor(kind: str, row: Any) -> uuid.UUID | None:
    name = ACTOR.get(kind)
    return getattr(row, name) if name else None


def _detail(kind: str, row: Any) -> str:
    if kind == "AGREEMENT":
        return f"Version {row.version}"
    if kind == "NOTE":
        return "Admin note"
    name = {"SNAPSHOT": "kind", "STATEMENT": "kind", "DECISION": "kind", "APPEAL": "subject",
            "FILE": "original_name", "OFFER": "status"}.get(kind)  # fmt: skip
    if name is None:  # the opening
        return str(row.category.value)
    return str(getattr(row, name) or kind)


def _item(kind: str, row: Any, project_id: uuid.UUID) -> ManifestItem:
    return ManifestItem(
        id=row.id, kind=kind, detail=_detail(kind, row),
        project_id=getattr(row, "project_id", None) or project_id, actor_id=_actor(kind, row),
        at=row.created_at, sha256=row.sha256,
        removed=getattr(row, "purged_at", None) is not None,
    )  # fmt: skip


async def _load(db: Any, dispute_id: uuid.UUID) -> Dispute:
    d = await db.get(Dispute, dispute_id)
    if d is None:
        raise NotFoundError
    return d  # type: ignore[no-any-return]


async def viewed(db: Any, ctx: Ctx, dispute_id: uuid.UUID) -> None:
    """Audit an admin's reading of a case's evidence once per Dhaka day (§25.9)."""
    since = to_display(ctx.now).replace(hour=0, minute=0, second=0, microsecond=0)
    seen = await db.scalar(
        select(AuditLog.id).where(
            AuditLog.action == VIEWED, AuditLog.entity_id == str(dispute_id),
            AuditLog.actor_id == ctx.uid, AuditLog.at >= since,
        ).limit(1)
    )  # fmt: skip
    if seen is None:
        await write_audit(db, action=VIEWED, entity_type="dispute", entity_id=dispute_id,
                          actor_id=ctx.uid, actor_role="ADMIN")  # fmt: skip


async def manifest(ctx: Ctx, dispute_id: uuid.UUID) -> Manifest:
    """`GET /admin/disputes/{id}/manifest`."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        d = await _load(db, dispute_id)
        items = [_item(k, r, d.project_id) for k, r in await _records(db, d)]
        await viewed(db, ctx, d.id)
        await db.commit()
    return Manifest(dispute_id=dispute_id, items=items)


def _file_hash(path: Any) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


async def _check(kind: str, row: Any) -> bool | None:
    if kind == "AGREEMENT":
        return bool(sha256_hex(row.terms) == row.sha256)
    if kind == "FILE":
        if row.deleted_at is not None:
            return None
        path = storage_for(get_settings()).path_for(row.storage_key)
        found = await asyncio.to_thread(_file_hash, path)
        return bool(found == row.sha256)
    return case_records.verify(row)


async def verify(ctx: Ctx, dispute_id: uuid.UUID) -> VerifyOut:
    """`POST /admin/disputes/{id}/verify`: recompute every hash; a mismatch is a critical alert."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        d = await _load(db, dispute_id)
        checked = skipped = 0
        wrong: list[Mismatch] = []
        for kind, row in await _records(db, d):
            ok = await _check(kind, row)
            if ok is None:
                skipped += 1
                continue
            checked += 1
            if not ok:
                wrong.append(Mismatch(id=row.id, kind=kind))
        if wrong:
            from app.services import admin_alerts  # noqa: PLC0415 - imports the dispute services

            await admin_alerts.raise_alert(
                db, type_="evidence.mismatch", severity=AlertSeverity.CRITICAL,
                entity_type="dispute", entity_id=d.id,
                message="A record of this case no longer matches its hash. Find out who changed "
                "it before relying on it.",
                details={"items": [m.model_dump(mode="json") for m in wrong]}, now=ctx.now,
            )  # fmt: skip
        await write_audit(
            db, action="dispute.evidence_verified", entity_type="dispute", entity_id=d.id,
            actor_id=ctx.uid, actor_role="ADMIN",
            after={"checked": checked, "mismatches": len(wrong)},
        )  # fmt: skip
        await db.commit()
    return VerifyOut(ok=not wrong, checked=checked, skipped=skipped, mismatches=wrong)
