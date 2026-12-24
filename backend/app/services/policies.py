"""Policies: reading, accepting and the gate (§25.4; D368, D369, D415, D422).

A person satisfies a document when they accepted a version at least as high as its highest
material version in force; version 1 always is. They may accept a published version before it takes
effect. The words accepted are hashed with the acceptance; the address and the browser go into the
audit entry (D399).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.clock import get_clock
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.fair_work_types import LegalReview, PolicyKind, PolicyStatus
from app.core.policy_texts import (
    ACCEPT_POLICY,
    ACCEPT_ROLE,
    ROLE_ITEMS,
    checkbox_sha256,
    role_keys,
)
from app.models.policies import PolicyAcceptance, PolicyDocument
from app.schemas.policies import (
    SECTIONS,
    AcceptanceOut,
    AcceptanceText,
    PolicyAcceptIn,
    PolicyDocumentOut,
    PolicyDue,
    PolicyList,
    PolicyStatusOut,
    PolicyVersionOut,
    PolicyVersions,
    RoleItem,
)
from app.services.context import Ctx

MAX_USER_AGENT = 256
_PUBLISHED = PolicyDocument.status == PolicyStatus.PUBLISHED.value


def in_force(now: datetime) -> Any:
    """Version 1 is always in force: there is never a time without a policy."""
    return and_(_PUBLISHED, or_(PolicyDocument.version == 1, PolicyDocument.effective_at <= now))


async def current_versions(db: AsyncSession, now: datetime) -> dict[PolicyKind, int]:
    rows = await db.execute(
        select(PolicyDocument.kind, func.max(PolicyDocument.version))
        .where(in_force(now))
        .group_by(PolicyDocument.kind)
    )
    return {kind: int(version) for kind, version in rows.all()}


# --------------------------------------------------------------------------- reading


def _version_out(doc: PolicyDocument, current: int) -> PolicyVersionOut:
    if doc.published_at is None or doc.effective_at is None:  # never for a PUBLISHED row
        raise NotFoundError
    return PolicyVersionOut(
        kind=doc.kind,
        version=doc.version,
        title=doc.title,
        summary_of_changes=doc.summary_of_changes,
        material=doc.material,
        published_at=doc.published_at,
        effective_at=doc.effective_at,
        current=doc.version == current,
        legal_review=LegalReview(doc.legal_review),
    )


async def current_list(db: AsyncSession) -> PolicyList:
    """The current version of each document, and the words of the acceptance boxes."""
    current = await current_versions(db, get_clock().now())
    docs = (await db.scalars(select(PolicyDocument).where(_PUBLISHED))).all()
    by_key = {(d.kind, d.version): d for d in docs}
    return PolicyList(
        items=[_version_out(by_key[k, current[k]], current[k]) for k in PolicyKind],
        acceptance=[
            AcceptanceText(
                role=role,
                policy=ACCEPT_POLICY,
                acknowledgement=ACCEPT_ROLE[role],
                items=[RoleItem(key=key, text=text) for key, text in items],
            )
            for role, items in ROLE_ITEMS.items()
        ],
    )


async def _published(db: AsyncSession, kind: PolicyKind, version: int) -> PolicyDocument:
    doc = await db.scalar(
        select(PolicyDocument).where(
            PolicyDocument.kind == kind, PolicyDocument.version == version, _PUBLISHED
        )
    )
    if doc is None:
        raise NotFoundError
    return doc


async def read(db: AsyncSession, kind: PolicyKind, version: int | None = None) -> PolicyDocumentOut:
    """One published version (the current one by default) with its text."""
    current = (await current_versions(db, get_clock().now()))[kind]
    doc = await _published(db, kind, version or current)
    versions = await db.scalars(
        select(PolicyDocument.version)
        .where(PolicyDocument.kind == kind, _PUBLISHED)
        .order_by(PolicyDocument.version.desc())
    )
    return PolicyDocumentOut(
        **_version_out(doc, current).model_dump(),
        sections=SECTIONS.validate_python(doc.sections),
        sha256=doc.sha256,
        legal_reviewed_at=doc.legal_reviewed_at,
        versions=list(versions),
    )


def _block_text(block: Mapping[str, Any]) -> str:
    if "text" in block:
        return str(block["text"])
    if block["type"] == "ol":
        return "\n".join(f"{n}. {item}" for n, item in enumerate(block["items"], 1))
    if block["type"] == "ul":
        return "\n".join(f"- {item}" for item in block["items"])
    return "\n".join(" | ".join(row) for row in [block["head"], *block["rows"]])


async def download(db: AsyncSession, kind: PolicyKind, version: int) -> tuple[str, str]:
    """(file name, plain text) of one published version (D368)."""
    doc = await _published(db, kind, version)
    if doc.published_at is None or doc.effective_at is None:
        raise NotFoundError
    review = (
        f"Legal review: recorded {doc.legal_reviewed_at:%Y-%m-%d}"
        if doc.legal_reviewed_at is not None
        else "Legal review: pending. Proposed policy, not yet reviewed by a lawyer."
    )
    parts = [
        f"{doc.title}\nVersion: {doc.version}\nPublished: {doc.published_at:%Y-%m-%d}\n"
        f"Effective: {doc.effective_at:%Y-%m-%d}\n{review}\nSHA-256: {doc.sha256}"
    ]
    for section in doc.sections:
        parts.append(f"{section['id']}  {section['heading']}")
        parts += [_block_text(block) for block in section["blocks"]]
    name = f"devsync-{kind.value.lower().replace('_', '-')}-v{version}.txt"
    return name, "\n\n".join(parts) + "\n"


# --------------------------------------------------------------------------- the gate


async def _missing(db: AsyncSession, user_id: uuid.UUID, now: datetime) -> list[PolicyKind]:
    """The documents this person hasn't accepted in a version that counts now."""
    needed = (
        select(PolicyDocument.kind, func.max(PolicyDocument.version).label("version"))
        .where(in_force(now), or_(PolicyDocument.version == 1, PolicyDocument.material))
        .group_by(PolicyDocument.kind)
        .subquery()
    )
    accepted = (
        select(PolicyAcceptance.id)
        .where(
            PolicyAcceptance.user_id == user_id,
            PolicyAcceptance.kind == needed.c.kind,
            PolicyAcceptance.version >= needed.c.version,
        )
        .exists()
    )
    rows: set[PolicyKind] = set(await db.scalars(select(needed.c.kind).where(~accepted)))
    return [kind for kind in PolicyKind if kind in rows]


async def is_satisfied(db: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    return not await _missing(db, user_id, now)


async def require_current_policy(ctx: Ctx) -> None:
    """403 `POLICY_ACCEPTANCE_REQUIRED`, naming the documents, until each is accepted."""
    missing = await _missing(ctx.db, ctx.uid, ctx.now)
    if missing:
        raise DomainError(
            code=ErrorCode.POLICY_ACCEPTANCE_REQUIRED,
            extra={"documents": [kind.value for kind in missing]},
        )


# --------------------------------------------------------------------------- accepting


async def record(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    role: str,
    versions: Mapping[PolicyKind, int],
    ip: str | None = None,
    user_agent: str | None = None,
) -> int:
    """Write the acceptance rows and their audit entry in the caller's transaction; returns how
    many are new. The caller checked the versions."""
    docs = (
        await db.execute(
            select(PolicyDocument.id, PolicyDocument.kind, PolicyDocument.version).where(
                _PUBLISHED,
                or_(*(
                    and_(PolicyDocument.kind == k, PolicyDocument.version == v)
                    for k, v in versions.items()
                )),
            )
        )
    ).all()  # fmt: skip
    digest = checkbox_sha256(role)
    written = 0
    for document_id, kind, version in docs:
        new = await db.execute(
            insert(PolicyAcceptance)
            .values(
                id=uuid.uuid4(), user_id=user_id, document_id=document_id, kind=kind,
                version=version, role=role, checkbox_text_sha256=digest,
                role_ack_keys=role_keys(role), accepted_at=get_clock().now(),
            )
            .on_conflict_do_nothing(index_elements=["user_id", "document_id"])
        )  # fmt: skip
        written += new.rowcount  # type: ignore[attr-defined]
    if written:
        await write_audit(
            db, action="policy.accepted", entity_type="user", entity_id=user_id,
            actor_id=user_id, actor_role=role, ip=ip,
            after={
                "versions": {k.value: v for k, v in versions.items()},
                "checkbox_text_sha256": digest,
                "user_agent": (user_agent or "")[:MAX_USER_AGENT],
            },
        )  # fmt: skip
    return written


async def record_current(db: AsyncSession, *, user_id: uuid.UUID, role: str) -> None:
    """The current versions, for seeds and the admin command line (after its own question)."""
    versions = await current_versions(db, get_clock().now())
    await record(db, user_id=user_id, role=role, versions=versions)


async def check_versions(
    db: AsyncSession, sent: PolicyVersions, now: datetime, *, later: bool = False
) -> dict[PolicyKind, int]:
    """The versions sent, if each is the current one (or, with `later`, a published one that
    takes effect later); otherwise 409 with the current ones."""
    current = await current_versions(db, now)
    chosen = {PolicyKind(kind): version for kind, version in sent.model_dump().items()}
    published: set[tuple[PolicyKind, int]] = set()
    if later:
        published = {
            (kind, version)
            for kind, version in (
                await db.execute(
                    select(PolicyDocument.kind, PolicyDocument.version).where(_PUBLISHED)
                )
            ).all()
        }
    for kind, version in chosen.items():
        ahead = version > current[kind] and (kind, version) in published
        if version != current[kind] and not ahead:
            raise DomainError(
                code=ErrorCode.POLICY_VERSION_OUTDATED,
                extra={"versions": {k.value: v for k, v in current.items()}},
            )
    return chosen


async def accept(
    ctx: Ctx, body: PolicyAcceptIn, *, ip: str | None, user_agent: str | None
) -> PolicyStatusOut:
    """`POST /me/policy-acceptances`: accepting twice changes nothing. Commits."""
    authorize(ctx.principal, "policy.accept")
    versions = await check_versions(ctx.db, body.versions, ctx.now, later=True)
    await record(
        ctx.db, user_id=ctx.uid, role=ctx.principal.role, versions=versions, ip=ip,
        user_agent=user_agent,
    )  # fmt: skip
    await ctx.db.commit()
    return await status(ctx)


def _due(doc: PolicyDocument) -> PolicyDue:
    if doc.effective_at is None:
        raise NotFoundError
    return PolicyDue(
        kind=doc.kind, version=doc.version, title=doc.title,
        summary_of_changes=doc.summary_of_changes, effective_at=doc.effective_at,
    )  # fmt: skip


async def status(ctx: Ctx) -> PolicyStatusOut:
    """`GET /me/policy-status`."""
    authorize(ctx.principal, "policy.accept")
    missing = await _missing(ctx.db, ctx.uid, ctx.now)
    current = await current_versions(ctx.db, ctx.now)
    docs: Sequence[PolicyDocument] = (
        await ctx.db.scalars(
            select(PolicyDocument)
            .where(_PUBLISHED)
            .order_by(PolicyDocument.kind, PolicyDocument.version)
        )
    ).all()
    rows = (
        await ctx.db.execute(
            select(PolicyAcceptance, PolicyDocument.title)
            .join(PolicyDocument, PolicyDocument.id == PolicyAcceptance.document_id)
            .where(PolicyAcceptance.user_id == ctx.uid)
            .order_by(PolicyAcceptance.accepted_at.desc(), PolicyAcceptance.kind)
        )
    ).all()
    highest: dict[PolicyKind, int] = {}
    for acceptance, _ in rows:
        highest[acceptance.kind] = max(highest.get(acceptance.kind, 0), acceptance.version)
    return PolicyStatusOut(
        satisfied=not missing,
        required=[_due(d) for d in docs if d.kind in missing and d.version == current[d.kind]],
        upcoming=[
            _due(d)
            for d in docs
            if d.material and d.version > max(current[d.kind], highest.get(d.kind, 0))
        ],
        acceptances=[
            AcceptanceOut(
                kind=a.kind, version=a.version, title=title, role=a.role.value,
                accepted_at=a.accepted_at,
            )
            for a, title in rows
        ],
    )  # fmt: skip
