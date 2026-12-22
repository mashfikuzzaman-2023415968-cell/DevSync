"""Your own data, as a ZIP (spec §14.12, §13.5 screen 19; D282).

`POST /me/export` creates the `jobs` row and queues `export.user_data` (5 minutes, 1 retry, 2 a
day per person); `GET /me/export` returns the latest one's status and, when it is ready, a fresh
5-minute signed link. The job writes `data.json` (your rows from a fixed list of tables, never
anyone else's; only the columns `export_fields` allows, D325; reviews about you only once
revealed, D271) and your own
files up to `FILE_CAP_BYTES`, as one `DATA_EXPORT` file only you can open (`file_access`). It is
deleted after 24 hours by `admin.housekeeping`.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, desc, insert, or_, select, update

from app.core import task_queue
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.db.base import Base
from app.db.context import DbContext
from app.db.session import open_session
from app.models.foundation import Job, JobStatus
from app.models.profiles import FileKind, StoredFile
from app.schemas.me_data import ExportStatus
from app.services import files
from app.services.context import Ctx
from app.services.export_fields import EXPORTED
from app.uploads.storage import Storage, sanitize_name

JOB_TYPE = "export.user_data"
KEEP_FOR = timedelta(hours=24)
FILE_CAP_BYTES = 50 * 1024 * 1024
# (section, table, the column that makes a row yours). Reviews about you are added separately,
# revealed ones only.
SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("account", "users", "id"),
    ("developer_profile", "developer_profiles", "user_id"),
    ("client_profile", "client_profiles", "user_id"),
    ("skills", "developer_skills", "user_id"),
    ("portfolio", "portfolio_items", "user_id"),
    ("certificates", "certificates", "user_id"),
    ("external_reviews", "external_reviews", "developer_id"),
    ("skill_evidence", "skill_evidence", "user_id"),
    ("skill_tests", "test_attempts", "user_id"),
    ("coding", "coding_attempts", "user_id"),
    ("github_activity", "github_stats", "developer_id"),
    ("bids", "bids", "developer_id"),
    ("projects_as_client", "projects", "client_id"),
    ("team_places", "team_members", "developer_id"),
    ("reservations", "availability_reservations", "developer_id"),
    ("tasks_assigned", "tasks", "assignee_id"),
    ("comments", "comments", "author_id"),
    ("discussion_posts", "discussion_posts", "author_id"),
    ("submissions", "milestone_submissions", "submitted_by"),
    ("reviews_written", "reviews", "reviewer_id"),
    ("disputes_opened", "disputes", "opened_by"),
    ("dispute_statements", "dispute_statements", "author_id"),
    ("policy_acceptances", "policy_acceptances", "user_id"),
    ("agreement_acceptances", "agreement_acceptances", "user_id"),
    ("decision_acceptances", "decision_acceptances", "user_id"),
    ("plan_changes_proposed", "plan_change_requests", "proposed_by"),
    ("settlement_offers", "settlement_offers", "offered_by"),
    ("appeals", "appeals", "appellant_id"),
    ("sanctions", "user_sanctions", "user_id"),
    ("review_responses", "review_responses", "author_id"),
    ("reports_made", "reports", "reporter_id"),
    ("notifications", "notifications", "user_id"),
    ("notification_preferences", "notification_preferences", "user_id"),
    ("reputation", "reputation_snapshots", "developer_id"),
    ("reputation_history", "reputation_history", "developer_id"),
    ("sessions", "sessions", "user_id"),
    ("files", "files", "owner_id"),
)
EXPORTED_FILE_KINDS = {k for k in FileKind if k.value not in {"DATA_EXPORT"}}


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID | datetime):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return None
    if hasattr(value, "value"):  # enums
        return value.value
    if isinstance(value, int | float | str | bool | type(None) | list | dict):
        return value
    return str(value)


def _rows(result: Any) -> list[dict[str, Any]]:
    return [{k: _plain(v) for k, v in row.items()} for row in result.mappings().all()]


def _select(name: str) -> Any:
    """The allowed columns of an exported table, and nothing else (D325)."""
    table = Base.metadata.tables[name]
    return select(*(table.c[column] for column in EXPORTED[name].allowed))


async def collect(db: Any, uid: uuid.UUID) -> dict[str, Any]:
    """Every section of `data.json` for one user (SYSTEM session; only their rows)."""
    tables = Base.metadata.tables
    out: dict[str, Any] = {}
    for section, name, column in SECTIONS:
        out[section] = _rows(await db.execute(_select(name).where(tables[name].c[column] == uid)))
    reviews = tables["reviews"]
    about = _select("reviews").where(
        reviews.c.reviewee_id == uid, reviews.c.visibility == "VISIBLE"
    )
    hidden = set(await db.scalars(select(reviews.c.id).where(
        reviews.c.reviewee_id == uid, reviews.c.comment_hidden.is_(True))))  # fmt: skip
    out["reviews_about_you"] = [
        {**r, "comment": None} if uuid.UUID(r["id"]) in hidden else r  # hidden by an admin (§25.8)
        for r in _rows(await db.execute(about))
    ]
    attempts, saved = tables["coding_attempts"], tables["coding_attempt_snapshots"]
    mine = select(attempts.c.id).where(attempts.c.user_id == uid)
    out["coding_autosaves"] = _rows(await db.execute(
        _select("coding_attempt_snapshots").where(saved.c.attempt_id.in_(mine))
        .order_by(saved.c.attempt_id, saved.c.seq)))  # fmt: skip
    accounts, entries, txns = (tables["accounts"], tables["ledger_entries"],
                               tables["ledger_transactions"])  # fmt: skip
    out["wallet"] = _rows(await db.execute(
        select(txns.c.kind, txns.c.note, txns.c.at, entries.c.amount_paisa)
        .join(entries, entries.c.transaction_id == txns.c.id)
        .join(accounts, accounts.c.id == entries.c.account_id)
        .where(and_(accounts.c.owner_type == "USER", accounts.c.owner_id == uid))
        .order_by(txns.c.at)))  # fmt: skip
    return out


async def build(uid: uuid.UUID, job_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    """The job: write the ZIP, record it as the user's DATA_EXPORT file and the job's result."""
    settings = get_settings()
    storage = Storage(settings.UPLOAD_DIR)
    async with _system() as db:
        data = await collect(db, uid)
        own = [(f.id, f.storage_key, f.size_bytes, f.original_name) for f in await db.scalars(
            select(StoredFile).where(StoredFile.owner_id == uid, StoredFile.deleted_at.is_(None),
                                     StoredFile.kind.in_(list(EXPORTED_FILE_KINDS)))
            .order_by(StoredFile.created_at))]  # fmt: skip
    buffer = io.BytesIO()
    included = skipped = total = 0
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data.json", json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
        for fid, key, size, name in own:
            path = storage.path_for(key)
            if total + size > FILE_CAP_BYTES or not path.is_file():
                skipped += 1
                continue
            z.write(path, f"files/{fid}-{sanitize_name(name)}")
            total += size
            included += 1
        readme = (
            "Your DevSync data. data.json has your records; files/ has your uploads "
            f"({included} included, {skipped} left out over the size limit).\n"
        )
        z.writestr("README.txt", readme)
    blob = buffer.getvalue()
    key = storage.save(blob)
    async with _system() as db:
        row = StoredFile(owner_id=uid, kind=FileKind.DATA_EXPORT, storage_key=key,
                         original_name=f"devsync-data-{now:%Y%m%d}.zip",
                         mime_type="application/zip", size_bytes=len(blob),
                         sha256=_sha256(blob), attached_at=now)  # fmt: skip
        db.add(row)
        await db.flush()
        await db.execute(update(Job).where(Job.id == job_id).values(result_ref=str(row.id)))
        file_id = str(row.id)
        await db.commit()
    return {"file_id": file_id, "files": included, "skipped": skipped}


def _sha256(blob: bytes) -> str:
    import hashlib  # noqa: PLC0415

    return hashlib.sha256(blob).hexdigest()


async def start(ctx: Ctx) -> ExportStatus:
    """`POST /me/export` (2 a day, the route's rate limit): queue a new export."""
    async with _system() as db:
        job_id = await db.scalar(insert(Job).values(
            type=JOB_TYPE, status=JobStatus.QUEUED, progress=0, requested_by=ctx.uid
        ).returning(Job.id))  # fmt: skip
        await db.commit()
    task_queue.enqueue(JOB_TYPE, str(job_id), str(ctx.uid))
    return await status(ctx)


async def status(ctx: Ctx) -> ExportStatus:
    """`GET /me/export`: the latest export and, when ready, a fresh 5-minute link."""
    async with _system() as db:
        job = await db.scalar(select(Job).where(Job.type == JOB_TYPE, Job.requested_by == ctx.uid)
                              .order_by(desc(Job.created_at)).limit(1))  # fmt: skip
        if job is None:
            return ExportStatus(status="NONE", requested_at=None, finished_at=None, url=None,
                                expires_at=None)  # fmt: skip
        job_status, ref = job.status, job.result_ref
        created, finished = job.created_at, job.finished_at
    url = expires = None
    state = job_status.value
    if job_status is JobStatus.SUCCEEDED and ref:
        ready_until = (finished or created) + KEEP_FOR
        if ctx.now < ready_until:
            try:
                url = await files.download_url(ctx.db, ctx.settings, uuid.UUID(ref), ctx.now)
                expires = ready_until
            except NotFoundError:
                state = "EXPIRED"
        else:
            state = "EXPIRED"
    return ExportStatus(status=state, requested_at=created, finished_at=finished, url=url,
                        expires_at=expires)  # fmt: skip


async def purge(now: datetime) -> int:
    """`admin.housekeeping`: exports older than 24 hours are deleted (row and bytes)."""
    storage = Storage(get_settings().UPLOAD_DIR)
    async with _system() as db:
        old = list(await db.scalars(select(StoredFile).where(
            StoredFile.kind == FileKind.DATA_EXPORT, StoredFile.deleted_at.is_(None),
            or_(StoredFile.attached_at < now - KEEP_FOR,
                StoredFile.attached_at.is_(None)))))  # fmt: skip
        for f in old:
            f.deleted_at = now
            storage.delete(f.storage_key)
        await db.commit()
    return len(old)
