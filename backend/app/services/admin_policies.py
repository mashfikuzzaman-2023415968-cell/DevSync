"""Policies for admins (screen 57; §25.4.1, §25.4.4, D369): a draft copied from the latest version,
edited, published with a step-up, and its legal review recorded once. A published text never
changes (the database refuses it too)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.canonical import sha256_hex
from app.core.clock import utc_bound
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.fair_work_types import LegalReview, PolicyKind, PolicyStatus
from app.core.notification_types import NotificationType
from app.core.policy_texts import PAGES, TITLES
from app.core.settings_cache import active_settings
from app.core.task_queue import enqueue
from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User, UserStatus
from app.models.policies import PolicyAcceptance, PolicyDocument
from app.schemas.policies import (
    SECTIONS,
    AdminPolicyList,
    AdminPolicyOut,
    AdminPolicyRow,
    LegalReviewIn,
    PolicyDraftIn,
    PolicyEditIn,
    PolicyPublishIn,
)
from app.services import notifications, policies
from app.services.context import Ctx, require_step_up

NOTIFY_BATCH = 200


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _row(doc: PolicyDocument, current: dict[PolicyKind, int], accepted: int) -> AdminPolicyRow:
    return AdminPolicyRow(
        id=doc.id,
        kind=doc.kind,
        version=doc.version,
        title=doc.title,
        summary_of_changes=doc.summary_of_changes,
        status=PolicyStatus(doc.status),
        material=doc.material,
        published_at=doc.published_at,
        effective_at=doc.effective_at,
        current=doc.version == current.get(doc.kind),
        legal_review=LegalReview(doc.legal_review),
        legal_review_note=doc.legal_review_note,
        legal_reviewed_at=doc.legal_reviewed_at,
        accepted_count=accepted,
        updated_at=doc.updated_at,
    )


async def _accepted(db: AsyncSession) -> dict[uuid.UUID, int]:
    rows = await db.execute(
        select(PolicyAcceptance.document_id, func.count())
        .join(User, User.id == PolicyAcceptance.user_id)
        .where(User.status == UserStatus.ACTIVE)
        .group_by(PolicyAcceptance.document_id)
    )
    return {document_id: int(count) for document_id, count in rows.all()}


async def listing(ctx: Ctx) -> AdminPolicyList:
    authorize(ctx.principal, "admin.policy.read")
    async with _system() as db:
        current = await policies.current_versions(db, ctx.now)
        accepted = await _accepted(db)
        docs = await db.scalars(
            select(PolicyDocument).order_by(PolicyDocument.kind, PolicyDocument.version.desc())
        )
        items = [_row(d, current, accepted.get(d.id, 0)) for d in docs]
        notice = (await active_settings(db)).policy.min_notice_days
    return AdminPolicyList(items=items, min_notice_days=notice)


async def _full(db: AsyncSession, doc: PolicyDocument, now: datetime) -> AdminPolicyOut:
    current = await policies.current_versions(db, now)
    accepted = (await _accepted(db)).get(doc.id, 0)
    return AdminPolicyOut(
        **_row(doc, current, accepted).model_dump(),
        sections=SECTIONS.validate_python(doc.sections),
        sha256=doc.sha256,
    )


async def _get(db: AsyncSession, document_id: uuid.UUID, *, lock: bool = False) -> PolicyDocument:
    query = select(PolicyDocument).where(PolicyDocument.id == document_id)
    doc: PolicyDocument | None = await db.scalar(query.with_for_update() if lock else query)
    if doc is None:
        raise NotFoundError
    return doc


async def one(ctx: Ctx, document_id: uuid.UUID) -> AdminPolicyOut:
    authorize(ctx.principal, "admin.policy.read")
    async with _system() as db:
        return await _full(db, await _get(db, document_id), ctx.now)


async def _lock_kind(db: AsyncSession, kind: PolicyKind) -> None:
    """One admin at a time creates or publishes a version of a document."""
    key = func.hashtextextended(f"policy:{kind.value}", 0)
    await db.execute(select(func.pg_advisory_xact_lock(key)))


def _state(message: str, doc: PolicyDocument) -> DomainError:
    return DomainError(
        message, code=ErrorCode.INVALID_STATE, extra={"current_state": doc.status}
    )  # fmt: skip


async def create_draft(ctx: Ctx, body: PolicyDraftIn) -> AdminPolicyOut:
    """The next version, copied from the latest one. One draft of a document at a time."""
    authorize(ctx.principal, "admin.policy.update")
    async with _system() as db:
        await _lock_kind(db, body.kind)
        latest = await db.scalar(
            select(PolicyDocument)
            .where(PolicyDocument.kind == body.kind)
            .order_by(PolicyDocument.version.desc())
            .limit(1)
        )
        if latest is None:
            raise NotFoundError
        if latest.status == PolicyStatus.DRAFT.value:
            raise _state("This document already has a draft.", latest)
        draft = PolicyDocument(
            kind=body.kind, version=latest.version + 1, title=latest.title,
            sections=latest.sections, sha256=latest.sha256, summary_of_changes="",
            status=PolicyStatus.DRAFT.value, created_by=ctx.uid,
        )  # fmt: skip
        db.add(draft)
        await db.flush()
        await db.refresh(draft)
        await _audit(db, ctx, "policy.drafted", draft)
        out = await _full(db, draft, ctx.now)
        await db.commit()
    return out


async def _audit(
    db: AsyncSession, ctx: Ctx, action: str, doc: PolicyDocument, **after: object
) -> None:
    await write_audit(
        db, action=action, entity_type="policy_document", entity_id=doc.id, actor_id=ctx.uid,
        actor_role="ADMIN",
        after={"kind": doc.kind.value, "version": doc.version, "sha256": doc.sha256, **after},
    )  # fmt: skip


async def edit(ctx: Ctx, document_id: uuid.UUID, body: PolicyEditIn) -> AdminPolicyOut:
    """Replace a draft's text. 409 when another admin saved it first."""
    authorize(ctx.principal, "admin.policy.update")
    async with _system() as db:
        doc = await _get(db, document_id, lock=True)
        if doc.status != PolicyStatus.DRAFT.value:
            raise _state("A published version can't be edited. Make a new draft.", doc)
        if doc.updated_at != utc_bound(body.updated_at):
            raise DomainError(
                "Someone else saved this draft. Load it again.", code=ErrorCode.VERSION_CONFLICT
            )
        sections = [s.model_dump(mode="json") for s in body.sections]
        doc.title = body.title
        doc.sections = sections
        doc.summary_of_changes = body.summary_of_changes
        doc.sha256 = sha256_hex({"title": body.title, "sections": sections})
        await db.flush()
        await db.refresh(doc)
        await _audit(db, ctx, "policy.edited", doc)
        out = await _full(db, doc, ctx.now)
        await db.commit()
    return out


def _bad_date(message: str) -> DomainError:
    return DomainError(code=ErrorCode.VALIDATION_ERROR, fields={"effective_at": message})


async def publish(ctx: Ctx, document_id: uuid.UUID, body: PolicyPublishIn) -> AdminPolicyOut:
    """Publish a draft (step-up). A material change needs the notice period (§25.4.4); a version
    never takes effect before the one it replaces. Everyone active is told by `policy.notify`."""
    authorize(ctx.principal, "admin.policy.update")
    require_step_up(ctx)
    effective_at = utc_bound(body.effective_at)
    async with _system() as db:
        kind = (await _get(db, document_id)).kind
        await _lock_kind(db, kind)
        doc = await _get(db, document_id, lock=True)
        if doc.status != PolicyStatus.DRAFT.value:
            raise _state("This version is already published.", doc)
        previous = await db.scalar(
            select(PolicyDocument).where(
                PolicyDocument.kind == kind, PolicyDocument.version == doc.version - 1
            )
        )
        if previous is None or previous.effective_at is None:
            raise NotFoundError
        if doc.sha256 == previous.sha256:
            raise DomainError(
                "Nothing changed since the previous version.", code=ErrorCode.INVALID_STATE,
                extra={"current_state": doc.status},
            )  # fmt: skip
        if not doc.summary_of_changes:
            raise DomainError(
                code=ErrorCode.VALIDATION_ERROR,
                fields={"summary_of_changes": "Say what changed first."},
            )
        notice = (await active_settings(db)).policy.min_notice_days
        if body.material and effective_at < ctx.now + timedelta(days=notice):
            raise _bad_date(f"Give at least {notice} days' notice.")
        if effective_at < ctx.now:
            raise _bad_date("Choose a time in the future.")
        if effective_at < previous.effective_at:
            raise _bad_date(f"Version {previous.version} takes effect later than this.")
        doc.status = PolicyStatus.PUBLISHED.value
        doc.material = body.material
        doc.published_at = ctx.now
        doc.effective_at = effective_at
        await db.flush()
        await db.refresh(doc)
        await _audit(
            db, ctx, "policy.published", doc,
            material=body.material, effective_at=effective_at.isoformat(),
        )  # fmt: skip
        out = await _full(db, doc, ctx.now)
        await db.commit()
    enqueue("policy.notify", str(document_id))
    return out


async def legal_review(ctx: Ctx, document_id: uuid.UUID, body: LegalReviewIn) -> AdminPolicyOut:
    """Record who reviewed a published version, once (step-up). It never says the policy is
    legally approved: the note is the admin's, and the page shows only the date."""
    authorize(ctx.principal, "admin.policy.update")
    require_step_up(ctx)
    async with _system() as db:
        doc = await _get(db, document_id, lock=True)
        if doc.status != PolicyStatus.PUBLISHED.value:
            raise _state("Publish this version first.", doc)
        if doc.legal_review != LegalReview.PENDING.value:
            raise _state("The legal review of this version is already recorded.", doc)
        doc.legal_review = LegalReview.REVIEWED.value
        doc.legal_review_note = body.note
        doc.legal_reviewed_at = ctx.now
        await db.flush()
        await db.refresh(doc)
        await _audit(db, ctx, "policy.legal_reviewed", doc, note=body.note)
        out = await _full(db, doc, ctx.now)
        await db.commit()
    return out


# --------------------------------------------------------------------------- telling everyone


async def notify_everyone(
    document_id: uuid.UUID, *, only: list[uuid.UUID] | None = None
) -> dict[str, int]:
    """`policy.notify`: every active user once per version, by email too when the change is
    material (§25.4.4). Commits in batches; a rerun continues where it stopped. `only` narrows it
    for tests, whose database holds everyone the suite created."""
    async with _system() as db:
        doc = await _get(db, document_id)
        if doc.published_at is None or doc.effective_at is None:
            return {"told": 0}
        published_at, name = doc.published_at, TITLES[doc.kind]
        link = f"{PAGES[doc.kind]}?version={doc.version}"
        date = f"{doc.effective_at:%d %B %Y}".lstrip("0")
        if doc.material:
            title = f"Updated policy: review and accept by {date}"
            body = f"{name}, version {doc.version}: {doc.summary_of_changes}"[:500]
        else:
            title = f"{name} updated"
            body = (
                f"Version {doc.version} applies from {date}. You don't need to accept it again. "
                f"{doc.summary_of_changes}"
            )[:500]
        email = (
            notifications.EmailSpec(
                "policy_updated",
                {"policy": name, "date": date, "summary": doc.summary_of_changes},
            )
            if doc.material
            else None
        )
        query = select(User.id).where(User.status == UserStatus.ACTIVE).order_by(User.id)
        if only is not None:
            query = query.where(User.id.in_(only))
        people = list(await db.scalars(query))
    told = 0
    for start in range(0, len(people), NOTIFY_BATCH):
        async with _system() as db:
            for user_id in people[start : start + NOTIFY_BATCH]:
                told += await notifications.notify_once(
                    db, user_id, NotificationType.POLICY_UPDATED, title=title, body=body,
                    link=link, since=published_at, email=email,
                )  # fmt: skip
            await db.commit()
    return {"told": told}
