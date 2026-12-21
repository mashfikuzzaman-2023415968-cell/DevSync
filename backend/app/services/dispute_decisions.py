"""Deciding a dispute (spec §25.6.3 stage 4; D383, D384, D406, D407, D412, D425).

A decision is a hashed, append-only record: what was found and against whom, the terms, evidence
and policy it rests on, the result, and why. It needs all nine checks, at least one item of
evidence and one policy section, and a result previewed by the same code that carries it out.

What an appeal could still change (`dispute_cases.HELD`: money, a split, a review, the end of the
project) waits: it is stored as `held_outcome` and runs exactly once, when the appeal window ends,
when every party accepts, or when the appeal is decided. Directions that keep the work moving apply
at once. A result that can't run when it is due stays held, the money stays where it is, and admins
are alerted; it is never dropped and never half done."""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.case_eligibility import CaseRole
from app.core import dispute_cases as rules
from app.core import idempotency
from app.core.audit import write_audit
from app.core.authz import DisputeSide, authorize
from app.core.canonical import sha256_hex
from app.core.clock import display_time
from app.core.decision_templates import BY_KEY
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.fair_work_types import (
    AppealResult,
    AppealStatus,
    DecisionKind,
    FindingAgainst,
    PolicyKind,
)
from app.core.legal_text import LEGAL_BOUNDARY
from app.core.money_types import AlertSeverity
from app.core.money_types import DisputeOutcome as O
from app.core.money_types import DisputeStatus as S
from app.core.notification_types import NotificationType as N
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import Appeal, DecisionAcceptance, DisputeDecision
from app.models.money import Dispute
from app.models.policies import PolicyDocument
from app.models.projects import Project
from app.schemas.dispute_process import CaseDecisionIn, RecordIn
from app.schemas.disputes import OutcomeIn, PreviewOut
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import agreements, case_sanctions, disputes, policies
from app.services import dispute_engine as engine
from app.services import dispute_investigation as cases
from app.services import dispute_stages as stages
from app.services.context import Ctx, require_step_up
from app.services.dispute_offers import after_commit
from app.services.dispute_outcomes import Case, Plan

BATCH = 200
EXTERNAL = "This decision is final on DevSync. Legal remedies outside DevSync stay open to you."


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


async def _settings(db: AsyncSession) -> PlatformSettingsValues:
    from app.services import platform_settings  # noqa: PLC0415

    _version, values = await platform_settings.get_active(db)
    return values


def _bad(name: str, message: str) -> DomainError:
    return DomainError(message, code=ErrorCode.VALIDATION_ERROR, fields={name: message})


# --------------------------------------------------------------------------- the record


async def policy_sections(db: AsyncSession, d: Dispute) -> dict[str, str]:
    """The sections of the policy that applied when the case opened, id → heading: a case is
    decided by the rules its people had accepted."""
    doc = await db.scalar(
        select(PolicyDocument)
        .where(PolicyDocument.kind == PolicyKind.RIGHTS_POLICY, policies.in_force(d.created_at))
        .order_by(PolicyDocument.version.desc())
        .limit(1)
    )
    return {str(s["id"]): str(s["heading"]) for s in (doc.sections if doc is not None else [])}


async def agreement_terms(db: AsyncSession, project_id: uuid.UUID) -> dict[str, str]:
    """What can be cited of the agreement, key → words: its terms by their keys, and each
    deliverable and criterion as `m<milestone>.<id>` (their ids repeat across milestones)."""
    agreement = await agreements.current(db, project_id)
    if agreement is None:
        return {}
    out = {key: key.replace("_", " ") for key in agreement.terms if key != "milestones"}
    for i, milestone in enumerate(agreement.terms.get("milestones", []), start=1):
        for part in ("deliverables", "acceptance_criteria"):
            for item in milestone.get(part, []):
                out[f"m{i}.{item['id']}"] = f"{milestone.get('name', '')}: {item['text']}"
    return out


async def check_terms(db: AsyncSession, project_id: uuid.UUID, keys: list[str], field: str) -> None:
    if not set(keys) <= set(await agreement_terms(db, project_id)):
        raise _bad(field, "Name terms of this project's agreement.")


async def check_record(db: AsyncSession, d: Dispute, body: RecordIn) -> None:
    """Every reference in the record exists, and the finding is about people of the case."""
    if body.template_key is not None and body.template_key not in BY_KEY:
        raise _bad("template_key", "Choose one of the templates.")
    for item in body.evidence_considered:
        await cases.check_item(db, d, item)
    if not set(body.policy_sections) <= set(await policy_sections(db, d)):
        raise _bad("policy_sections", "Name sections of the policy that applies to this case.")
    await check_terms(db, d.project_id, body.terms_cited, "terms_cited")
    subjects = set(body.finding_subjects)
    people = set(stages.parties(d))
    client = await db.scalar(select(Project.client_id).where(Project.id == d.project_id))
    fits = {
        FindingAgainst.NONE: not subjects,
        FindingAgainst.CLIENT: subjects == {client},
        FindingAgainst.DEVELOPER: bool(subjects) and client not in subjects,
        FindingAgainst.BOTH: client in subjects and len(subjects) > 1,
    }
    if not subjects <= people or not fits[body.finding_against]:
        raise _bad("finding_subjects", "Name the parties this finding is about.")


async def write_record(
    db: AsyncSession, d: Dispute, body: RecordIn, outcome: dict[str, Any], *,
    preview_hash: str, admin: uuid.UUID, now: datetime, result: AppealResult | None = None,
) -> DisputeDecision:  # fmt: skip
    kind = DecisionKind.DECISION if result is None else DecisionKind.APPEAL
    content = {
        "dispute_id": str(d.id), "kind": kind.value, "decided_by": str(admin),
        **body.model_dump(mode="json", include=set(RecordIn.model_fields)),
        "outcome": outcome, "appeal_result": result.value if result else None,
    }  # fmt: skip
    row = DisputeDecision(
        dispute_id=d.id, kind=kind.value, decided_by=admin, template_key=body.template_key,
        summary=body.summary.strip(), terms_cited=body.terms_cited,
        evidence_considered=[e.model_dump() for e in body.evidence_considered],
        policy_sections=body.policy_sections, checklist=body.checklist,
        findings=body.findings.strip(), finding_against=body.finding_against.value,
        finding_subjects=body.finding_subjects, outcome=outcome, preview_hash=preview_hash,
        explanation=body.explanation.strip(), appeal_result=result.value if result else None,
        sha256=sha256_hex(content), created_at=now,
    )  # fmt: skip
    db.add(row)
    await db.flush()
    await write_audit(
        db, action="dispute.decision" if result is None else "dispute.appeal_decision",
        entity_type="dispute", entity_id=d.id, actor_id=admin, actor_role="ADMIN",
        after={"decision_id": str(row.id), "sha256": row.sha256, "outcome": outcome["kind"],
               "finding_against": row.finding_against, "appeal_result": row.appeal_result},
    )  # fmt: skip
    return row


# --------------------------------------------------------------------------- deciding


async def _ready(db: AsyncSession, ctx: Ctx, dispute_id: uuid.UUID) -> Dispute:
    """The case, if this admin may decide it now."""
    d = await stages.load(db, dispute_id, lock=True)
    if d.process_version == 1:
        raise stages.refuse(d, "This case uses the earlier process.")
    if d.status is not S.UNDER_REVIEW:
        raise stages.refuse(d, "A case is decided during its investigation.")
    await cases.require(db, d, ctx.uid, CaseRole.DECIDE)
    cases.require_assigned(d, ctx.uid)
    return d


def _act(ctx: Ctx, settings: PlatformSettingsValues, reason: str) -> engine.Act:
    return engine.Act(ctx.uid, ctx.now, reason, settings)


async def preview(ctx: Ctx, dispute_id: uuid.UUID, order: OutcomeIn) -> PreviewOut:
    """`POST /admin/disputes/{id}/decision/preview`: changes nothing."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with _system() as db:
        await engine.load(db, dispute_id, lock=True)  # the money first, then the case
        await _ready(db, ctx, dispute_id)
        out, _record = await engine.preview(
            db, dispute_id, order, _act(ctx, await _settings(db), "Preview")
        )
        await db.rollback()
    return out


async def previewed(
    db: AsyncSession, dispute_id: uuid.UUID, order: OutcomeIn, act: engine.Act, shown: str
) -> dict[str, Any]:
    """The record of what the order does now, if that is what the admin was shown."""
    out, record = await engine.preview(db, dispute_id, order, act)
    if not hmac.compare_digest(shown, out.preview_hash):
        raise DomainError(code=ErrorCode.PREVIEW_STALE)
    return record


async def decide(
    ctx: Ctx, dispute_id: uuid.UUID, body: CaseDecisionIn, idempotency_key: str | None
) -> None:
    """`POST /admin/disputes/{id}/decision` (step-up). The same key again changes nothing."""
    authorize(ctx.principal, "admin.dispute.resolve")
    require_step_up(ctx)
    key = idempotency.parse_key(idempotency_key)
    fingerprint = idempotency.request_fingerprint(
        "POST", f"/api/v1/admin/disputes/{dispute_id}/decision", body.model_dump(mode="json")
    )
    async with _system() as db:
        if await idempotency.begin(db, user_id=ctx.uid, key=key, fingerprint=fingerprint,
                                   now=ctx.now) is not None:  # fmt: skip
            await db.rollback()
            return
        await engine.load(db, dispute_id, lock=True)
        d = await _ready(db, ctx, dispute_id)
        await check_record(db, d, body)
        settings = await _settings(db)
        act = _act(ctx, settings, body.summary.strip())
        record = await previewed(db, dispute_id, body.outcome, act, body.preview_hash)
        d = await stages.load(db, dispute_id, lock=True)
        measures = await case_sanctions.apply(db, d, body.sanctions, admin_id=ctx.uid, now=ctx.now,
                                              settings=settings)  # fmt: skip
        await case_sanctions.end_protection(db, d.id, ctx.uid, ctx.now)
        row = await write_record(
            db, d, body, {**record, "sanctions": measures}, preview_hash=body.preview_hash,
            admin=ctx.uid, now=ctx.now,
        )  # fmt: skip
        final = await cases.was_returned(db, d.id)
        plan = await settle(db, d, record, act, final=final)
        if final:
            await case_sanctions.finalise(db, d.id, ctx.now)
        d.decided_by, d.decision_reason = ctx.uid, row.summary
        await _tell_decided(db, d, row, final=final, now=ctx.now)
        project_id = d.project_id
        await idempotency.complete(db, user_id=ctx.uid, key=key, status_code=200, body={})
        await db.commit()
    await after_commit(project_id, plan, ctx.now)


async def settle(
    db: AsyncSession, d: Dispute, record: dict[str, Any], act: engine.Act, *, final: bool
) -> Plan:
    """Put a first decision in place: hold what an appeal could change, carry out the rest, and
    open the appeal window. The decision after a returned case has no appeal and runs whole."""
    order = engine.order_of(record)
    held = rules.is_held(O(order.kind)) and not final
    case = await engine.load(db, d.id, lock=True)
    plan = Plan()
    if held and order.kind == "TERMINATION":
        await disputes.pause(db, case.project, d, act.now)  # D406: nothing starts meanwhile
    else:
        await _let_work_go_on(db, case, act.now)  # D412
    if not held:
        plan = await engine.run(db, case, order, act)
        d.outcome = engine.record_of(order, plan)
    to = rules.after_decision(returned=final)
    if to is S.RESOLVED:
        d.resolved_at = act.now
        d.decided_by, d.decision_reason = act.uid, act.reason
    await stages.enter(db, d, to, now=act.now, settings=act.settings, cause="DECISION",
                       actor=(act.uid, "ADMIN"))  # fmt: skip
    if held:
        d.held_outcome, d.held_until = record, d.stage_deadline
    await db.flush()
    return plan


async def _let_work_go_on(db: AsyncSession, case: Case, now: datetime) -> None:
    if case.d.blocking:
        case.d.blocking = False
        await db.flush()
        await disputes.resume_if_clear(db, case.project, now)


async def _tell_decided(
    db: AsyncSession, d: Dispute, row: DisputeDecision, *, final: bool, now: datetime
) -> None:
    title = await stages.project_title(db, d)
    until = display_time(d.stage_deadline) if d.stage_deadline else ""
    if final:
        rest = EXTERNAL
    elif d.held_outcome is not None:
        rest = (f"You can appeal until {until}. The result is carried out after that, or as soon "
                "as everyone accepts the decision.")  # fmt: skip
    else:
        rest = f"The result applies from now. You can appeal until {until}."
    await stages.tell(
        db, d, N.DISPUTE_DECISION, title=f"A decision on the dispute about “{title}”",
        body=f"{row.summary[:400]} {rest} {LEGAL_BOUNDARY}", now=now,
    )  # fmt: skip


# --------------------------------------------------------------------------- the end


async def current_decision(db: AsyncSession, dispute_id: uuid.UUID) -> DisputeDecision | None:
    """The first decision of the case as it stands (an appeal is against this one)."""
    return await db.scalar(
        select(DisputeDecision)
        .where(DisputeDecision.dispute_id == dispute_id,
               DisputeDecision.kind == DecisionKind.DECISION.value)
        .order_by(DisputeDecision.created_at.desc(), DisputeDecision.id.desc()).limit(1)
    )  # fmt: skip


async def finish(
    db: AsyncSession, d: Dispute, act: engine.Act, *, cause: str,
    actor: tuple[uuid.UUID, str] | None = None, reason: str | None = None,
) -> Plan:  # fmt: skip
    """The case ends: the held result runs, once. The caller holds the money and the case locks;
    the state change in the same transaction is what stops a second run."""
    plan = Plan()
    if d.held_outcome is not None:
        case = await engine.load(db, d.id, lock=True)
        order = engine.order_of(d.held_outcome)
        plan = await engine.run(db, case, order, act)
        d.outcome = engine.record_of(order, plan)
        d.held_outcome = d.held_until = None
    await case_sanctions.finalise(db, d.id, act.now)
    d.resolved_at = act.now
    if reason is not None:
        d.decided_by, d.decision_reason = act.uid, reason
    await stages.enter(db, d, S.RESOLVED, now=act.now, settings=act.settings, cause=cause,
                       actor=actor)  # fmt: skip
    title = await stages.project_title(db, d)
    await stages.tell(
        db, d, N.OUTCOME_EXECUTED, title=f"The decision on “{title}” was carried out",
        body="The case has ended. Open it to see the result and what changed.", now=act.now,
    )  # fmt: skip
    return plan


async def finish_due(now: datetime) -> dict[str, int]:
    """`disputes.advance`'s last part: appeal windows that ended without an appeal."""
    async with _system() as db:
        due = list(
            await db.scalars(
                select(Dispute.id)
                .where(Dispute.process_version != 1, Dispute.status == S.APPEAL_WINDOW,
                       Dispute.stage_deadline < now)
                .order_by(Dispute.stage_deadline, Dispute.id).limit(BATCH)
            )
        )  # fmt: skip
    done = failed = 0
    for dispute_id in due:
        try:
            done += await _finish_one(dispute_id, now)
        except DomainError as exc:
            await _alert_not_executed(dispute_id, exc, now)
            failed += 1
    return {"finished": done, "not_executed": failed}


async def _finish_one(dispute_id: uuid.UUID, now: datetime) -> int:
    async with _system() as db:
        await engine.load(db, dispute_id, lock=True)
        d = await stages.load(db, dispute_id, lock=True)
        if d.status is not S.APPEAL_WINDOW or d.stage_deadline is None or d.stage_deadline >= now:
            return 0
        if d.decided_by is None or d.decision_reason is None:
            raise RuntimeError("a decided case without its decision")
        act = engine.Act(d.decided_by, now, d.decision_reason, await _settings(db))
        plan = await finish(db, d, act, cause="WINDOW_ENDED")
        project_id = d.project_id
        await db.commit()
    await after_commit(project_id, plan, now)
    return 1


async def _alert_not_executed(dispute_id: uuid.UUID, exc: DomainError, now: datetime) -> None:
    """D407: the case keeps its state and its hold; admins hear about it once."""
    from app.services import admin_alerts  # noqa: PLC0415

    async with _system() as db:
        await admin_alerts.raise_alert(
            db, type_="dispute.outcome_not_executed", severity=AlertSeverity.CRITICAL,
            entity_type="dispute", entity_id=dispute_id,
            message="A dispute's decision can't be carried out as things stand. The money stays "
            "on hold.", details={"why": exc.message[:500]}, now=now,
        )  # fmt: skip
        await db.commit()


async def accept(ctx: Ctx, dispute_id: uuid.UUID, key: str | None = None) -> None:
    """`POST /disputes/{id}/accept-decision`: once every party has accepted, nothing waits any
    more. Accepting ends your own right to appeal this decision."""
    authorize(ctx.principal, "dispute.statement")
    plan: Plan | None = None
    async with _system() as db:
        if not await stages.first_time(db, ctx, key, f"/disputes/{dispute_id}/accept-decision"):
            return
        await engine.load(db, dispute_id, lock=True)
        d = await stages.load(db, dispute_id, lock=True)
        side = stages.side_of(d, ctx.uid)
        if side is None:
            raise NotFoundError
        authorize(ctx.principal, "dispute.statement", DisputeSide(side))
        row = await current_decision(db, d.id)
        if d.status is not S.APPEAL_WINDOW or row is None:
            raise stages.refuse(d, "There is no decision to accept now.")
        db.add(DecisionAcceptance(decision_id=row.id, user_id=ctx.uid, accepted_at=ctx.now))
        try:
            await db.flush()
        except IntegrityError as exc:
            raise DomainError("You already accepted this decision.",
                              code=ErrorCode.INVALID_STATE) from exc  # fmt: skip
        await write_audit(
            db, action="dispute.decision_accepted", entity_type="dispute", entity_id=d.id,
            actor_id=ctx.uid, actor_role=ctx.principal.role, after={"decision_id": str(row.id)},
        )  # fmt: skip
        accepted = set(
            await db.scalars(
                select(DecisionAcceptance.user_id).where(DecisionAcceptance.decision_id == row.id)
            )
        )
        others = [u for u in stages.parties(d) if u not in accepted]
        if others:
            title = await stages.project_title(db, d)
            await stages.tell(
                db, d, N.DECISION_ACCEPTED, title="The other side accepted the decision",
                body=f"The decision on the dispute about “{title}” is carried out when everyone "
                     "has accepted it, or when the time to appeal ends.", now=ctx.now, to=others,
                email=False,
            )  # fmt: skip
        else:
            act = engine.Act(row.decided_by, ctx.now, row.summary, await _settings(db))
            plan = await finish(db, d, act, cause="ACCEPTED", actor=(ctx.uid, ctx.principal.role))
        project_id = d.project_id
        await stages.finished(db, ctx, key)
        await db.commit()
    if plan is not None:
        await after_commit(project_id, plan, ctx.now)


async def open_appeals(db: AsyncSession, dispute_id: uuid.UUID) -> list[Appeal]:
    return list(
        await db.scalars(
            select(Appeal)
            .where(Appeal.dispute_id == dispute_id,
                   Appeal.status.in_([AppealStatus.FILED.value, AppealStatus.UNDER_REVIEW.value]))
            .order_by(Appeal.created_at, Appeal.id).with_for_update()
        )
    )  # fmt: skip
