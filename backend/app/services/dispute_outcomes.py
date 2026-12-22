"""An admin decides a dispute (spec §10.2 Admin, §13.5 screen 49, §9.12.1 row 5; D268–D271,
D291).

`resolve` runs one SYSTEM transaction after the admin's checks (role, not a party, step-up),
with an `Idempotency-Key`, and locks in the one order every money write uses: the project, its
milestones and escrows (`lock_project_money`), then the submission, the split, the review, the
contest and the dispute. `preview` runs the very same function inside a transaction it rolls
back and returns the postings and state changes with their hash; `resolve` recomputes the hash
and refuses (409 PREVIEW_STALE) if anything moved, so the admin confirms exactly what they saw.

Outcomes (the table in `docs/plans/phase-12.md`):
- money (MILESTONE_QUALITY, and MEMBER_LEFT / OTHER that froze a milestone): RELEASE_FULL,
  PARTIAL and REFUND are one `DISPUTE_PARTIAL` (`dispute:{id}`) at 10 000, 1–9 999 and 0 basis
  points, on the agreed split or D187's default (or a MEMBER_LEFT case's new split); no
  `payouts` row, no reward, no rating (the payment policy isn't for admin decisions);
- REQUEST_REVISION: the milestone ACTIVE again with one more revision, the submission CHANGES;
- CLAIM_REJECTED: the hold undone exactly as a withdrawal does;
- NEW_SPLIT (PAYMENT_SPLIT): the split OVERRIDDEN with the admin's shares; an approved milestone
  releases now through the payment policy with the approval's own rating;
- REMOVE_REVIEW / KEEP_REVIEW (UNFAIR_REVIEW): the review INVALIDATED / ACTIVE, the contest decided
  with the same reason (D269);
- NO_ACTION: a reason only.
Afterwards: a paused project resumes, successors activate, `finish_if_all_paid` moves the project
on, a cancelled project's team is released after its last case, and a COMPLETED project's
reputation update re-runs after the commit.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms import weeks
from app.core import idempotency
from app.core.audit import write_audit
from app.core.authz import DisputeSide, allowed, authorize
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.money_types import (
    OPEN_DISPUTES,
    DisputeCategory,
    DisputeOrigin,
    DisputeOutcome,
    DisputeStatus,
    EscrowStatus,
    SplitStatus,
    SubmissionDecision,
)
from app.core.notification_types import NotificationType
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, TeamMember, TeamStatus
from app.models.money import (
    ChangesReason,
    ContributionSplit,
    Dispute,
    DisputeEvidence,
    DisputeStatement,
    Escrow,
    MilestoneSubmission,
)
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.models.reviews import Review, ReviewContest
from app.schemas.disputes import (
    AdminDisputeDetail,
    AdminDisputeItem,
    AdminDisputeList,
    AdminStatement,
    DisputeEvidenceOut,
    Posting,
    PreviewOut,
    ResolveIn,
    SplitMember,
    StateChange,
)
from app.services import activity, client_trust, disputes, monitoring
from app.services.context import Ctx, require_step_up
from app.services.notifications import EmailSpec, notify
from app.services.people import display_names

BP = 10_000
MONEY = frozenset({DisputeOutcome.RELEASE_FULL, DisputeOutcome.PARTIAL, DisputeOutcome.REFUND})
SETTLED_SPLITS = frozenset(
    {SplitStatus.AGREED, SplitStatus.DEFAULT_APPLIED, SplitStatus.OVERRIDDEN}
)
APPROVED = frozenset({MilestoneStatus.APPROVED, MilestoneStatus.AUTO_APPROVED})
PAGE = 25


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


# --------------------------------------------------------------------------- the rule (pure)


def outcomes_for(
    category: DisputeCategory,
    *,
    origin: str,
    frozen: bool,
    milestone_status: MilestoneStatus | None,
    submission_disputed: bool,
    split_status: SplitStatus | None,
) -> list[DisputeOutcome]:
    """Every outcome valid for the case as it stands (D268's table, one row per category and
    state); anything else is 422 with this list. Every category has at least one outcome in
    every state it can reach."""
    out_ = DisputeOutcome
    money = [out_.RELEASE_FULL, out_.PARTIAL, out_.REFUND]
    if category is DisputeCategory.UNFAIR_REVIEW:
        found = [out_.REMOVE_REVIEW, out_.KEEP_REVIEW]
    elif category is DisputeCategory.PAYMENT_SPLIT:
        found = [out_.NEW_SPLIT]
    elif origin == DisputeOrigin.CANCELLATION.value:
        found = money
    elif category is DisputeCategory.MILESTONE_QUALITY:
        found = [*money, out_.REQUEST_REVISION]
    elif milestone_status is None:  # MEMBER_LEFT or OTHER about no milestone
        found = [out_.NO_ACTION]
    elif frozen and milestone_status is MilestoneStatus.DISPUTED:
        revision = [out_.REQUEST_REVISION] if submission_disputed else []
        found = [*money, *revision, out_.CLAIM_REJECTED]
    elif category is DisputeCategory.MEMBER_LEFT and split_status not in SETTLED_SPLITS:
        found = [out_.NEW_SPLIT, out_.NO_ACTION]  # a never-funded milestone: nothing frozen
    else:
        found = [out_.NO_ACTION]
    return found


def new_split_offered(category: DisputeCategory, outcome: DisputeOutcome, frozen: bool) -> bool:
    """A MEMBER_LEFT case's new split is an add-on to a release when money was frozen (a refund
    pays nobody), and stands alone only on a never-funded milestone (D268)."""
    if outcome is DisputeOutcome.NEW_SPLIT:
        return True
    return (
        category is DisputeCategory.MEMBER_LEFT
        and frozen
        and outcome in (DisputeOutcome.RELEASE_FULL, DisputeOutcome.PARTIAL)
    )


def preview_hash(doc: dict[str, Any]) -> str:
    """D291: SHA-256 of the canonical JSON of the outcome, its parameters, the postings and the
    state changes."""
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


# --------------------------------------------------------------------------- loading a case


@dataclass
class Case:
    d: Dispute
    project: Project
    locked: Any | None
    milestone: Milestone | None
    escrow: Escrow | None
    submission: MilestoneSubmission | None
    split: ContributionSplit | None
    review: Review | None
    contest: ReviewContest | None
    names: dict[uuid.UUID, str] = field(default_factory=dict)

    @property
    def frozen(self) -> bool:
        return self.escrow is not None and self.escrow.status is EscrowStatus.FROZEN

    def outcomes(self) -> list[DisputeOutcome]:
        return outcomes_for(
            self.d.category, origin=self.d.origin, frozen=self.frozen,
            milestone_status=self.milestone.status if self.milestone else None,
            submission_disputed=self.submission is not None,
            split_status=self.split.status if self.split else None,
        )  # fmt: skip


async def load_case(db: AsyncSession, dispute_id: uuid.UUID, *, lock: bool) -> Case:
    """The case and everything a decision touches, locked in D268's order when `lock`."""
    from app.services.submissions import lock_project_money  # noqa: PLC0415

    pid = await db.scalar(select(Dispute.project_id).where(Dispute.id == dispute_id))
    if pid is None:
        raise NotFoundError
    d0 = await db.get(Dispute, dispute_id)
    locked = None
    if lock and d0 is not None and d0.milestone_id is not None:
        locked = await lock_project_money(db, pid)
        project = locked.project
    else:
        q = select(Project).where(Project.id == pid)
        found = await db.scalar(q.with_for_update() if lock else q)
        if found is None:
            raise NotFoundError
        project = found
    if d0 is None:
        raise NotFoundError
    milestone = escrow = submission = split = None
    if d0.milestone_id is not None:
        if locked is not None:
            milestone = locked.milestones.get(d0.milestone_id)
            escrow = locked.escrows.get(d0.milestone_id)
        else:
            milestone = await db.get(Milestone, d0.milestone_id)
            escrow = await db.scalar(select(Escrow).where(Escrow.milestone_id == d0.milestone_id))
        sq = select(MilestoneSubmission).where(
            MilestoneSubmission.milestone_id == d0.milestone_id,
            MilestoneSubmission.decision == SubmissionDecision.DISPUTED,
        ).order_by(MilestoneSubmission.round.desc()).limit(1)  # fmt: skip
        submission = await db.scalar(sq.with_for_update() if lock else sq)
        cq = select(ContributionSplit).where(ContributionSplit.milestone_id == d0.milestone_id)
        split = await db.scalar(cq.with_for_update() if lock else cq)
    review = contest = None
    if d0.review_id is not None:
        rq = select(Review).where(Review.id == d0.review_id)
        review = await db.scalar(rq.with_for_update() if lock else rq)
        kq = select(ReviewContest).where(ReviewContest.review_id == d0.review_id)
        contest = await db.scalar(kq.with_for_update() if lock else kq)
    dq = select(Dispute).where(Dispute.id == dispute_id)
    d = await db.scalar(dq.with_for_update() if lock else dq)
    if d is None:
        raise NotFoundError
    case = Case(d, project, locked, milestone, escrow, submission, split, review, contest)
    case.names = await display_names(db, disputes.parties(d))
    return case


# --------------------------------------------------------------------------- applying


@dataclass
class Plan:
    postings: list[Posting] = field(default_factory=list)
    changes: list[StateChange] = field(default_factory=list)
    released: int = 0
    refund: int = 0
    paid_by_user: dict[str, int] = field(default_factory=dict)
    rerun_project: uuid.UUID | None = None
    repair: Any | None = None  # the search for a replacement, queued after the commit
    new_cases: list[uuid.UUID] = field(default_factory=list)  # an ended project's open work

    def change(self, entity: str, before: str, after: str) -> None:
        if before != after:
            self.changes.append(StateChange(entity=entity, before=before, after=after))


async def _lead_member(db: AsyncSession, team_id: uuid.UUID) -> TeamMember | None:
    return await db.scalar(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.is_lead,
                                 TeamMember.status == MemberStatus.ACTIVE).limit(1)
    )  # fmt: skip


async def _overridden_split(
    db: AsyncSession, case: Case, body: ResolveIn, plan: Plan
) -> dict[str, int]:
    """The admin's shares for the milestone's **current** split members (Σ 10 000): the row
    OVERRIDDEN (inserted, or updated from PROPOSED / DISPUTED / WITHDRAWN; never a settled one)."""
    from app.services import splits  # noqa: PLC0415

    if case.milestone is None or case.locked is None or not body.shares:
        raise DomainError("Give the members' shares.", code=ErrorCode.VALIDATION_ERROR)
    members = await splits.split_members(db, case.locked.team, case.milestone)
    wanted = {str(m.id) for m in members}
    shares = {str(s.member_id): s.share_bp for s in body.shares}
    if set(shares) != wanted:
        raise DomainError("Give a share to exactly the milestone's current members.",
                          code=ErrorCode.VALIDATION_ERROR,
                          fields={"shares": "Not the split's members"})  # fmt: skip
    row = case.split
    if row is not None and (row.status in SETTLED_SPLITS or row.used):
        raise InvalidStateTransition(row.status.value, [], "This split is settled already.")
    before = row.status.value if row is not None else "NONE"
    if row is None:
        row = ContributionSplit(project_id=case.project.id, milestone_id=case.milestone.id,
                                proposed_by=None, members=[m.id for m in members],
                                shares=shares, status=SplitStatus.OVERRIDDEN)  # fmt: skip
        db.add(row)
        case.split = row
    else:
        row.members = [m.id for m in members]
        row.shares = shares
        row.status = SplitStatus.OVERRIDDEN
        row.deadline_at = None
        row.version += 1
    await db.flush()
    plan.change("SPLIT", before, "OVERRIDDEN")
    return shares


async def _money(
    db: AsyncSession, case: Case, body: ResolveIn, outcome: DisputeOutcome, plan: Plan,
    *, now: datetime, admin_id: uuid.UUID,
) -> None:  # fmt: skip
    """RELEASE_FULL / PARTIAL / REFUND: unfreeze, then one DISPUTE_PARTIAL (§9.12.1 row 5)."""
    from app.services import payouts, splits  # noqa: PLC0415

    m, esc, locked = case.milestone, case.escrow, case.locked
    if m is None or esc is None or locked is None or not case.frozen:
        raise InvalidStateTransition("NONE", [], "No money is held for this dispute.")
    await payouts.unfreeze(db, esc)
    bp = {DisputeOutcome.RELEASE_FULL: BP, DisputeOutcome.REFUND: 0}.get(
        outcome, body.release_bp or 0
    )
    lead = await _lead_member(db, locked.team.id)
    if body.shares:
        shares = await _overridden_split(db, case, body, plan)
        if case.split is not None:
            case.split.used = True
    elif bp == 0:  # a refund pays nobody; the share map only names a member to anchor it
        anchor = lead or await db.scalar(
            select(TeamMember).where(TeamMember.team_id == locked.team.id).limit(1)
        )
        if anchor is None:
            raise InvalidStateTransition("NONE", [], "This project has no team.")
        shares = {str(anchor.id): BP}
    else:
        got, row = await splits.shares_for_release(db, locked.team, m, proposed_by=None)
        if got is None:
            raise InvalidStateTransition(row.status.value, [], "The split is in dispute.")
        shares = got
    lead_id = str(lead.id) if lead is not None and str(lead.id) in shares else (
        next(iter(sorted(shares)), None)
    )  # fmt: skip
    paid, refund = await payouts.dispute_partial(
        db, project=case.project, milestone=m, escrow=esc, dispute_id=case.d.id, release_bp=bp,
        shares=shares, lead_member_id=lead_id, now=now, actor=admin_id,
    )  # fmt: skip
    members = {
        str(t.id): t.developer_id
        for t in await db.scalars(
            select(TeamMember).where(TeamMember.id.in_([uuid.UUID(k) for k in paid]))
        )
    }
    names = await display_names(db, [*members.values(), case.project.client_id])
    plan.postings.append(Posting(account="ESCROW", user_id=None, name=m.name,
                                 amount_paisa=-esc.amount_paisa))  # fmt: skip
    for key, amount in sorted(paid.items()):
        uid = members.get(key)
        if amount and uid is not None:
            plan.postings.append(
                Posting(
                    account="MEMBER",
                    user_id=uid,
                    name=names.get(uid, "Member"),
                    amount_paisa=amount,
                )
            )
            plan.paid_by_user[str(uid)] = plan.paid_by_user.get(str(uid), 0) + amount
    if refund:
        plan.postings.append(Posting(account="CLIENT", user_id=case.project.client_id,
                                     name=names.get(case.project.client_id, "Client"),
                                     amount_paisa=refund))  # fmt: skip
    plan.released, plan.refund = sum(paid.values()), refund
    plan.change("ESCROW", "FROZEN", esc.status.value)
    before = m.status.value
    m.status = MilestoneStatus.REFUNDED if bp == 0 else MilestoneStatus.PAID
    plan.change("MILESTONE", before, m.status.value)
    await db.flush()


async def _request_revision(
    db: AsyncSession, case: Case, body: ResolveIn, plan: Plan, *, now: datetime,
    admin_id: uuid.UUID, unmet: list[dict[str, Any]] | None = None,
) -> None:  # fmt: skip
    """`unmet` is written with the decision: a decided submission never changes afterwards."""
    from app.services import payouts  # noqa: PLC0415

    m, esc, sub = case.milestone, case.escrow, case.submission
    if m is None or esc is None or sub is None or not case.frozen:
        raise InvalidStateTransition("NONE", [], "There is no submission in dispute.")
    await payouts.unfreeze(db, esc)
    plan.change("ESCROW", "FROZEN", "FUNDED")
    sub.decision = SubmissionDecision.CHANGES
    sub.reason = ChangesReason.INCOMPLETE if unmet else ChangesReason.OTHER
    if unmet:
        sub.unmet_criteria = unmet
    sub.comment = body.reason.strip()
    sub.decided_at = now
    sub.decided_by = admin_id
    plan.change("SUBMISSION", "DISPUTED", "CHANGES")
    before = m.status.value
    m.status = MilestoneStatus.ACTIVE  # §8 DISPUTED → ACTIVE; "Revision requested by an admin"
    m.revision_count += 1
    plan.change("MILESTONE", before, "ACTIVE")
    await db.flush()


async def _claim_rejected(db: AsyncSession, case: Case, plan: Plan, *, now: datetime) -> None:
    from app.services import payouts  # noqa: PLC0415

    m, esc = case.milestone, case.escrow
    if m is None or esc is None or not case.frozen:
        raise InvalidStateTransition("NONE", [], "Nothing is held for this dispute.")
    await payouts.unfreeze(db, esc)
    plan.change("ESCROW", "FROZEN", "FUNDED")
    before = m.status.value
    after = await disputes.restore_milestone(db, case.project, m, now)
    plan.change("MILESTONE", before, after.value)
    if after is MilestoneStatus.SUBMITTED:
        plan.change("SUBMISSION", "DISPUTED", "PENDING")


async def _new_split(
    db: AsyncSession, case: Case, body: ResolveIn, plan: Plan, *, now: datetime,
    admin_id: uuid.UUID,
) -> None:  # fmt: skip
    """PAYMENT_SPLIT (or a never-funded MEMBER_LEFT milestone): the split OVERRIDDEN; the escrow
    unfreezes; an approved milestone releases now with its approval's rating (D187, D268)."""
    from app.services import payouts  # noqa: PLC0415

    m, esc, locked = case.milestone, case.escrow, case.locked
    if m is None or locked is None:
        raise InvalidStateTransition("NONE", [], "This dispute names no milestone.")
    await _overridden_split(db, case, body, plan)
    if esc is not None and esc.status is EscrowStatus.FROZEN:
        await payouts.unfreeze(db, esc)
        plan.change("ESCROW", "FROZEN", "FUNDED")
    if esc is not None and m.status in APPROVED:
        sub = await db.scalar(
            select(MilestoneSubmission).where(
                MilestoneSubmission.milestone_id == m.id,
                MilestoneSubmission.decision.in_(
                    [SubmissionDecision.APPROVED, SubmissionDecision.AUTO_APPROVED]),
            ).order_by(MilestoneSubmission.round.desc()).limit(1).with_for_update()
        )  # fmt: skip
        if sub is None or sub.rating is None:
            raise InvalidStateTransition(m.status.value, [], "The approval is missing.")
        before = m.status.value
        result = await payouts.release(
            db, project=locked.project, team=locked.team, milestone=m, escrow=esc,
            submission=sub, rating=sub.rating, now=now, actor=admin_id,
        )  # fmt: skip
        if not result.released:
            raise InvalidStateTransition(esc.status.value, [], "The payment couldn't be released.")
        names = await display_names(db, [p.developer_id for p in result.payouts])
        plan.postings.append(Posting(account="ESCROW", user_id=None, name=m.name,
                                     amount_paisa=-esc.amount_paisa))  # fmt: skip
        for p in result.payouts:
            amount = p.paid_paisa + max(p.adjustment_paisa, 0)
            plan.postings.append(Posting(account="MEMBER", user_id=p.developer_id,
                                         name=names.get(p.developer_id, "Member"),
                                         amount_paisa=amount))  # fmt: skip
            plan.paid_by_user[str(p.developer_id)] = amount
        if result.refund_paisa:
            plan.postings.append(
                Posting(
                    account="CLIENT",
                    user_id=case.project.client_id,
                    name="Client",
                    amount_paisa=result.refund_paisa,
                )
            )
        plan.released = sum(p.paid_paisa for p in result.payouts)
        plan.refund = result.refund_paisa
        plan.change("MILESTONE", before, m.status.value)


async def _review(
    db: AsyncSession, case: Case, outcome: DisputeOutcome, body: ResolveIn, plan: Plan,
    *, now: datetime, admin_id: uuid.UUID,
) -> None:  # fmt: skip
    """UNFAIR_REVIEW: the review and its contest are decided with the dispute (D269)."""
    from app.models.reviews import ContestStatus  # noqa: PLC0415
    from app.services import contests  # noqa: PLC0415

    if case.review is None:
        raise NotFoundError
    before = case.review.status.value
    if outcome is DisputeOutcome.REMOVE_REVIEW:
        plan.rerun_project = await contests.invalidate_review_in(
            db, case.review.id, body.reason, actor_id=admin_id, actor_role="ADMIN", now=now
        )
    else:
        _to, plan.rerun_project = await contests.decide_contest_in(
            db, case.review.id, ContestStatus.REJECTED, body.reason, actor_id=admin_id,
            actor_role="ADMIN", now=now,
        )  # fmt: skip
    plan.change("REVIEW", before, case.review.status.value)


async def apply(
    db: AsyncSession, case: Case, body: ResolveIn, *, admin_id: uuid.UUID, now: datetime
) -> Plan:
    """The decision itself, in the caller's SYSTEM transaction, after `load_case(lock=True)`."""

    d = case.d
    if d.status is not DisputeStatus.UNDER_REVIEW:
        raise InvalidStateTransition(
            d.status.value, disputes.ACTIONS[d.status],
            "An admin decides once the evidence window has closed.",
        )  # fmt: skip
    outcome = DisputeOutcome(body.outcome)
    allowed_now = case.outcomes()
    if outcome not in allowed_now:
        raise DomainError(
            "That outcome doesn't fit this dispute.", code=ErrorCode.VALIDATION_ERROR,
            fields={"outcome": "Allowed: " + ", ".join(o.value for o in allowed_now)},
        )  # fmt: skip
    if body.shares and not new_split_offered(d.category, outcome, case.frozen):
        raise DomainError(
            "A new split doesn't go with this outcome.",
            code=ErrorCode.VALIDATION_ERROR,
            fields={"shares": "Not offered"},
        )
    plan = Plan()
    if outcome in MONEY:
        await _money(db, case, body, outcome, plan, now=now, admin_id=admin_id)
    elif outcome is DisputeOutcome.REQUEST_REVISION:
        await _request_revision(db, case, body, plan, now=now, admin_id=admin_id)
    elif outcome is DisputeOutcome.CLAIM_REJECTED:
        await _claim_rejected(db, case, plan, now=now)
    elif outcome is DisputeOutcome.NEW_SPLIT:
        await _new_split(db, case, body, plan, now=now, admin_id=admin_id)
    elif outcome in (DisputeOutcome.REMOVE_REVIEW, DisputeOutcome.KEEP_REVIEW):
        await _review(db, case, outcome, body, plan, now=now, admin_id=admin_id)
    disputes.move(d, DisputeStatus.RESOLVED)
    plan.change("DISPUTE", "UNDER_REVIEW", "RESOLVED")
    d.decided_by = admin_id
    d.decision_reason = body.reason.strip()
    d.resolved_at = now
    d.outcome = {
        "kind": outcome.value, "release_bp": body.release_bp if outcome is DisputeOutcome.PARTIAL
        else ({DisputeOutcome.RELEASE_FULL: BP, DisputeOutcome.REFUND: 0}.get(outcome)),
        "released_paisa": plan.released, "refund_paisa": plan.refund,
        "paid_by_user": plan.paid_by_user,
        "shares": {str(s.member_id): s.share_bp for s in body.shares or []},
    }  # fmt: skip
    await db.flush()
    await _after(db, case, outcome, plan, admin_id=admin_id, now=now)
    return plan


async def _after(
    db: AsyncSession, case: Case, outcome: DisputeOutcome, plan: Plan, *,
    admin_id: uuid.UUID, now: datetime,
) -> None:  # fmt: skip
    """After the decision: a paused project resumes, successors activate, the project moves on,
    a cancellation's team is released after its last case, and a COMPLETED project's update
    re-runs (§11 "or dispute resolved")."""
    from app.services import escrow as escrow_svc  # noqa: PLC0415
    from app.services import payouts, reviews  # noqa: PLC0415

    d = case.d
    project = case.project
    if d.blocking:
        before = project.status.value
        await disputes.resume_if_clear(db, project, now)
        plan.change("PROJECT", before, project.status.value)
    if project.status == ProjectStatus.IN_PROGRESS:
        await escrow_svc.activate_ready(db, project, weeks.dhaka_date(now), now)
        before = project.status.value
        await payouts.finish_if_all_paid(db, project, now=now, actor=admin_id)
        plan.change("PROJECT", before, project.status.value)
    if d.origin == DisputeOrigin.CANCELLATION.value and project.status == ProjectStatus.CANCELLED:
        left = await db.scalar(select(func.count()).select_from(Dispute).where(
            Dispute.project_id == project.id, Dispute.origin == DisputeOrigin.CANCELLATION.value,
            Dispute.id != d.id, Dispute.status.in_(list(OPEN_DISPUTES))))  # fmt: skip
        if not left:  # D276: the team is released once the last cancellation case is decided
            await reviews.release_team(db, project, TeamStatus.CANCELLED)
    if (
        project.status == ProjectStatus.COMPLETED
        and plan.rerun_project is None
        and (outcome in MONEY or outcome is DisputeOutcome.NEW_SPLIT)
    ):
        plan.rerun_project = project.id  # §11: "or dispute resolved"


def _preview_out(body: ResolveIn, plan: Plan) -> PreviewOut:
    doc = {
        "outcome": body.outcome, "release_bp": body.release_bp,
        "shares": sorted((str(s.member_id), s.share_bp) for s in body.shares or []),
        "postings": [p.model_dump(mode="json") for p in plan.postings],
        "changes": [c.model_dump(mode="json") for c in plan.changes],
    }  # fmt: skip
    return PreviewOut(outcome=body.outcome, postings=plan.postings, changes=plan.changes,
                      released_paisa=plan.released, refund_paisa=plan.refund,
                      preview_hash=preview_hash(doc))  # fmt: skip


def _check_admin(ctx: Ctx, d: Dispute, action: str) -> None:
    authorize(ctx.principal, action, DisputeSide(disputes.side_of(d, ctx.uid)))


async def preview(ctx: Ctx, dispute_id: uuid.UUID, body: ResolveIn) -> PreviewOut:
    """`POST /admin/disputes/{id}/preview`: the decision inside a rolled-back transaction."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        case = await load_case(db, dispute_id, lock=True)
        _check_admin(ctx, case.d, "admin.dispute.resolve")
        try:
            plan = await apply(db, case, body, admin_id=ctx.uid, now=ctx.now)
            return _preview_out(body, plan)
        finally:
            await db.rollback()


async def resolve(
    ctx: Ctx, dispute_id: uuid.UUID, body: ResolveIn, idempotency_key: str | None
) -> AdminDisputeDetail:
    """`POST /admin/disputes/{id}/resolve` (step-up, D268, D270, D291)."""
    authorize(ctx.principal, "admin.dispute.resolve")
    require_step_up(ctx)
    from app.services import reviews  # noqa: PLC0415

    key = idempotency.parse_key(idempotency_key)
    fingerprint = idempotency.request_fingerprint(
        "POST", f"/api/v1/admin/disputes/{dispute_id}/resolve", body.model_dump(mode="json")
    )
    async with _system() as db:
        stored = await idempotency.begin(
            db, user_id=ctx.uid, key=key, fingerprint=fingerprint, now=ctx.now
        )
        if stored is not None:
            await db.rollback()
            return AdminDisputeDetail.model_validate(stored.body)
        case = await load_case(db, dispute_id, lock=True)
        _check_admin(ctx, case.d, "admin.dispute.resolve")
        plan = await apply(db, case, body, admin_id=ctx.uid, now=ctx.now)
        fresh = _preview_out(body, plan).preview_hash
        if body.preview_hash is None or not hmac.compare_digest(body.preview_hash, fresh):
            raise DomainError(code=ErrorCode.PREVIEW_STALE)
        await record_resolution(db, ctx, case, body, plan)
        d = case.d
        out = await _detail(db, ctx, await load_case(db, dispute_id, lock=False))
        await idempotency.complete(db, user_id=ctx.uid, key=key, status_code=200,
                                   body=out.model_dump(mode="json"))  # fmt: skip
        project_id = d.project_id
        rerun = plan.rerun_project
        await db.commit()
    if rerun is not None:
        reviews.after_completion(rerun)
    await monitoring.mark_dirty(project_id, ctx.now)
    client_trust.touch(project_id)
    return out


async def record_resolution(
    db: AsyncSession, ctx: Ctx, case: Case, body: ResolveIn, plan: Plan
) -> None:
    """The decision's audit entry, activity and notices (also used when a contest is decided from
    the contest queue and its UNFAIR_REVIEW dispute is resolved with it, D269)."""
    d = case.d
    await write_audit(
        db, action="dispute.resolve", entity_type="dispute", entity_id=d.id,
        actor_id=ctx.uid, actor_role="ADMIN",
        after={"outcome": body.outcome, "release_bp": body.release_bp,
               "released_paisa": plan.released, "refund_paisa": plan.refund,
               "changes": [f"{c.entity}:{c.before}>{c.after}" for c in plan.changes]},
    )  # fmt: skip
    activity.record_system(
        db, project_id=d.project_id, type="dispute.resolved", entity_type="DISPUTE",
        entity_id=d.id, actor_id=None, subject_id=None,
        data={"dispute_id": d.id, "category": d.category.value,
              "milestone_id": d.milestone_id}, at=ctx.now,
    )  # fmt: skip
    await _tell_resolved(db, case, now=ctx.now)


async def _tell_resolved(db: AsyncSession, case: Case, *, now: datetime) -> None:
    """§12 "Dispute resolved": the parties in-app and by email (the reason is on the page)."""
    title = case.project.title
    for uid in disputes.parties(case.d):
        await notify(
            db, uid, NotificationType.DISPUTE_RESOLVED, title="Your dispute was decided",
            body=f"An admin decided the dispute on “{title}” and gave a reason.",
            link=disputes.dispute_link(case.d.id), at=now,
            email=EmailSpec("dispute_resolved", {"project": title}),
        )  # fmt: skip
        await db.flush()


# --------------------------------------------------------------------------- reads


async def _detail(db: AsyncSession, ctx: Ctx, case: Case) -> AdminDisputeDetail:
    from app.services import splits  # noqa: PLC0415

    d = case.d
    names = await display_names(db, disputes.parties(d))
    rows = list(await db.scalars(
        select(DisputeStatement).where(DisputeStatement.dispute_id == d.id)
        .order_by(DisputeStatement.created_at, DisputeStatement.id)))  # fmt: skip
    authors = await display_names(db, [s.author_id for s in rows])
    split_members: list[SplitMember] = []
    note = None
    if case.milestone is not None and d.category in (
        DisputeCategory.PAYMENT_SPLIT,
        DisputeCategory.MEMBER_LEFT,
    ):
        from app.models.formation import Team  # noqa: PLC0415

        team = await db.scalar(select(Team).where(Team.project_id == d.project_id))
        if team is not None:
            members = await splits.split_members(db, team, case.milestone)
            member_names = await display_names(db, [m.developer_id for m in members])
            proposed = dict(case.split.shares) if case.split is not None else {}
            split_members = [SplitMember(member_id=m.id, name=member_names.get(m.developer_id, ""),
                                         proposed_share_bp=proposed.get(str(m.id)))
                             for m in members]  # fmt: skip
        if case.split is not None and (case.split.status in SETTLED_SPLITS or case.split.used):
            note = "This milestone's split is settled, so a new split isn't offered."
    statements = [
        AdminStatement(
            id=s.id, author=authors.get(s.author_id, "Deleted user"),
            side=disputes.side_of(d, s.author_id),
            body=s.body, file_ids=list(s.file_ids), kind=s.kind,
            terms=list(s.refs.get("terms", [])), created_at=s.created_at,
        )
        for s in rows
    ]  # fmt: skip
    open_ = d.status in (DisputeStatus.EVIDENCE, DisputeStatus.UNDER_REVIEW)
    outcomes: list[Any] = [o.value for o in case.outcomes()] if open_ else []
    side = disputes.side_of(d, ctx.uid)
    decidable = d.status is DisputeStatus.UNDER_REVIEW and allowed(
        ctx.principal, "admin.dispute.resolve", DisputeSide(side))  # fmt: skip
    why = None
    if side is not None:
        why = "You are part of this dispute, so another admin decides it."
    elif d.status is DisputeStatus.EVIDENCE:
        why = "The parties can add statements until the evidence window closes."
    elif d.status is not DisputeStatus.UNDER_REVIEW:
        why = "This dispute is closed."
    return AdminDisputeDetail(
        id=d.id, project_id=d.project_id, project_title=case.project.title,
        project_status=case.project.status.value, milestone_id=d.milestone_id,
        milestone_name=case.milestone.name if case.milestone else None,
        milestone_status=case.milestone.status.value if case.milestone else None,
        review_id=d.review_id, category=d.category.value, status=d.status.value,
        origin=d.origin,
        opener=names.get(d.opened_by, "Deleted user"),
        respondent=names.get(d.respondent_id, "Deleted user"),
        subject=names.get(d.subject_user_id, "Deleted user") if d.subject_user_id else None,
        claim=d.claim, requested_outcome=d.requested_outcome,
        amount_paisa=case.escrow.amount_paisa if case.escrow else None,
        escrow_status=case.escrow.status.value if case.escrow else None,
        evidence_deadline=d.evidence_deadline,
        statements=statements,
        evidence=await disputes.evidence_tabs(db, d),
        allowed_outcomes=outcomes,
        split_members=split_members, new_split_note=note, outcome=disputes.outcome_out(d),
        can_decide=decidable, cannot_decide_reason=None if decidable else why,
        created_at=d.created_at, server_time=ctx.now,
    )  # fmt: skip


async def admin_detail(ctx: Ctx, dispute_id: uuid.UUID) -> AdminDisputeDetail:
    """`GET /admin/disputes/{id}`."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        return await _detail(db, ctx, await load_case(db, dispute_id, lock=False))


async def admin_evidence(ctx: Ctx, dispute_id: uuid.UUID, kind: str) -> DisputeEvidenceOut:
    """`GET /admin/disputes/{id}/evidence/{kind}`: everything captured (D267)."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        if await db.get(Dispute, dispute_id) is None:
            raise NotFoundError
        row = await db.scalar(select(DisputeEvidence).where(
            DisputeEvidence.dispute_id == dispute_id, DisputeEvidence.kind == kind))  # fmt: skip
        snap = row.snapshot if row is not None else {"items": [], "total": 0}
        out = disputes.evidence_out(kind, row, snap)
        from app.services import case_manifest  # noqa: PLC0415 - it reads the dispute services

        await case_manifest.viewed(db, ctx, dispute_id)
        await db.commit()
        return out


async def admin_list(
    ctx: Ctx, *, status: str | None = None, category: str | None = None,
    show: str | None = None, q: str | None = None, cursor: str | None = None,
) -> AdminDisputeList:  # fmt: skip
    """`GET /admin/disputes`: open cases first by default (decide the oldest first)."""
    authorize(ctx.principal, "admin.dispute.read")
    async with _system() as db:
        cond: list[Any] = []
        if status == "OPEN":
            cond.append(Dispute.status.in_(list(OPEN_DISPUTES)))
        elif status:
            cond.append(Dispute.status == DisputeStatus(status))
        if category:
            cond.append(Dispute.category == DisputeCategory(category))
        if show:
            cond.append(_shown(ctx, show))
        if q:
            cond.append(Project.title.ilike(f"%{_like(q)}%", escape="\\"))
        base = select(Dispute).join(Project, Project.id == Dispute.project_id).where(*cond)
        total = await db.scalar(select(func.count()).select_from(base.subquery()))
        page = base
        if cursor is not None:
            at, did = disputes.decode_cursor(cursor)
            page = page.where((Dispute.created_at > at) | (
                (Dispute.created_at == at) & (Dispute.id > did)))  # fmt: skip
        rows = (await db.execute(
            page.add_columns(Project.title, Milestone.name, Escrow.amount_paisa)
            .outerjoin(Milestone, Milestone.id == Dispute.milestone_id)
            .outerjoin(Escrow, Escrow.milestone_id == Dispute.milestone_id)
            .order_by(Dispute.created_at, Dispute.id).limit(PAGE + 1)
        )).all()  # fmt: skip
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        names = await display_names(
            db, [u for r in rows for u in (r[0].opened_by, r[0].assigned_to) if u is not None]
        )
        items = [AdminDisputeItem(
            id=d.id, project_id=d.project_id, project_title=title, milestone_name=mname,
            category=d.category.value, status=d.status.value,
            origin=d.origin,
            opener=names.get(d.opened_by, "Deleted user"), amount_paisa=amount,
            evidence_deadline=d.evidence_deadline, created_at=d.created_at,
            stage_deadline=d.stage_deadline, senior_review=d.senior_review,
            assigned_to=names.get(d.assigned_to) if d.assigned_to is not None else None,
        ) for d, title, mname, amount in rows]  # fmt: skip
        last = rows[-1][0] if rows else None
        return AdminDisputeList(
            items=items, total=int(total or 0),
            next_cursor=disputes.cursor_for(last.created_at, last.id) if more and last else None,
        )  # fmt: skip


def _shown(ctx: Ctx, show: str) -> Any:
    """The queue's own filters (§25.6.7), over cases that are still open."""
    from app.services import dispute_views  # noqa: PLC0415 - it reads through this module

    open_ = Dispute.status.in_(list(OPEN_DISPUTES))
    return {
        "MINE": and_(open_, Dispute.assigned_to == ctx.uid),
        "UNASSIGNED": dispute_views.unassigned(),
        "SENIOR_REVIEW": and_(open_, Dispute.senior_review),
        "OVERDUE": dispute_views.overdue(ctx.now),
    }[show]


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")[:100]
