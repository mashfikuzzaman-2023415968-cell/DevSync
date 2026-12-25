"""Reading a case (spec §25.6.7, §25.11; policy 14.1–14.3): the parties, the project's other
participants, and admins, each their own part.

- A **party** reads the claim, every statement and offer, questions addressed to them, the
  decisions and the appeals. Who the admin is stays out of it.
- An **observer** (another participant) reads the category, the stage and, once the case is over,
  its result. In a case about someone's conduct they read no names and no reasons: an allegation
  is not a finding, and teammates are not its audience.
- An **admin** reads everything, with what they may do next and why not."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.case_eligibility import CaseRole
from app.core import dispute_cases as rules
from app.core.authz import authorize
from app.core.decision_templates import TEMPLATES
from app.core.errors import NotFoundError
from app.core.fair_work_types import (
    AppealStatus,
    InfoRequestStatus,
    OfferStatus,
    SanctionSource,
    SanctionStatus,
    StatementKind,
)
from app.core.money_types import DISPUTE_STATEMENTS_PER_PARTY as MOST
from app.core.money_types import OPEN_DISPUTES, DisputeOrigin
from app.core.money_types import DisputeCategory as C
from app.core.money_types import DisputeStatus as S
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import (
    Appeal,
    DecisionAcceptance,
    DisputeAssignment,
    DisputeDecision,
    DisputeInfoRequest,
    DisputeNote,
    SettlementOffer,
    UserSanction,
)
from app.models.formation import TeamMember
from app.models.identity import User
from app.models.money import Dispute, DisputeStatement, Escrow
from app.models.projects import Project
from app.models.workspace import ActivityEvent
from app.schemas.dispute_process import (
    AppealOut,
    AssignmentOut,
    CaseSanction,
    DecisionOut,
    EvidenceRef,
    InfoRequestOut,
    ListedCriterion,
    NamedShare,
    NoteOut,
    OfferOut,
    OutcomeFacts,
)
from app.schemas.dispute_views import (
    AdminCaseDetail,
    AdminCaseProcess,
    AgreementTermRef,
    AppealList,
    AppealQueue,
    AppealQueueItem,
    CaseEvent,
    CasePerson,
    CaseProcess,
    CaseView,
    DisputeOverview,
    NamedAdmin,
    NoteList,
    OfferList,
    PolicySectionRef,
    TemplateList,
    TemplateOut,
)
from app.schemas.disputes import OutcomeOut, SplitMember
from app.services import case_manifest, disputes
from app.services import dispute_decisions as decisions
from app.services import dispute_engine as engine
from app.services import dispute_investigation as cases
from app.services import dispute_offers as offers
from app.services import dispute_outcomes as old
from app.services import dispute_stages as stages
from app.services.context import Ctx
from app.services.people import display_names

GONE = "Deleted user"
AN_ADMIN = "An admin"
A_PARTICIPANT = "A participant"
# Cases about someone's conduct: other participants read that one exists, never about whom.
PRIVATE = frozenset({C.MISCONDUCT, C.CONFIDENTIALITY, C.INTELLECTUAL_PROPERTY, C.COMMUNICATION,
                     C.ABANDONMENT})  # fmt: skip
PRIVATE_REASON = "The people in this dispute can read the reasons."
SETTLED_REASON = "Both sides agreed on this result."
DECIDED = (S.APPEAL_WINDOW, S.APPEALED)
OVER = (S.SETTLED, S.RESOLVED, S.WITHDRAWN, S.CLOSED)
RESOLVED = (S.RESOLVED, S.SETTLED, S.CLOSED)
OVERDUE_REVIEW_DAYS = 7  # D411
PAGE = 25
NOT_NOW = {
    S.NEGOTIATION: "The parties are trying to settle this themselves.",
    S.EVIDENCE: "The parties can add statements until this stage ends.",
    S.UNDER_REVIEW: "Claim this case to decide it.",
    S.APPEAL_WINDOW: "This case is decided. The parties can still appeal.",
    S.APPEALED: "A senior admin reviews the appeal.",
}


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


# --------------------------------------------------------------------------- shared parts


async def _member_names(db: AsyncSession, ids: list[str]) -> dict[str, tuple[uuid.UUID, str]]:
    wanted = [uuid.UUID(i) for i in ids]
    rows = (await db.execute(
        select(TeamMember.id, TeamMember.developer_id, User.display_name)
        .join(User, User.id == TeamMember.developer_id).where(TeamMember.id.in_(wanted))
    )).all()  # fmt: skip
    return {str(mid): (uid, name) for mid, uid, name in rows}


async def outcome_facts(
    db: AsyncSession, record: dict[str, Any], reader: uuid.UUID | None, client: uuid.UUID | None
) -> OutcomeFacts:
    """A stored result for a reader (None: an admin). Members see their own amount only."""
    shares = dict(record.get("shares") or {})
    names = await _member_names(db, list(shares)) if shares else {}
    mine = None
    if reader is not None:
        paid = (
            record.get("refund_paisa") if reader == client
            else (record.get("paid_by_user") or {}).get(str(reader))
        )  # fmt: skip
        mine = int(paid) if paid else None
    return OutcomeFacts(
        kind=str(record["kind"]), release_bp=record.get("release_bp"),
        extra_days=record.get("extra_days"), due_date=record.get("due_date"),
        released_paisa=int(record.get("released_paisa") or 0),
        refund_paisa=int(record.get("refund_paisa") or 0), your_amount_paisa=mine,
        shares=[NamedShare(name=names.get(k, (None, GONE))[1], share_bp=int(v))
                for k, v in shares.items()],
        unmet_criteria=[ListedCriterion.model_validate(u)
                        for u in record.get("unmet_criteria") or []],
    )  # fmt: skip


async def _offers(
    db: AsyncSession, d: Dispute, reader: uuid.UUID | None, client: uuid.UUID | None
) -> list[OfferOut]:
    rows = list(await db.scalars(
        select(SettlementOffer).where(SettlementOffer.dispute_id == d.id)
        .order_by(SettlementOffer.created_at, SettlementOffer.id)))  # fmt: skip
    names = await display_names(db, [o.offered_by for o in rows])
    return [
        OfferOut(
            id=o.id, offered_by=names.get(o.offered_by, GONE), mine=o.offered_by == reader,
            outcome=await outcome_facts(db, o.outcome, reader, client), message=o.message,
            status=o.status, created_at=o.created_at, responded_at=o.responded_at,
        )
        for o in rows
    ]  # fmt: skip


async def _questions(
    db: AsyncSession, d: Dispute, reader: uuid.UUID | None
) -> list[InfoRequestOut]:
    q = select(DisputeInfoRequest).where(DisputeInfoRequest.dispute_id == d.id)
    if reader is not None:
        q = q.where(DisputeInfoRequest.addressed_to == reader)
    rows = list(await db.scalars(q.order_by(DisputeInfoRequest.created_at, DisputeInfoRequest.id)))
    names = await display_names(db, [r.addressed_to for r in rows])
    return [
        InfoRequestOut(
            id=r.id, addressed_to=r.addressed_to, addressed_name=names.get(r.addressed_to, GONE),
            question=r.question, due_at=r.due_at, status=r.status,
            answered_statement_id=r.answered_statement_id, created_at=r.created_at,
        )
        for r in rows
    ]  # fmt: skip


async def _decisions(
    db: AsyncSession, d: Dispute, reader: uuid.UUID | None, client: uuid.UUID | None,
    *, hide_files: bool = False,
) -> list[DecisionOut]:  # fmt: skip
    rows = list(await db.scalars(
        select(DisputeDecision).where(DisputeDecision.dispute_id == d.id)
        .order_by(DisputeDecision.created_at, DisputeDecision.id)))  # fmt: skip
    people = {uid for r in rows for uid in (*r.finding_subjects, r.decided_by)}
    names = await display_names(db, people)

    def measures(record: dict[str, Any]) -> list[CaseSanction]:
        return [
            CaseSanction(id=s["id"], name=names.get(uuid.UUID(s["user_id"]), GONE), kind=s["kind"],
                         scopes=s["scopes"], ends_at=s["ends_at"])
            for s in record.get("sanctions") or [] if reader is None or s["user_id"] == str(reader)
        ]  # fmt: skip

    return [
        DecisionOut(
            id=r.id, kind=r.kind, decided_by=names.get(r.decided_by) if reader is None else None,
            summary=r.summary, terms_cited=list(r.terms_cited),
            evidence_considered=[EvidenceRef.model_validate(e) for e in r.evidence_considered
                                 if not (hide_files and e["kind"] == "FILE")],
            policy_sections=list(r.policy_sections), findings=r.findings,
            finding_against=r.finding_against,
            finding_subjects=[names.get(u, GONE) for u in r.finding_subjects],
            outcome=await outcome_facts(db, r.outcome, reader, client),
            sanctions=measures(r.outcome), explanation=r.explanation,
            appeal_result=r.appeal_result, sha256=r.sha256, created_at=r.created_at,
        )
        for r in rows
    ]  # fmt: skip


async def _case_sanctions(db: AsyncSession, d: Dispute) -> list[CaseSanction]:
    rows = list(await db.scalars(
        select(UserSanction).where(
            UserSanction.source == SanctionSource.DISPUTE.value, UserSanction.source_id == d.id,
            UserSanction.status.in_([SanctionStatus.ACTIVE, SanctionStatus.FINAL]))
        .order_by(UserSanction.created_at, UserSanction.id)))  # fmt: skip
    names = await display_names(db, [r.user_id for r in rows])
    return [
        CaseSanction(id=r.id, name=names.get(r.user_id, GONE), kind=r.kind, scopes=r.scopes,
                     ends_at=r.ends_at, status=r.status, protective=r.protective)
        for r in rows
    ]  # fmt: skip


async def _appeals(
    db: AsyncSession, d: Dispute, reader: uuid.UUID | None, *, hide_files: bool = False
) -> list[AppealOut]:
    rows = list(await db.scalars(
        select(Appeal).where(Appeal.dispute_id == d.id).order_by(Appeal.created_at, Appeal.id)
    ))  # fmt: skip
    names = await display_names(db, [a.appellant_id for a in rows])
    return [
        AppealOut(
            id=a.id, dispute_id=a.dispute_id, appellant=names.get(a.appellant_id, GONE),
            mine=a.appellant_id == reader, parts=a.parts, grounds=a.grounds,
            overlooked_evidence=a.overlooked_evidence, procedural_issue=a.procedural_issue,
            file_ids=None if hide_files and a.appellant_id != reader else list(a.file_ids),
            status=a.status, result=a.result, created_at=a.created_at, decided_at=a.decided_at,
        )
        for a in rows
    ]  # fmt: skip


async def _accepted(db: AsyncSession, decision: DisputeDecision | None) -> dict[uuid.UUID, str]:
    if decision is None:
        return {}
    ids = list(await db.scalars(
        select(DecisionAcceptance.user_id).where(DecisionAcceptance.decision_id == decision.id)
        .order_by(DecisionAcceptance.accepted_at)))  # fmt: skip
    names = await display_names(db, ids)
    return {uid: names.get(uid, GONE) for uid in ids}


def _events(d: Dispute) -> list[CaseEvent]:
    return [CaseEvent.model_validate(e) for e in d.events]


async def _result(db: AsyncSession, d: Dispute, *, party: bool) -> OutcomeOut | None:
    """The result as participants read it. While it can still be appealed only the parties do."""
    record = d.outcome or d.held_outcome
    if record is None or d.status is S.WITHDRAWN or not (party or d.status in OVER):
        return None
    decision = await decisions.current_decision(db, d.id)
    at = d.resolved_at or (decision.created_at if decision is not None else None)
    if at is None:
        return None
    reason = d.decision_reason or SETTLED_REASON
    if not party and d.category in PRIVATE:
        reason = PRIVATE_REASON
    return OutcomeOut(kind=record["kind"], release_bp=record.get("release_bp"), reason=reason,
                      decided_at=at, waiting=d.held_outcome is not None)  # fmt: skip


# --------------------------------------------------------------------------- party, observer


async def get_case(ctx: Ctx, dispute_id: uuid.UUID) -> CaseView:
    """`GET /disputes/{id}`: the party's view or the observer's; 404 for anyone else."""
    authorize(ctx.principal, "dispute.read")
    if ctx.principal.is_admin:
        raise NotFoundError  # admins read cases through /admin/disputes (§14.17)
    async with _system() as db:
        return await _case_view(db, ctx, await stages.load(db, dispute_id))


async def _case_view(db: AsyncSession, ctx: Ctx, d: Dispute) -> CaseView:
    side = stages.side_of(d, ctx.uid)
    if d.origin == DisputeOrigin.ADMIN.value and side is None and d.opened_by == ctx.uid:
        raise NotFoundError
    base = await disputes._view(db, ctx, d)
    if d.process_version == 1:
        return CaseView(**base.model_dump(), process=None)
    party = side is not None
    changes: dict[str, Any] = {
        "stage_deadline": d.stage_deadline, "outcome": await _result(db, d, party=party),
        "can_post_statement": False, "can_withdraw": False, "statements_left": 0,
    }  # fmt: skip
    if d.origin == DisputeOrigin.ADMIN.value:
        changes["opener"] = AN_ADMIN
    if not party:
        if d.category in PRIVATE:
            changes |= {"opener": changes.get("opener", A_PARTICIPANT),
                        "respondent": A_PARTICIPANT,
                        "subject": A_PARTICIPANT if d.subject_user_id else None}  # fmt: skip
        changes["side"] = None
        return CaseView(**{**base.model_dump(), **changes}, process=None)
    kind = {S.NEGOTIATION: StatementKind.NEGOTIATION, S.EVIDENCE: StatementKind.STATEMENT}.get(
        d.status
    )
    if kind is not None:
        used = sum(1 for s in base.statements if s.mine and s.kind == kind.value)
        changes["statements_left"] = max(0, MOST - used)
        changes["can_post_statement"] = used < MOST
        changes["can_withdraw"] = side == "OPENER" and d.origin == DisputeOrigin.PARTY.value
    process = await _process(db, ctx, d, side=str(side))
    record = d.outcome or d.held_outcome
    if record is not None:
        client = await _client(db, d)
        changes["your_amount_paisa"] = (
            await outcome_facts(db, record, ctx.uid, client)
        ).your_amount_paisa
    return CaseView(**{**base.model_dump(), **changes}, process=process)


async def _client(db: AsyncSession, d: Dispute) -> uuid.UUID | None:
    return await db.scalar(select(Project.client_id).where(Project.id == d.project_id))


async def _process(db: AsyncSession, ctx: Ctx, d: Dispute, *, side: str) -> CaseProcess:
    client = await _client(db, d)
    # The reviewer in a review dispute never sees which files the reviewee chose (D226).
    hide = d.category is C.UNFAIR_REVIEW and side == "RESPONDENT"
    made = await _offers(db, d, ctx.uid, client)
    decision = await decisions.current_decision(db, d.id)
    accepted = await _accepted(db, decision)
    filed = await _appeals(db, d, ctx.uid, hide_files=hide)
    possible: list[Any] = []
    members: list[SplitMember] = []
    open_offer = any(o.status == OfferStatus.OPEN.value for o in made)
    if d.status is S.NEGOTIATION:
        case = await old.load_case(db, d.id, lock=False)
        possible = [o.value for o in offers.offerable(await engine.state_of(db, case))]
        members = (await old._detail(db, ctx, case)).split_members
    in_window = d.stage_deadline is not None and ctx.now <= d.stage_deadline
    decision_open = d.status in DECIDED and in_window and decision is not None
    appealed = decision is not None and bool(
        await db.scalar(
            select(func.count()).select_from(Appeal).where(
                Appeal.decision_id == decision.id, Appeal.appellant_id == ctx.uid)
        )
    )  # fmt: skip
    return CaseProcess(
        events=_events(d), requested_text=d.requested_text,
        file_ids=None if hide else list(d.file_ids), offers=made, offer_outcomes=possible,
        split_members=members, questions=await _questions(db, d, ctx.uid),
        decisions=await _decisions(db, d, ctx.uid, client, hide_files=hide), appeals=filed,
        accepted_by=list(accepted.values()), you_accepted=ctx.uid in accepted,
        waiting_to_run=d.held_outcome is not None,
        can_offer=d.status is S.NEGOTIATION and bool(possible) and not open_offer,
        can_escalate=d.status is S.NEGOTIATION,
        can_accept=d.status is S.APPEAL_WINDOW and ctx.uid not in accepted,
        can_appeal=decision_open and ctx.uid not in accepted and not appealed,
        closed_at=d.closed_at, closing_note=d.closing_note,
    )  # fmt: skip


async def _party_case(db: AsyncSession, ctx: Ctx, dispute_id: uuid.UUID) -> Dispute:
    d = await stages.load(db, dispute_id)
    if stages.side_of(d, ctx.uid) is None:
        raise NotFoundError
    return d


async def list_offers(ctx: Ctx, dispute_id: uuid.UUID) -> OfferList:
    authorize(ctx.principal, "dispute.statement")
    async with _system() as db:
        d = await _party_case(db, ctx, dispute_id)
        return OfferList(items=await _offers(db, d, ctx.uid, await _client(db, d)))


async def list_appeals(ctx: Ctx, dispute_id: uuid.UUID) -> AppealList:
    authorize(ctx.principal, "dispute.statement")
    async with _system() as db:
        d = await _party_case(db, ctx, dispute_id)
        hide = d.category is C.UNFAIR_REVIEW and stages.side_of(d, ctx.uid) == "RESPONDENT"
        return AppealList(items=await _appeals(db, d, ctx.uid, hide_files=hide))


# --------------------------------------------------------------------------- admins


async def admin_case(ctx: Ctx, dispute_id: uuid.UUID) -> AdminCaseDetail:
    """`GET /admin/disputes/{id}`."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        out = await _admin_case(db, ctx, dispute_id)
        await case_manifest.viewed(db, ctx, dispute_id)  # §25.9: reading a case is logged
        await db.commit()
        return out


async def _admin_case(db: Any, ctx: Ctx, dispute_id: uuid.UUID) -> AdminCaseDetail:
    case = await old.load_case(db, dispute_id, lock=False)
    base = await old._detail(db, ctx, case)
    if case.d.process_version == 1:
        return AdminCaseDetail(**base.model_dump(), process=None)
    d = case.d
    process = await _admin_process(db, ctx, d)
    possible: list[Any] = []
    if d.status in (S.EVIDENCE, S.UNDER_REVIEW, S.APPEALED):
        possible = [o.value for o in rules.outcomes(await engine.state_of(db, case))]
    opener = await display_names(db, [d.opened_by])
    changes = {
        "stage_deadline": d.stage_deadline, "allowed_outcomes": possible,
        "opener": opener.get(d.opened_by, GONE),
        "outcome": await _result(db, d, party=True), "can_decide": process.can_decide_now,
        "cannot_decide_reason": None if process.can_decide_now else _why_not_now(d, process),
    }  # fmt: skip
    return AdminCaseDetail(**{**base.model_dump(), **changes}, process=process)


def _why_not_now(d: Dispute, p: AdminCaseProcess) -> str:
    if p.conflict is not None:
        return p.conflict
    return NOT_NOW.get(d.status, "This dispute is over.")


async def _admin_process(db: AsyncSession, ctx: Ctx, d: Dispute) -> AdminCaseProcess:
    client = await _client(db, d)
    me = await db.get(User, ctx.uid)
    senior = bool(me is not None and me.admin_senior)
    appeals_ = list(await db.scalars(select(Appeal).where(Appeal.dispute_id == d.id)))
    mine = d.assigned_to == ctx.uid
    role = CaseRole.APPEAL if d.status is S.APPEALED else CaseRole.INVESTIGATE
    conflict = await cases.why_not(db, d, ctx.uid, role)
    if conflict is None and mine and d.status is S.UNDER_REVIEW:
        conflict = await cases.why_not(db, d, ctx.uid, CaseRole.DECIDE)
    working = d.status in (S.EVIDENCE, S.UNDER_REVIEW)
    blocked = await cases.pending(db, d) if d.status in cases.CLOSABLE else []
    party = ctx.uid in stages.parties(d)
    decision = await decisions.current_decision(db, d.id)
    return AdminCaseProcess(
        events=_events(d), requested_text=d.requested_text, file_ids=list(d.file_ids),
        offers=await _offers(db, d, None, client), questions=await _questions(db, d, None),
        decisions=await _decisions(db, d, None, client),
        sanctions=await _case_sanctions(db, d), can_ban=senior, appeals=await _appeals(db, d, None),
        accepted_by=list((await _accepted(db, decision)).values()), notes=await _notes(db, d),
        assignments=await _assignments(db, d), assigned_to=await _admin(db, d.assigned_to),
        assigned_to_me=mine, you_are_senior=senior, senior_review=d.senior_review,
        conflict=cases.CONFLICT_TEXT[conflict] if conflict is not None else None,
        eligible_admins=await _admins(db, await cases.eligible(db, d, CaseRole.INVESTIGATE))
        if senior and working and not party else [],
        people=await _people(db, d, client),
        policy_sections=[PolicySectionRef(id=k, heading=v)
                         for k, v in (await decisions.policy_sections(db, d)).items()],
        agreement_terms=[AgreementTermRef(key=k, text=v)
                         for k, v in (await decisions.agreement_terms(db, d.project_id)).items()],
        linked_dispute_id=d.linked_dispute_id,
        linked_cases=list(await db.scalars(
            select(Dispute.id).where(Dispute.linked_dispute_id == d.id)
            .order_by(Dispute.created_at))),
        held_until=d.held_until, waiting_to_run=d.held_outcome is not None,
        final_decision=await cases.was_returned(db, d.id), closing_blocked_by=blocked,
        can_claim=working and d.assigned_to is None and conflict is None,
        can_assign=working and senior and not party, can_investigate=working and mine,
        can_decide_now=d.status is S.UNDER_REVIEW and mine and conflict is None,
        can_close=d.status in cases.CLOSABLE and not blocked and (mine or senior) and not party,
        can_claim_appeal=d.status is S.APPEALED and conflict is None
        and any(a.status == AppealStatus.FILED.value for a in appeals_),
        can_decide_appeal=d.status is S.APPEALED and conflict is None
        and any(a.status == AppealStatus.UNDER_REVIEW.value and a.reviewer_id == ctx.uid
                for a in appeals_),
        closed_at=d.closed_at, closing_note=d.closing_note,
    )  # fmt: skip


async def _admin(db: AsyncSession, uid: uuid.UUID | None) -> NamedAdmin | None:
    row = await db.get(User, uid) if uid is not None else None
    if row is None:
        return None
    return NamedAdmin(user_id=row.id, name=row.display_name, senior=row.admin_senior)


async def _admins(db: AsyncSession, uids: list[uuid.UUID]) -> list[NamedAdmin]:
    """Many admins in one statement, in `uids`' order (one `get` per admin was an N+1, D492)."""
    if not uids:
        return []
    rows = await db.execute(
        select(User.id, User.display_name, User.admin_senior).where(User.id.in_(uids))
    )
    found = {uid: (name, senior) for uid, name, senior in rows.tuples().all()}
    return [NamedAdmin(user_id=uid, name=found[uid][0], senior=found[uid][1])
            for uid in uids if uid in found]  # fmt: skip


async def _people(db: AsyncSession, d: Dispute, client: uuid.UUID | None) -> list[CasePerson]:
    ids = stages.parties(d)
    names = await display_names(db, ids)
    return [CasePerson(user_id=u, name=names.get(u, GONE), side=str(stages.side_of(d, u)),
                       is_client=u == client) for u in ids]  # fmt: skip


async def _notes(db: AsyncSession, d: Dispute) -> list[NoteOut]:
    rows = list(await db.scalars(
        select(DisputeNote).where(DisputeNote.dispute_id == d.id)
        .order_by(DisputeNote.created_at, DisputeNote.id)))  # fmt: skip
    names = await display_names(db, [n.author_id for n in rows])
    return [NoteOut(id=n.id, author=names.get(n.author_id, GONE), body=n.body,
                    created_at=n.created_at) for n in rows]  # fmt: skip


async def notes(ctx: Ctx, dispute_id: uuid.UUID) -> NoteList:
    """`GET /admin/disputes/{id}/notes`: admins only, never in an export or a party's view."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        return NoteList(items=await _notes(db, await stages.load(db, dispute_id)))


async def _assignments(db: AsyncSession, d: Dispute) -> list[AssignmentOut]:
    rows = list(await db.scalars(
        select(DisputeAssignment).where(DisputeAssignment.dispute_id == d.id)
        .order_by(DisputeAssignment.at, DisputeAssignment.id)))  # fmt: skip
    names = await display_names(db, [a.admin_id for a in rows])
    return [AssignmentOut(admin=names.get(a.admin_id, GONE), action=a.action, reason=a.reason,
                          at=a.at) for a in rows]  # fmt: skip


# --------------------------------------------------------------------------- the dashboard


def overdue(now: datetime) -> Any:
    """D411: the stage's date has passed, or the investigation has lasted over seven days."""
    since = (
        select(func.max(ActivityEvent.at))
        .where(ActivityEvent.project_id == Dispute.project_id,
               ActivityEvent.entity_id == Dispute.id,
               ActivityEvent.type == "dispute.under_review")
        .correlate(Dispute).scalar_subquery()
    )  # fmt: skip
    return or_(
        and_(
            Dispute.status.in_([S.NEGOTIATION, S.EVIDENCE, S.APPEAL_WINDOW]),
            func.coalesce(Dispute.stage_deadline, Dispute.evidence_deadline) < now,
        ),
        and_(
            Dispute.status == S.UNDER_REVIEW,
            func.coalesce(since, Dispute.created_at) < now - timedelta(days=OVERDUE_REVIEW_DAYS),
        ),
    )


def unassigned() -> Any:
    """Cases an admin can take now."""
    return and_(Dispute.process_version != 1, Dispute.assigned_to.is_(None),
                Dispute.status.in_([S.EVIDENCE, S.UNDER_REVIEW]))  # fmt: skip


async def _waiting_for_words(db: AsyncSession) -> int:
    """Direct and formal cases where a party hasn't written yet, and open questions."""
    rows = list(await db.scalars(
        select(Dispute).where(Dispute.status.in_([S.NEGOTIATION, S.EVIDENCE]))))  # fmt: skip
    spoke: dict[uuid.UUID, set[uuid.UUID]] = {}
    if rows:
        said = await db.execute(
            select(DisputeStatement.dispute_id, DisputeStatement.author_id)
            .where(DisputeStatement.dispute_id.in_([d.id for d in rows])).distinct()
        )  # fmt: skip
        for did, uid in said:
            spoke.setdefault(did, set()).add(uid)
    silent = sum(1 for d in rows if not set(stages.parties(d)) <= spoke.get(d.id, set()))
    asked = await db.scalar(
        select(func.count()).select_from(DisputeInfoRequest)
        .where(DisputeInfoRequest.status == InfoRequestStatus.OPEN.value)
    )  # fmt: skip
    return silent + int(asked or 0)


async def overview(ctx: Ctx) -> DisputeOverview:
    """`GET /admin/disputes/overview`: policy 14.1's numbers, computed when asked."""
    authorize(ctx.principal, "admin.dispute.read")
    now = ctx.now
    async with _system() as db:

        def n(*cond: Any) -> Any:
            return func.count().filter(*cond) if cond else func.count()

        days = func.extract("epoch", Dispute.resolved_at - Dispute.created_at) / 86_400
        recent = and_(Dispute.resolved_at.is_not(None), Dispute.status.in_(RESOLVED),
                      Dispute.resolved_at >= now - timedelta(days=90))  # fmt: skip
        open_ = Dispute.status.in_(list(OPEN_DISPUTES))
        row = (await db.execute(select(
            n(), n(open_), n(Dispute.status == S.UNDER_REVIEW), n(Dispute.status.in_(DECIDED)),
            n(Dispute.status.in_(RESOLVED), Dispute.resolved_at >= now - timedelta(days=30)),
            n(Dispute.status.in_(RESOLVED)), n(unassigned()),
            n(open_, Dispute.senior_review), n(overdue(now)),
            n(open_, Dispute.assigned_to == ctx.uid),
            func.avg(days).filter(recent),
            func.percentile_cont(0.5).within_group(days).filter(recent),
        ).select_from(Dispute))).one()  # fmt: skip
        return DisputeOverview(
            total=row[0], open=row[1], pending_responses=await _waiting_for_words(db),
            under_investigation=row[2], awaiting_appeal=row[3], resolved_30_days=row[4],
            resolved_total=row[5], unassigned=row[6], senior_review=row[7], overdue=row[8],
            mine=row[9], average_days=None if row[10] is None else round(float(row[10]), 1),
            median_days=None if row[11] is None else round(float(row[11]), 1),
        )  # fmt: skip


def templates(ctx: Ctx) -> TemplateList:
    """`GET /admin/decision-templates`: words to start from, never an outcome."""
    authorize(ctx.principal, "admin.dispute.read")
    return TemplateList(items=[
        TemplateOut(key=t.key, situation=t.situation, finding=t.finding, decision=t.decision,
                    reason=t.reason) for t in TEMPLATES
    ])  # fmt: skip


async def appeal_queue(ctx: Ctx, cursor: str | None = None) -> AppealQueue:
    """`GET /admin/appeals`: appeals of decisions still to be decided, the oldest first."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        waiting = (Appeal.dispute_id.is_not(None), Appeal.status.in_(
            [AppealStatus.FILED.value, AppealStatus.UNDER_REVIEW.value]))  # fmt: skip
        total = await db.scalar(select(func.count()).select_from(Appeal).where(*waiting))
        q = (
            select(Appeal, Dispute, Project.title, Escrow.amount_paisa)
            .join(Dispute, Dispute.id == Appeal.dispute_id)
            .join(Project, Project.id == Dispute.project_id)
            .outerjoin(Escrow, Escrow.milestone_id == Dispute.milestone_id)
            .where(*waiting)
        )
        if cursor is not None:
            at, last = disputes.decode_cursor(cursor)
            q = q.where((Appeal.created_at > at) | ((Appeal.created_at == at)
                                                   & (Appeal.id > last)))  # fmt: skip
        rows = (await db.execute(q.order_by(Appeal.created_at, Appeal.id).limit(PAGE + 1))).all()
        more, rows = len(rows) > PAGE, rows[:PAGE]
        names = await display_names(
            db, [u for a, *_ in rows for u in (a.appellant_id, a.reviewer_id) if u is not None]
        )
        items = []
        for a, d, title, amount in rows:
            conflict = await cases.why_not(db, d, ctx.uid, CaseRole.APPEAL)
            items.append(AppealQueueItem(
                id=a.id, dispute_id=d.id, project_title=title, category=d.category.value,
                appellant=names.get(a.appellant_id, GONE), status=a.status, amount_paisa=amount,
                reviewer=names.get(a.reviewer_id) if a.reviewer_id else None,
                conflict=cases.CONFLICT_TEXT[conflict] if conflict is not None else None,
                created_at=a.created_at,
            ))  # fmt: skip
        return AppealQueue(
            items=items, total=int(total or 0),
            next_cursor=disputes.cursor_for(rows[-1][0].created_at, rows[-1][0].id)
            if more and rows else None,
        )  # fmt: skip
