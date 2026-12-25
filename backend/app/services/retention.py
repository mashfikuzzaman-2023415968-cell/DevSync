"""Removing a closed case's texts after the retention period (spec §25.9; D389).

`retention.case_years` (5) after a case is CLOSED, the nightly `retention.purge` replaces statement
bodies, note bodies and snapshot payloads with "Removed after the retention period" and deletes the
bytes of the files attached to the case, unless another case that isn't purged, or a report, still
uses the file (a case may attach any file of its project, D465). Hashes, decision records, appeals
and the audit log stay,
so the manifest still proves what existed. The triggers allow only this one change, only by SYSTEM
and only on a closed case. Admins see the cases due in the next 30 days.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.config import get_settings
from app.core.money_types import DisputeStatus
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import Appeal, DisputeNote, Report
from app.models.money import Dispute, DisputeEvidence, DisputeStatement
from app.models.profiles import StoredFile
from app.models.projects import Project
from app.schemas.case_evidence import RetentionItem, RetentionList
from app.services.context import Ctx
from app.services.files import storage_for
from app.services.platform_settings import get_active

REMOVED = "Removed after the retention period"  # the triggers accept exactly this text
AHEAD = timedelta(days=30)
BATCH = 50


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def years_before(at: datetime, years: int) -> datetime:
    """The same moment `years` earlier; 29 February becomes the 28th."""
    try:
        return at.replace(year=at.year - years)
    except ValueError:
        return at.replace(year=at.year - years, day=28)


def purge_on(closed_at: datetime, years: int) -> datetime:
    try:
        return closed_at.replace(year=closed_at.year + years)
    except ValueError:
        return closed_at.replace(year=closed_at.year + years, day=28)


async def _years(db: Any) -> int:
    return int((await get_active(db))[1].retention.case_years)


async def _due(db: Any, cutoff: datetime, limit: int) -> list[Dispute]:
    """Closed before the cutoff, with something still to remove (a purged case drops out)."""
    left = select(DisputeStatement.dispute_id).where(DisputeStatement.purged_at.is_(None))
    snap = select(DisputeEvidence.dispute_id).where(DisputeEvidence.purged_at.is_(None))
    notes = select(DisputeNote.dispute_id).where(DisputeNote.purged_at.is_(None))
    rows = await db.scalars(
        select(Dispute).where(
            Dispute.status == DisputeStatus.CLOSED, Dispute.closed_at.is_not(None),
            Dispute.closed_at < cutoff,
            Dispute.id.in_(left) | Dispute.id.in_(snap) | Dispute.id.in_(notes),
        ).order_by(Dispute.closed_at, Dispute.id).limit(limit)
    )  # fmt: skip
    return list(rows)


def _not_purged() -> Any:
    """Cases that still have texts to keep: open, or closed with something not yet removed."""
    left = select(DisputeStatement.dispute_id).where(DisputeStatement.purged_at.is_(None))
    snap = select(DisputeEvidence.dispute_id).where(DisputeEvidence.purged_at.is_(None))
    notes = select(DisputeNote.dispute_id).where(DisputeNote.purged_at.is_(None))
    return select(Dispute.id).where(
        (Dispute.status != DisputeStatus.CLOSED)
        | Dispute.id.in_(left) | Dispute.id.in_(snap) | Dispute.id.in_(notes)
    )  # fmt: skip


async def _still_used(db: Any, d: Dispute, file_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """The files of `file_ids` that something other than case `d` still refers to: every table
    with a `file_ids` column. Another case counts while it isn't purged; an appeal while its case
    isn't (an appeal against a sanction has no case and always counts); a report always does."""
    wanted = list(file_ids)
    others = _not_purged().where(Dispute.id != d.id)
    queries = [
        select(Dispute.file_ids).where(Dispute.id.in_(others), Dispute.file_ids.overlap(wanted)),
        select(DisputeStatement.file_ids).where(
            DisputeStatement.dispute_id.in_(others), DisputeStatement.purged_at.is_(None),
            DisputeStatement.file_ids.overlap(wanted)),
        select(DisputeEvidence.file_ids).where(
            DisputeEvidence.dispute_id.in_(others), DisputeEvidence.purged_at.is_(None),
            DisputeEvidence.file_ids.overlap(wanted)),
        select(Appeal.file_ids).where(
            Appeal.dispute_id.is_(None) | Appeal.dispute_id.in_(others),
            Appeal.file_ids.overlap(wanted)),
        select(Report.file_ids).where(Report.file_ids.overlap(wanted)),
    ]  # fmt: skip
    used: set[uuid.UUID] = set()
    for query in queries:
        for ids in await db.scalars(query):
            used.update(ids or [])
    return used & file_ids


async def _purge_one(db: Any, d: Dispute, now: datetime) -> dict[str, int]:
    counts = {"statements": 0, "notes": 0, "snapshots": 0, "files": 0}
    file_ids: set[uuid.UUID] = set(d.file_ids or [])
    said = select(DisputeStatement).where(
        DisputeStatement.dispute_id == d.id, DisputeStatement.purged_at.is_(None))  # fmt: skip
    for s in await db.scalars(said):
        file_ids.update(s.file_ids or [])
        s.body, s.purged_at = REMOVED, now
        counts["statements"] += 1
    for n in await db.scalars(select(DisputeNote).where(
            DisputeNote.dispute_id == d.id, DisputeNote.purged_at.is_(None))):  # fmt: skip
        n.body, n.purged_at = REMOVED, now
        counts["notes"] += 1
    for e in await db.scalars(select(DisputeEvidence).where(
            DisputeEvidence.dispute_id == d.id, DisputeEvidence.purged_at.is_(None))):  # fmt: skip
        e.snapshot, e.purged_at = {"removed": REMOVED}, now
        counts["snapshots"] += 1
    for a in await db.scalars(select(Appeal).where(Appeal.dispute_id == d.id)):
        file_ids.update(a.file_ids or [])
    await db.flush()
    storage = storage_for(get_settings())
    file_ids -= await _still_used(db, d, file_ids) if file_ids else set()
    if file_ids:
        for f in await db.scalars(select(StoredFile).where(
                StoredFile.id.in_(list(file_ids)), StoredFile.deleted_at.is_(None))):  # fmt: skip
            storage.delete(f.storage_key)
            f.deleted_at = now
            counts["files"] += 1
    await write_audit(db, action="dispute.retention_purged", entity_type="dispute",
                      entity_id=d.id, actor_id=None, actor_role="SYSTEM", after=counts)  # fmt: skip
    return counts


async def purge(now: datetime) -> dict[str, int]:
    """`retention.purge`: one transaction per case, so a failure stops at one case and a rerun
    picks up where it stopped (a purged row is never touched twice)."""
    total = {"cases": 0, "statements": 0, "notes": 0, "snapshots": 0, "files": 0}
    async with _system() as db:
        cutoff = years_before(now, await _years(db))
        ids = [d.id for d in await _due(db, cutoff, BATCH)]
    for dispute_id in ids:
        async with _system() as db:
            d = await db.scalar(select(Dispute).where(Dispute.id == dispute_id).with_for_update())
            if d is None:
                continue
            counts = await _purge_one(db, d, now)
            await db.commit()
        total["cases"] += 1
        for k, v in counts.items():
            total[k] += v
    return total


async def upcoming(ctx: Ctx) -> RetentionList:
    """`GET /admin/retention/upcoming`: the dry run, cases whose texts go in the next 30 days."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        years = await _years(db)
        rows = await _due(db, years_before(ctx.now + AHEAD, years), 200)
        titles = dict((await db.execute(
            select(Project.id, Project.title).where(Project.id.in_([d.project_id for d in rows]))
        )).tuples().all())  # fmt: skip
        items = [
            RetentionItem(dispute_id=d.id, project_title=titles.get(d.project_id, ""),
                          closed_at=d.closed_at, purge_on=purge_on(d.closed_at, years))
            for d in rows if d.closed_at is not None
        ]  # fmt: skip
    return RetentionList(years=years, items=items)
