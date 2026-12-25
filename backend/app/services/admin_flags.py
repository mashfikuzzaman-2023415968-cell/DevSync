"""Integrity flags and review contests for admins (spec §9.14–9.15, §13.5 screen 47; D229,
D235, D269–D272).

Phase 11's functions do the work (`integrity.confirm_flag`, `dismiss_flag`, `flag_effect`,
`contests.decide_contest_in`); this module adds what an admin needs around them: the queue
(open first, grouped by rule, oldest first), a flag's detail with the visible reviews it
concerns and §9.15's before/after if confirmed (nothing written), step-up for confirming and for
deciding a contest (both lower someone's reputation, D270), and "never a case about yourself".
The optional sanction suspends every user the flag names through `sanctions`, after checking
first that each suspension is allowed (not the deciding admin, not the last admin), so the whole
request is refused rather than half done. A contest whose UNFAIR_REVIEW dispute is with an
admin is decided together with it, through the dispute's decision (D269); one still collecting
evidence waits.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authz import authorize
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.fair_work_types import SanctionKind, SanctionSource
from app.core.money_types import OPEN_DISPUTES, DisputeStatus
from app.core.review_labels import CODING_FLAG_EFFECT, FLAG_RULE_LABELS
from app.core.review_types import ContestStatus, FlagRule, FlagStatus, ReviewVisibility
from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User, UserRole
from app.models.money import Dispute
from app.models.projects import Project
from app.models.reviews import IntegrityFlag, Review, ReviewContest
from app.schemas.admin_flags import (
    ContestDetail,
    ContestItem,
    ContestList,
    EffectRow,
    FlagDecisionOut,
    FlagDetail,
    FlagItem,
    FlagList,
    Subject,
    VisibleReview,
)
from app.schemas.disputes import ResolveIn
from app.schemas.sanctions import SuspensionIn
from app.services import (
    contests,
    dispute_outcomes,
    integrity,
    platform_settings,
    reviews,
    sanctions,
)
from app.services.context import Ctx, require_step_up
from app.services.people import display_names

PAGE = 25
REVIEW_LIMIT = 50


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _cursor(at: datetime, rid: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(json.dumps([at.isoformat(), str(rid)]).encode()).decode()


def _decode(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        at, rid = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(at), uuid.UUID(str(rid))
    except (ValueError, TypeError, binascii.Error) as exc:
        raise DomainError("That page link is invalid.", code=ErrorCode.BAD_REQUEST,
                          fields={"cursor": "Invalid"}) from exc  # fmt: skip


async def _people(db: AsyncSession, flag: IntegrityFlag) -> set[uuid.UUID]:
    """Everyone the flag is about: its users, or the reviewers and reviewees of its reviews."""
    if flag.subject_type != "REVIEW":
        return set(flag.subject_ids)
    rows = (await db.execute(select(Review.reviewer_id, Review.reviewee_id)
                             .where(Review.id.in_(list(flag.subject_ids))))).all()  # fmt: skip
    return {u for r in rows for u in r}


async def _items(db: AsyncSession, flags: list[IntegrityFlag]) -> list[FlagItem]:
    """A page of flags with their subjects in two statements, whatever the page holds (one
    subject lookup per flag was an N+1, D492). Review subjects in the flag's own order."""
    review_ids = [i for f in flags if f.subject_type == "REVIEW" for i in f.subject_ids]
    reviews: dict[uuid.UUID, tuple[uuid.UUID, uuid.UUID]] = {}
    if review_ids:
        rows = await db.execute(
            select(Review.id, Review.reviewer_id, Review.reviewee_id)
            .where(Review.id.in_(review_ids))
        )  # fmt: skip
        reviews = {rid: (a, b) for rid, a, b in rows.tuples().all()}
    people = [i for f in flags if f.subject_type != "REVIEW" for i in f.subject_ids]
    people += [u for pair in reviews.values() for u in pair]
    names = await display_names(db, people) if people else {}

    def subjects(f: IntegrityFlag) -> list[Subject]:
        if f.subject_type == "REVIEW":
            return [Subject(id=rid, kind="REVIEW",
                            name=f"{names.get(reviews[rid][0], 'Deleted user')} about "
                                 f"{names.get(reviews[rid][1], 'Deleted user')}")
                    for rid in f.subject_ids if rid in reviews]  # fmt: skip
        return [Subject(id=i, kind="USER", name=names.get(i, "Deleted user"))
                for i in f.subject_ids]  # fmt: skip

    return [FlagItem(id=f.id, rule=f.rule.value, rule_label=FLAG_RULE_LABELS[f.rule],
                     status=f.status.value, subjects=subjects(f), created_at=f.created_at,
                     last_seen_at=f.last_seen_at) for f in flags]  # fmt: skip


async def list_flags(
    ctx: Ctx, *, status: str | None = None, rule: str | None = None, cursor: str | None = None
) -> FlagList:
    """`GET /admin/flags`: grouped by rule, oldest first within a rule."""
    authorize(ctx.principal, "admin.flag.read")
    async with _system() as db:
        cond: list[Any] = []
        if status:
            cond.append(IntegrityFlag.status == FlagStatus(status))
        if rule:
            cond.append(IntegrityFlag.rule == rule)
        total = await db.scalar(select(func.count()).select_from(IntegrityFlag).where(*cond))
        counts = Counter(
            r.value
            for r in await db.scalars(
                select(IntegrityFlag.rule).where(IntegrityFlag.status == FlagStatus.OPEN)
            )
        )
        q = select(IntegrityFlag).where(*cond)
        if cursor:
            at, fid = _decode(cursor)
            q = q.where(
                (IntegrityFlag.created_at > at)
                | ((IntegrityFlag.created_at == at) & (IntegrityFlag.id > fid))
            )
        rows = list(await db.scalars(
            q.order_by(IntegrityFlag.created_at, IntegrityFlag.id).limit(PAGE + 1)))  # fmt: skip
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        items = sorted(await _items(db, rows), key=lambda i: (i.rule, i.created_at))
        return FlagList(
            items=items, open_by_rule=dict(counts), total=int(total or 0),
            next_cursor=_cursor(rows[-1].created_at, rows[-1].id) if more and rows else None,
        )  # fmt: skip


async def _visible_reviews(
    db: AsyncSession, flag: IntegrityFlag
) -> tuple[list[VisibleReview], int]:
    """The reviews a flag concerns: VISIBLE ones in full, hidden ones as a count only (D271). A
    coding flag concerns none."""
    if flag.rule is FlagRule.CODE_SIMILARITY:
        return [], 0
    if flag.subject_type == "REVIEW":
        q = select(Review).where(Review.id.in_(list(flag.subject_ids)))
    else:
        people = list(flag.subject_ids)
        q = select(Review).where(Review.reviewer_id.in_(people) | Review.reviewee_id.in_(people))
    rows = list(await db.scalars(q.order_by(Review.created_at.desc()).limit(REVIEW_LIMIT)))
    shown = [r for r in rows if r.visibility is ReviewVisibility.VISIBLE]
    hidden = len(rows) - len(shown)
    titles = dict((await db.execute(select(Project.id, Project.title).where(
        Project.id.in_({r.project_id for r in shown})))).tuples().all())  # fmt: skip
    names = await display_names(db, [r.reviewer_id for r in shown] + [r.reviewee_id for r in shown])
    return [
        VisibleReview(id=r.id, project_title=titles.get(r.project_id, ""),
                      reviewer=names.get(r.reviewer_id, "Deleted user"),
                      reviewee=names.get(r.reviewee_id, "Deleted user"), overall=r.overall,
                      comment=r.comment, status=r.status.value, weight=str(r.weight))
        for r in shown
    ], hidden  # fmt: skip


async def flag_detail(ctx: Ctx, flag_id: uuid.UUID) -> FlagDetail:
    """`GET /admin/flags/{id}`: with §9.15's effect when it is still open (nothing written)."""
    authorize(ctx.principal, "admin.flag.read")
    async with _system() as db:
        flag = await db.get(IntegrityFlag, flag_id)
        if flag is None:
            raise NotFoundError
        item = (await _items(db, [flag]))[0]
        shown, hidden = await _visible_reviews(db, flag)
        people = await _people(db, flag)
        decider = await db.scalar(select(User.display_name).where(User.id == flag.decided_by)) \
            if flag.decided_by else None  # fmt: skip
        details, reason, decided_at = dict(flag.details), flag.reason, flag.decided_at
        status = flag.status
        note = CODING_FLAG_EFFECT if flag.rule is FlagRule.CODE_SIMILARITY else None
    effect: list[EffectRow] = []
    if status is FlagStatus.OPEN:
        rows = await integrity.flag_effect(flag_id, ctx.now)
        async with _system() as db:
            names = await display_names(db, [e.developer_id for e in rows])
        effect = [EffectRow(developer_id=e.developer_id, name=names.get(e.developer_id, ""),
                            before=e.before, after=e.after) for e in rows]  # fmt: skip
    why = None
    if ctx.uid in people:
        why = "This flag is about you, so another admin decides it."
    elif status is not FlagStatus.OPEN:
        why = "This flag was decided."
    return FlagDetail(flag=item, details=details, reviews=shown, hidden_reviews=hidden,
                      effect=effect, effect_note=note, decided_by=decider, reason=reason,
                      decided_at=decided_at,
                      can_decide=why is None, cannot_reason=why)  # fmt: skip


async def _check_flag(ctx: Ctx, flag_id: uuid.UUID) -> IntegrityFlag:
    async with _system() as db:
        flag: IntegrityFlag | None = await db.get(IntegrityFlag, flag_id)
        if flag is None:
            raise NotFoundError
        if ctx.uid in await _people(db, flag):
            raise ForbiddenError("This flag is about you, so another admin decides it.")
        if flag.status is not FlagStatus.OPEN:
            raise InvalidStateTransition(flag.status.value, [], "This flag was already decided.")
        return flag


async def confirm(
    ctx: Ctx, flag_id: uuid.UUID, reason: str, *, suspension: SuspensionIn | None
) -> FlagDecisionOut:
    """`POST /admin/flags/{id}/confirm` (step-up, D270, D272)."""
    authorize(ctx.principal, "admin.flag.confirm")
    require_step_up(ctx)
    await _check_flag(ctx, flag_id)
    targets: list[uuid.UUID] = []
    if suspension is not None:
        async with _system() as db:
            flag = await db.get(IntegrityFlag, flag_id)
            if flag is None:
                raise NotFoundError
            people = sorted(await _people(db, flag), key=str)
            targets = list(await db.scalars(select(User.id).where(
                User.id.in_(people), User.status == "ACTIVE").order_by(User.id)))  # fmt: skip
            # Every suspension must be allowed before anything is decided (D272).
            await sanctions.check_target(db, ctx.uid, targets, {SanctionKind.SUSPENSION})
            await sanctions.check_sections(db, suspension.policy_sections, ctx.now)
    projects = await integrity.confirm_flag(
        flag_id, reason, ctx.uid, ctx.now, sanction=suspension is not None
    )
    suspended = 0
    for uid in targets:
        if suspension is None:
            break
        async with _system() as db:
            await sanctions.check_target(db, ctx.uid, [uid], {SanctionKind.SUSPENSION})
            user = await sanctions.lock_user(db, uid)
            if user.status.value == "ACTIVE":
                _version, settings = await platform_settings.get_active(db)
                await sanctions.issue(
                    db, user, suspension.sanction(), source=SanctionSource.FLAG,
                    source_id=flag_id, admin_id=ctx.uid, now=ctx.now, settings=settings,
                )  # fmt: skip
                suspended += 1
            await db.commit()
    return FlagDecisionOut(flag_id=flag_id, status="CONFIRMED", projects_rerun=len(projects),
                           suspended=suspended)  # fmt: skip


async def dismiss(ctx: Ctx, flag_id: uuid.UUID, reason: str) -> FlagDecisionOut:
    """`POST /admin/flags/{id}/dismiss` (no step-up: it restores weights, D272)."""
    authorize(ctx.principal, "admin.flag.dismiss")
    await _check_flag(ctx, flag_id)
    projects = await integrity.dismiss_flag(flag_id, reason, ctx.uid, ctx.now)
    return FlagDecisionOut(flag_id=flag_id, status="DISMISSED", projects_rerun=len(projects),
                           suspended=0)  # fmt: skip


# --------------------------------------------------------------------------- contests


async def _contest_item(db: AsyncSession, c: ReviewContest) -> ContestItem:
    return (await _contest_items(db, [c]))[0]


async def _contest_items(db: AsyncSession, contests: list[ReviewContest]) -> list[ContestItem]:
    """Contests with their review, names, project title and latest dispute: four statements for
    the whole page (four per contest was an N+1, D492)."""
    if not contests:
        return []
    review_ids = list({c.review_id for c in contests})
    reviews = {r.id: r for r in await db.scalars(select(Review).where(Review.id.in_(review_ids)))}
    names = await display_names(
        db, [u for r in reviews.values() for u in (r.reviewer_id, r.reviewee_id)]
    )
    titles = dict((await db.execute(
        select(Project.id, Project.title).where(Project.id.in_({c.project_id for c in contests}))
    )).tuples().all())  # fmt: skip
    latest = {d.review_id: d for d in await db.scalars(
        select(Dispute).where(Dispute.review_id.in_(review_ids))
        .order_by(Dispute.review_id, Dispute.created_at.desc()).distinct(Dispute.review_id)
    )}  # fmt: skip
    items = []
    for c in contests:
        review, d = reviews.get(c.review_id), latest.get(c.review_id)
        items.append(ContestItem(
            id=c.id, review_id=c.review_id, project_title=titles.get(c.project_id) or "",
            reviewer=names.get(review.reviewer_id, "") if review else "",
            reviewee=names.get(review.reviewee_id, "") if review else "",
            status=c.status.value,
            dispute_id=d.id if d else None, dispute_status=d.status.value if d else None,
            created_at=c.created_at,
        ))  # fmt: skip
    return items


async def list_contests(
    ctx: Ctx, *, status: str | None = None, cursor: str | None = None
) -> ContestList:
    """`GET /admin/contests`: oldest first."""
    authorize(ctx.principal, "admin.contest.read")
    async with _system() as db:
        cond = [ReviewContest.status == ContestStatus(status)] if status else []
        total = await db.scalar(select(func.count()).select_from(ReviewContest).where(*cond))
        q = select(ReviewContest).where(*cond)
        if cursor:
            at, cid = _decode(cursor)
            q = q.where(
                (ReviewContest.created_at > at)
                | ((ReviewContest.created_at == at) & (ReviewContest.id > cid))
            )
        rows = list(await db.scalars(
            q.order_by(ReviewContest.created_at, ReviewContest.id).limit(PAGE + 1)
        ))  # fmt: skip
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        return ContestList(
            items=await _contest_items(db, rows), total=int(total or 0),
            next_cursor=_cursor(rows[-1].created_at, rows[-1].id) if more and rows else None,
        )  # fmt: skip


async def contest_detail(ctx: Ctx, contest_id: uuid.UUID) -> ContestDetail:
    """`GET /admin/contests/{id}` (the link Phase 11 sends, D263)."""
    authorize(ctx.principal, "admin.contest.read")
    async with _system() as db:
        c = await db.get(ReviewContest, contest_id)
        if c is None:
            raise NotFoundError
        item = await _contest_item(db, c)
        review = await db.get(Review, c.review_id)
        visible = None
        if review is not None and review.visibility is ReviewVisibility.VISIBLE:
            names = await display_names(db, [review.reviewer_id, review.reviewee_id])
            visible = VisibleReview(
                id=review.id, project_title=item.project_title,
                reviewer=names.get(review.reviewer_id, ""),
                reviewee=names.get(review.reviewee_id, ""),
                overall=review.overall, comment=review.comment, status=review.status.value,
                weight=str(review.weight),
            )  # fmt: skip
        closes = None
        why = None
        if item.dispute_id is not None and item.dispute_status == DisputeStatus.EVIDENCE.value:
            closes = await db.scalar(select(Dispute.evidence_deadline)
                                     .where(Dispute.id == item.dispute_id))  # fmt: skip
            why = "Its dispute is collecting evidence; decide it when the window closes."
        if review is not None and ctx.uid in (review.reviewer_id, review.reviewee_id):
            why = "This review is yours, so another admin decides it."
        if c.status is not ContestStatus.OPEN:
            why = "This contest was decided."
        return ContestDetail(contest=item, review=visible, reason=c.reason,
                             evidence_ids=list(c.evidence_ids), evidence_closes_at=closes,
                             decision_reason=c.decision_reason, decided_at=c.decided_at,
                             can_decide=why is None, cannot_reason=why)  # fmt: skip


async def decide_contest(
    ctx: Ctx, contest_id: uuid.UUID, outcome: str, reason: str
) -> ContestDetail:
    """`POST /admin/contests/{id}/decide` (step-up). With an UNFAIR_REVIEW dispute with an
    admin, both are decided in one transaction (D269)."""
    authorize(ctx.principal, "admin.contest.decide")
    require_step_up(ctx)
    async with _system() as db:
        c = await db.get(ReviewContest, contest_id)
        if c is None:
            raise NotFoundError
        review = await db.get(Review, c.review_id)
        if review is not None and ctx.uid in (review.reviewer_id, review.reviewee_id):
            raise ForbiddenError("This review is yours, so another admin decides it.")
        if ctx.principal.role != UserRole.ADMIN.value:
            raise NotFoundError
        dispute_id = await db.scalar(select(Dispute.id).where(
            Dispute.review_id == c.review_id, Dispute.status.in_(list(OPEN_DISPUTES))))  # fmt: skip
        review_id = c.review_id
    rerun: uuid.UUID | None
    if dispute_id is not None:
        async with _system() as db:
            case = await dispute_outcomes.load_case(db, dispute_id, lock=True)
            if case.d.status is DisputeStatus.EVIDENCE:
                raise InvalidStateTransition(
                    case.d.status.value, [], "Its dispute is collecting evidence; decide it when "
                    "the window closes.")  # fmt: skip
            body = ResolveIn(outcome="REMOVE_REVIEW" if outcome == "UPHELD" else "KEEP_REVIEW",
                             reason=reason)  # fmt: skip
            plan = await dispute_outcomes.apply(db, case, body, admin_id=ctx.uid, now=ctx.now)
            await dispute_outcomes.record_resolution(db, ctx, case, body, plan)
            rerun = plan.rerun_project
            await db.commit()
    else:
        async with _system() as db:
            _to, rerun = await contests.decide_contest_in(
                db, review_id, ContestStatus(outcome), reason, actor_id=ctx.uid,
                actor_role="ADMIN", now=ctx.now,
            )  # fmt: skip
            await db.commit()
    if rerun is not None:
        reviews.after_completion(rerun)
    return await contest_detail(ctx, contest_id)
