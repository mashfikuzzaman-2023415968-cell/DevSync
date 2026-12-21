"""Appealing a decision (spec §25.6.3 stage 5; D385, D414).

Each party may appeal a decision once, for `dispute.appeal_days` days. The appeal goes to a senior
admin with no stake in the case who neither investigated nor decided it. They confirm the decision,
change or reverse it with a new, previewed result, or send the case back once to a different
investigator; the decision after that is final. If no such admin exists the appeal waits, the money
stays on hold and admins are alerted: nobody who has a stake ever stands in."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.case_eligibility import CaseRole
from app.core import idempotency
from app.core.audit import write_audit
from app.core.authz import DisputeSide, authorize
from app.core.canonical import sha256_hex
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.fair_work_types import AppealResult, AppealStatus, AppealSubject
from app.core.legal_text import LEGAL_BOUNDARY
from app.core.money_types import DisputeStatus as S
from app.core.notification_types import NotificationType as N
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import Appeal, DecisionAcceptance, DisputeDecision
from app.models.money import Dispute
from app.schemas.dispute_process import AppealDecisionIn, AppealIn
from app.schemas.disputes import OutcomeIn, PreviewOut
from app.services import case_sanctions, disputes
from app.services import dispute_decisions as decisions
from app.services import dispute_engine as engine
from app.services import dispute_investigation as cases
from app.services import dispute_stages as stages
from app.services.context import Ctx, require_step_up
from app.services.dispute_offers import after_commit
from app.services.dispute_outcomes import Plan

RESULT_TEXT = {
    AppealResult.CONFIRMED: "The decision stays as it was.",
    AppealResult.MODIFIED: "The decision was changed.",
    AppealResult.REVERSED: "The decision was reversed.",
    AppealResult.RETURNED: "The case goes back for a new investigation by a different admin. The "
    "next decision will be final.",
}


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


# --------------------------------------------------------------------------- the parties


async def file(ctx: Ctx, dispute_id: uuid.UUID, body: AppealIn) -> uuid.UUID:
    """`POST /disputes/{id}/appeals`. The second party may still appeal while the first appeal is
    open, until the same deadline."""
    authorize(ctx.principal, "dispute.statement")
    async with _system() as db:
        d = await stages.load(db, dispute_id, lock=True)
        side = stages.side_of(d, ctx.uid)
        if side is None:
            raise NotFoundError
        authorize(ctx.principal, "dispute.statement", DisputeSide(side))
        row = await decisions.current_decision(db, d.id)
        if d.status not in (S.APPEAL_WINDOW, S.APPEALED) or row is None:
            raise stages.refuse(d, "There is no decision to appeal now.")
        if d.stage_deadline is None or ctx.now > d.stage_deadline:
            raise DomainError(code=ErrorCode.APPEAL_WINDOW_CLOSED)
        if await db.scalar(
            select(DecisionAcceptance.id).where(
                DecisionAcceptance.decision_id == row.id, DecisionAcceptance.user_id == ctx.uid
            )
        ):
            raise stages.refuse(d, "You accepted this decision, so you can't appeal it.")
        await disputes._check_files(db, d.project_id, body.file_ids)
        appeal = Appeal(
            subject=AppealSubject.DECISION.value, dispute_id=d.id, decision_id=row.id,
            appellant_id=ctx.uid, parts=[p.value for p in dict.fromkeys(body.parts)],
            grounds=body.grounds.strip(), overlooked_evidence=body.overlooked_evidence,
            procedural_issue=body.procedural_issue, file_ids=body.file_ids, created_at=ctx.now,
            sha256=sha256_hex({"decision_id": str(row.id), "appellant_id": str(ctx.uid),
                               **body.model_dump(mode="json")}),
        )  # fmt: skip
        db.add(appeal)
        try:
            await db.flush()
        except IntegrityError as exc:
            raise DomainError("You already appealed this decision.",
                              code=ErrorCode.INVALID_STATE) from exc  # fmt: skip
        await write_audit(
            db, action="dispute.appeal_filed", entity_type="dispute", entity_id=d.id,
            actor_id=ctx.uid, actor_role=ctx.principal.role,
            after={"appeal_id": str(appeal.id), "parts": appeal.parts, "sha256": appeal.sha256},
        )  # fmt: skip
        if d.status is S.APPEAL_WINDOW:
            settings = await decisions._settings(db)
            await stages.enter(db, d, S.APPEALED, now=ctx.now, settings=settings, cause="APPEAL",
                               actor=(ctx.uid, ctx.principal.role),
                               deadline=d.stage_deadline)  # fmt: skip
        title = await stages.project_title(db, d)
        await stages.tell(
            db, d, N.APPEAL_FILED, title=f"An appeal in the dispute about “{title}”",
            body="A senior admin who had no part in the decision will review it. Anything the "
                 "decision hasn't carried out yet waits.", now=ctx.now,
        )  # fmt: skip
        if not await cases.eligible(db, d, CaseRole.APPEAL):
            await cases.alert_no_reviewer(db, d, ctx.now)
        await db.commit()
        return appeal.id


async def take_back(ctx: Ctx, appeal_id: uuid.UUID) -> uuid.UUID:
    """The appellant withdraws. If it was the only open appeal, the window goes on to its first
    deadline: nobody gains time by it."""
    authorize(ctx.principal, "dispute.statement")
    async with _system() as db:
        appeal, d = await _load(db, appeal_id)
        if appeal.appellant_id != ctx.uid:
            raise NotFoundError
        if appeal.status != AppealStatus.FILED.value:
            raise InvalidStateTransition(appeal.status, [], "This appeal is already in review.")
        appeal.status = AppealStatus.WITHDRAWN.value
        await db.flush()
        await write_audit(
            db, action="dispute.appeal_withdrawn", entity_type="dispute", entity_id=d.id,
            actor_id=ctx.uid, actor_role=ctx.principal.role, after={"appeal_id": str(appeal.id)},
        )  # fmt: skip
        if not await decisions.open_appeals(db, d.id):
            await stages.enter(
                db, d, S.APPEAL_WINDOW, now=ctx.now, settings=await decisions._settings(db),
                cause="APPEAL_WITHDRAWN", actor=(ctx.uid, ctx.principal.role),
                deadline=d.stage_deadline,
            )  # fmt: skip
        dispute_id = d.id
        await db.commit()
    return dispute_id


async def _load(db: AsyncSession, appeal_id: uuid.UUID) -> tuple[Appeal, Dispute]:
    """The appeal and its case, locked: the money first, then the case, then the appeal."""
    dispute_id = await db.scalar(select(Appeal.dispute_id).where(Appeal.id == appeal_id))
    if dispute_id is None:
        raise NotFoundError
    await engine.load(db, dispute_id, lock=True)
    d = await stages.load(db, dispute_id, lock=True)
    appeal = await db.scalar(
        select(Appeal).where(Appeal.id == appeal_id).with_for_update()
        .execution_options(populate_existing=True)
    )  # fmt: skip
    if appeal is None:
        raise NotFoundError
    return appeal, d


# --------------------------------------------------------------------------- the senior admin


async def claim(ctx: Ctx, appeal_id: uuid.UUID) -> uuid.UUID:
    """`POST /admin/appeals/{id}/claim`: every open appeal of the case, decided together."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        appeal, d = await _load(db, appeal_id)
        if appeal.status != AppealStatus.FILED.value or d.status is not S.APPEALED:
            raise InvalidStateTransition(appeal.status, [], "This appeal isn't waiting any more.")
        await cases.require(db, d, ctx.uid, CaseRole.APPEAL)
        for one in await decisions.open_appeals(db, d.id):
            one.status, one.reviewer_id = AppealStatus.UNDER_REVIEW.value, ctx.uid
        await db.flush()
        await write_audit(
            db, action="dispute.appeal_claimed", entity_type="dispute", entity_id=d.id,
            actor_id=ctx.uid, actor_role="ADMIN", after={"appeal_id": str(appeal.id)},
        )  # fmt: skip
        dispute_id = d.id
        await db.commit()
    return dispute_id


async def _mine(db: AsyncSession, ctx: Ctx, appeal_id: uuid.UUID) -> tuple[Appeal, Dispute]:
    appeal, d = await _load(db, appeal_id)
    await cases.require(db, d, ctx.uid, CaseRole.APPEAL)
    if (
        appeal.status != AppealStatus.UNDER_REVIEW.value
        or appeal.reviewer_id != ctx.uid
        or d.status is not S.APPEALED
    ):
        raise InvalidStateTransition(appeal.status, ["claim"], "Claim this appeal first.")
    return appeal, d


async def preview(ctx: Ctx, appeal_id: uuid.UUID, order: OutcomeIn) -> PreviewOut:
    """What a changed result would do."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        _appeal, d = await _mine(db, ctx, appeal_id)
        settings = await decisions._settings(db)
        act = engine.Act(ctx.uid, ctx.now, "Preview", settings)
        out, _record = await engine.preview(db, d.id, order, act)
        await db.rollback()
    return out


async def decide(
    ctx: Ctx, appeal_id: uuid.UUID, body: AppealDecisionIn, idempotency_key: str | None
) -> uuid.UUID:
    """`POST /admin/appeals/{id}/decision` (step-up). The same key again changes nothing."""
    authorize(ctx.principal, "admin.dispute.resolve")
    require_step_up(ctx)
    key = idempotency.parse_key(idempotency_key)
    fingerprint = idempotency.request_fingerprint(
        "POST", f"/api/v1/admin/appeals/{appeal_id}/decision", body.model_dump(mode="json")
    )
    async with _system() as db:
        case_id: uuid.UUID | None = await db.scalar(
            select(Appeal.dispute_id).where(Appeal.id == appeal_id)
        )
        if case_id is None:
            raise NotFoundError
        if await idempotency.begin(db, user_id=ctx.uid, key=key, fingerprint=fingerprint,
                                   now=ctx.now) is not None:  # fmt: skip
            await db.rollback()
            return case_id
        _appeal, d = await _mine(db, ctx, appeal_id)
        await decisions.check_record(db, d, body)
        first = await decisions.current_decision(db, d.id)
        if first is None:
            raise NotFoundError
        settings = await decisions._settings(db)
        act = engine.Act(ctx.uid, ctx.now, body.summary.strip(), settings)
        record, shown = await _result(db, d, first, body, act)
        d = await stages.load(db, case_id, lock=True)
        measures = await case_sanctions.apply(db, d, body.sanctions, admin_id=ctx.uid, now=ctx.now,
                                              settings=settings)  # fmt: skip
        ended = await case_sanctions.overturn(db, d.id, body, ctx.uid, ctx.now,
                                              keep={m["id"] for m in measures})  # fmt: skip
        row = await decisions.write_record(
            db, d, body, {**record, "sanctions": measures, "sanctions_ended": ended},
            preview_hash=shown, admin=ctx.uid, now=ctx.now, result=body.result,
        )  # fmt: skip
        for one in await decisions.open_appeals(db, d.id):
            one.status, one.reviewer_id = AppealStatus.DECIDED.value, ctx.uid
            one.result, one.decision_id_out, one.decided_at = body.result.value, row.id, ctx.now
        await db.flush()
        plan = await _carry_out(db, d, body, record, act)
        await _tell(db, d, row, body.result, ctx)
        project_id = d.project_id
        await idempotency.complete(db, user_id=ctx.uid, key=key, status_code=200, body={})
        await db.commit()
    await after_commit(project_id, plan, ctx.now)
    return case_id


async def _result(
    db: AsyncSession, d: Dispute, first: DisputeDecision, body: AppealDecisionIn, act: engine.Act
) -> tuple[dict[str, Any], str]:
    if body.outcome is not None and body.preview_hash is not None:
        record = await decisions.previewed(db, d.id, body.outcome, act, body.preview_hash)
        return record, body.preview_hash
    if body.result is AppealResult.RETURNED:
        if await cases.was_returned(db, d.id):
            raise stages.refuse(d, "This case was already sent back once.")
        return {"kind": AppealResult.RETURNED.value}, first.preview_hash
    return dict(first.outcome), first.preview_hash


async def _carry_out(
    db: AsyncSession, d: Dispute, body: AppealDecisionIn, record: dict[str, Any], act: engine.Act
) -> Plan:
    actor = (act.uid, "ADMIN")
    if body.result is AppealResult.RETURNED:
        d.held_outcome = d.held_until = None
        d.outcome = None
        d.assigned_to = d.assigned_at = None
        case = await engine.load(db, d.id, lock=True)
        await decisions._let_work_go_on(db, case, act.now)
        await stages.enter(db, d, S.UNDER_REVIEW, now=act.now, settings=act.settings,
                           cause="RETURNED", actor=actor)  # fmt: skip
        return Plan()
    if body.outcome is not None:
        # The new result replaces the held one. What already applied stays, and this adds to it.
        case = await engine.load(db, d.id, lock=True)
        if body.outcome.kind != "TERMINATION":
            await decisions._let_work_go_on(db, case, act.now)
        d.held_outcome, d.held_until = record, None
        await db.flush()
    return await decisions.finish(db, d, act, cause=body.result.value, actor=actor,
                                  reason=body.summary.strip())  # fmt: skip


async def _tell(
    db: AsyncSession, d: Dispute, row: DisputeDecision, result: AppealResult, ctx: Ctx
) -> None:
    title = await stages.project_title(db, d)
    end = "" if result is AppealResult.RETURNED else f" {decisions.EXTERNAL}"
    await stages.tell(
        db, d, N.APPEAL_DECIDED, title=f"The appeal about “{title}” was decided",
        body=f"{RESULT_TEXT[result]} {row.summary[:400]}{end} {LEGAL_BOUNDARY}", now=ctx.now,
    )  # fmt: skip
