"""What the parties write in a case opened from Phase 14 (spec §25.6.3, §25.10).

Each stage has its own kind of entry: messages while the parties talk directly, statements for the
formal case, and an answer to one question of the investigator. The kind is part of what is sent,
so words meant for the other side in direct resolution can't land in the formal record because the
stage changed meanwhile. Entries are append-only and hashed."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import func, select

from app.core.audit import write_audit
from app.core.authz import DisputeSide, authorize
from app.core.canonical import sha256_hex
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.fair_work_types import InfoRequestStatus, StatementKind
from app.core.money_types import DISPUTE_STATEMENTS_PER_PARTY
from app.core.money_types import DisputeStatus as S
from app.core.notification_types import NotificationType as N
from app.models.fair_work import DisputeInfoRequest
from app.models.money import Dispute, DisputeStatement
from app.schemas.disputes import StatementIn, StatementOut
from app.services import activity, disputes, money_notify
from app.services import dispute_decisions as decisions
from app.services import dispute_stages as stages
from app.services.context import Ctx
from app.services.notifications import EmailSpec, notify
from app.services.people import display_names

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

K = StatementKind
STAGE_KIND = {S.NEGOTIATION: K.NEGOTIATION, S.EVIDENCE: K.STATEMENT}


async def post(db: AsyncSession, ctx: Ctx, d: Dispute, body: StatementIn) -> StatementOut:
    """`POST /disputes/{id}/statements`, on the locked case; commits."""
    side = stages.side_of(d, ctx.uid)
    if side is None:
        if await disputes.participant(db, d.project_id, ctx.uid):
            authorize(ctx.principal, "dispute.statement", DisputeSide(None))  # 403
        raise NotFoundError
    kind, question = await _kind(db, ctx, d, body)
    if question is None:
        await _check_count(db, ctx, d, kind)
    await disputes._check_files(db, d.project_id, body.file_ids)
    await decisions.check_terms(db, d.project_id, body.terms, "terms")
    text = body.body.strip()
    if not text:
        raise DomainError("Write something first.", code=ErrorCode.VALIDATION_ERROR,
                          fields={"body": "Write something first."})  # fmt: skip
    refs = {"terms": body.terms} if body.terms else {}
    row = DisputeStatement(
        dispute_id=d.id, author_id=ctx.uid, body=text, file_ids=body.file_ids, kind=kind.value,
        refs=refs, created_at=ctx.now,
        sha256=sha256_hex({"dispute_id": str(d.id), "author_id": str(ctx.uid), "body": text,
                           "kind": kind.value, "refs": refs,
                           "file_ids": [str(f) for f in body.file_ids]}),
    )  # fmt: skip
    db.add(row)
    await db.flush()
    if question is not None:
        question.status = InfoRequestStatus.ANSWERED.value
        question.answered_statement_id = row.id
        await db.flush()
    await write_audit(
        db, action="dispute.statement", entity_type="dispute", entity_id=d.id, actor_id=ctx.uid,
        actor_role=ctx.principal.role,
        after={"side": side, "kind": kind.value, "files": len(body.file_ids),
               "sha256": row.sha256},
    )  # fmt: skip
    activity.record_system(
        db, project_id=d.project_id, type="dispute.statement", entity_type="DISPUTE",
        entity_id=d.id, actor_id=ctx.uid, subject_id=None,
        data={"dispute_id": d.id, "category": d.category.value, "milestone_id": d.milestone_id},
        at=ctx.now,
    )  # fmt: skip
    await _tell(db, ctx, d, kind)
    if d.status is S.EVIDENCE and await stages.everyone_answered(db, d):
        await stages.to_review(
            db, d, now=ctx.now, settings=await decisions._settings(db), cause="ALL_PARTIES"
        )
    names = await display_names(db, [ctx.uid])
    out = StatementOut(id=row.id, author=names.get(ctx.uid, "You"), side=side, mine=True,
                       body=row.body, file_ids=list(row.file_ids), kind=kind.value,
                       terms=body.terms, created_at=row.created_at)  # fmt: skip
    dispute_id = d.id
    await db.commit()
    money_notify.queue_admin_notice(dispute_id)
    return out


async def _kind(
    db: AsyncSession, ctx: Ctx, d: Dispute, body: StatementIn
) -> tuple[StatementKind, DisputeInfoRequest | None]:
    """The entry's kind for the case's stage, and the question it answers."""
    if body.info_request_id is not None:
        question = await db.scalar(
            select(DisputeInfoRequest)
            .where(DisputeInfoRequest.id == body.info_request_id,
                   DisputeInfoRequest.dispute_id == d.id,
                   DisputeInfoRequest.addressed_to == ctx.uid)
            .with_for_update()
        )  # fmt: skip
        if question is None:
            raise NotFoundError
        if d.status is not S.UNDER_REVIEW or question.status != InfoRequestStatus.OPEN.value:
            raise stages.refuse(d, "This question can't be answered any more.")
        return K.INFO_ANSWER, question
    now = STAGE_KIND.get(d.status)
    if now is None or (body.kind is not None and K(body.kind) is not now):
        raise stages.refuse(
            d, "The case has moved to another stage. Read it again before you write."
            if now is not None else "Statements are taken until the investigation starts.",
        )  # fmt: skip
    return now, None


async def _check_count(db: AsyncSession, ctx: Ctx, d: Dispute, kind: StatementKind) -> None:
    """Twenty a person in each stage, so a long direct talk never uses up the formal case."""
    if await count(db, d.id, ctx.uid, kind) >= DISPUTE_STATEMENTS_PER_PARTY:
        raise DomainError(
            f"You have added {DISPUTE_STATEMENTS_PER_PARTY} statements, the most a party may "
            "in one stage.", code=ErrorCode.INVALID_STATE,
        )  # fmt: skip


async def count(
    db: AsyncSession, dispute_id: uuid.UUID, author: uuid.UUID, kind: StatementKind
) -> int:
    return int(
        await db.scalar(
            select(func.count()).select_from(DisputeStatement).where(
                DisputeStatement.dispute_id == dispute_id, DisputeStatement.author_id == author,
                DisputeStatement.kind == kind.value,
            )
        ) or 0
    )  # fmt: skip


async def _tell(db: AsyncSession, ctx: Ctx, d: Dispute, kind: StatementKind) -> None:
    title = await stages.project_title(db, d)
    for uid in [u for u in stages.parties(d) if u != ctx.uid]:
        await notify(
            db, uid, N.DISPUTE_STATEMENT, title="A new statement in your dispute",
            body=f"The other side wrote in the dispute on “{title}”.", link=stages.link(d.id),
            at=ctx.now, email=EmailSpec("dispute_statement", {"project": title}),
        )  # fmt: skip
        await db.flush()
    if kind is K.INFO_ANSWER and d.assigned_to is not None:
        await notify(
            db, d.assigned_to, N.DISPUTE_STATEMENT, title="Your question was answered",
            body=f"A party answered you in the dispute on “{title}”.",
            link=f"/admin/disputes/{d.id}", at=ctx.now,
        )  # fmt: skip
        await db.flush()
