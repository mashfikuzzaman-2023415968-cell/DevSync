"""Reports of people and content (spec §25.8, §25.3.5; D388).

Anyone signed in reports a person or an item they can see. Who can see what follows the item's own
rules: a revealed review and its response, a comment or post of a workspace the reporter belongs
to, a statement of a case the reporter is a party to, any active account but their own. Anything
else is 404, so a report says nothing about an item the reporter couldn't read.

**Anonymity.** The reporter's id is read only by admins here and by the reporter in `mine()`.
Nothing written for the reported person (a hidden text's reason, a sanction, a misconduct case,
which an admin opens in their own name) carries it, and an admin who is the reported person
doesn't see the report at all.

**Order.** Harassment and threats come first and raise a high alert. An admin opening a report
moves it to UNDER_REVIEW; one action ends it: hide a review comment or response (step-up), a
sanction (step-up), a misconduct case, or no action. The reporter learns the outcome in general
terms. Coordinated rating manipulation goes through the existing integrity flags: the report
shows the person's open flags.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import case, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.clock import to_display
from app.core.errors import (
    DomainError,
    ErrorCode,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.fair_work_labels import CONTENT_RULE_LABELS
from app.core.fair_work_types import (
    ContentRule,
    ReportAction,
    ReportCategory,
    ReportStatus,
    ReportTarget,
    ResponseStatus,
    SanctionScope,
    SanctionSource,
)
from app.core.money_types import AlertSeverity, DisputeOrigin
from app.core.money_types import DisputeCategory as C
from app.core.notification_types import NotificationType
from app.core.review_types import ReviewStatus, ReviewVisibility
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import Report, ReviewResponse
from app.models.formation import Team, TeamMember
from app.models.identity import User, UserStatus
from app.models.money import Dispute, DisputeStatement
from app.models.profiles import StoredFile
from app.models.projects import Project
from app.models.reviews import IntegrityFlag, Review
from app.models.workspace import Comment, DiscussionPost
from app.schemas.reports import (
    AdminReport,
    AdminReportItem,
    AdminReportList,
    HideIn,
    MyReport,
    MyReports,
    OpenFlag,
    ReportActionIn,
    ReportIn,
    ReportTargetView,
)
from app.services import dispute_stages as stages
from app.services import money_notify, sanctions
from app.services import workspace as wsp
from app.services.context import Ctx, require_step_up
from app.services.notifications import EmailSpec, notify
from app.services.people import display_names
from app.services.platform_settings import get_active

PAGE = 25
OPEN = (ReportStatus.RECEIVED, ReportStatus.UNDER_REVIEW)
URGENT = ReportCategory.HARASSMENT_OR_THREAT
HIDEABLE = (ReportTarget.REVIEW, ReportTarget.REVIEW_RESPONSE)
TARGET_WORDS = {
    ReportTarget.USER: "A person's account",
    ReportTarget.REVIEW: "A review",
    ReportTarget.REVIEW_RESPONSE: "A response to a review",
    ReportTarget.TASK_COMMENT: "A comment on a task",
    ReportTarget.DISCUSSION_POST: "A discussion post",
    ReportTarget.DISPUTE_STATEMENT: "A statement in a dispute",
}
CONFLICT = "You made this report, so another admin handles it."


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _bad(name: str, message: str) -> DomainError:
    return DomainError(message, code=ErrorCode.VALIDATION_ERROR, fields={name: message})


@dataclass
class Target:
    """The reported item: whose it is, its words and where it lives."""

    user_id: uuid.UUID
    text: str | None
    hidden: bool
    project_id: uuid.UUID | None
    dispute_id: uuid.UUID | None
    row: Any


# --------------------------------------------------------------------------- the reported item


async def _review_shown(db: AsyncSession, review_id: uuid.UUID) -> Review | None:
    review = await db.get(Review, review_id)
    if review is None or review.visibility is not ReviewVisibility.VISIBLE:
        return None
    return None if review.status is ReviewStatus.INVALIDATED else review


async def _target(  # noqa: PLR0911 - one answer per kind of item
    db: AsyncSession, kind: ReportTarget, target_id: uuid.UUID
) -> Target | None:
    """The item, whoever asks; `_visible` decides whether the reporter may name it."""
    if kind is ReportTarget.USER:
        user = await db.get(User, target_id)
        if user is None or user.status not in (UserStatus.ACTIVE, UserStatus.SUSPENDED):
            return None
        return Target(user.id, None, False, None, None, user)
    if kind is ReportTarget.REVIEW:
        review = await _review_shown(db, target_id)
        if review is None:
            return None
        return Target(review.reviewer_id, review.comment or None, review.comment_hidden,
                      review.project_id, None, review)  # fmt: skip
    if kind is ReportTarget.REVIEW_RESPONSE:
        response = await db.get(ReviewResponse, target_id)
        review = await _review_shown(db, response.review_id) if response else None
        if response is None or review is None:
            return None
        hidden = response.status == ResponseStatus.HIDDEN_BY_ADMIN.value
        return Target(response.author_id, response.body, hidden, review.project_id, None, response)
    if kind is ReportTarget.TASK_COMMENT:
        comment = await db.get(Comment, target_id)
        if comment is None or comment.deleted_at is not None:
            return None
        return Target(comment.author_id, comment.body, False, comment.project_id, None, comment)
    if kind is ReportTarget.DISCUSSION_POST:
        post = await db.get(DiscussionPost, target_id)
        if post is None or post.deleted_at is not None:
            return None
        return Target(post.author_id, post.body, False, post.project_id, None, post)
    statement = await db.get(DisputeStatement, target_id)
    dispute = await db.get(Dispute, statement.dispute_id) if statement else None
    if statement is None or dispute is None:
        return None
    return Target(statement.author_id, statement.body, statement.purged_at is not None,
                  dispute.project_id, dispute.id, statement)  # fmt: skip


async def _visible(ctx: Ctx, db: AsyncSession, kind: ReportTarget, t: Target) -> bool:
    if kind in (ReportTarget.TASK_COMMENT, ReportTarget.DISCUSSION_POST):
        if t.project_id is None:
            return False
        try:
            await wsp.load(ctx, t.project_id, write=False, admin_read=False)
        except DomainError:
            return False
        return True
    if kind is ReportTarget.DISPUTE_STATEMENT:
        dispute = await db.get(Dispute, t.dispute_id) if t.dispute_id else None
        return dispute is not None and ctx.uid in stages.parties(dispute)
    return True


async def _people_projects(db: AsyncSession, user_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """Projects the person took part in, as client or team member: where a case can be opened."""
    member = select(Team.project_id).join(TeamMember, TeamMember.team_id == Team.id).where(
        TeamMember.developer_id == user_id)  # fmt: skip
    own = select(Project.id).where(Project.client_id == user_id)
    # One id list rather than `client_id = … OR id IN (…)`, which read every project (D492).
    rows = await db.execute(
        select(Project.id, Project.title)
        .where(Project.id.in_(member.union(own)))
        .order_by(Project.created_at.desc()).limit(50)
    )  # fmt: skip
    return dict(rows.tuples().all())


# --------------------------------------------------------------------------- reporting


async def create(ctx: Ctx, body: ReportIn) -> MyReport:
    """`POST /reports`. A restriction on opening cases stops reports too, except threats."""
    authorize(ctx.principal, "report.create")
    if body.category is not URGENT:
        await sanctions.require_not_restricted(ctx, SanctionScope.OPENING_CASES)
    async with _system() as db:
        t = await _target(db, body.target_type, body.target_id)
        if t is None or not await _visible(ctx, db, body.target_type, t):
            raise NotFoundError
        if t.user_id == ctx.uid:
            raise _bad("target_id", "You can't report yourself.")
        files = list(dict.fromkeys(body.file_ids))
        if files:
            owned = set(await db.scalars(
                select(StoredFile.id).where(StoredFile.id.in_(files),
                                            StoredFile.owner_id == ctx.uid)))  # fmt: skip
            if owned != set(files):
                raise _bad("file_ids", "Attach files you uploaded.")
        row = Report(
            id=uuid.uuid4(), reporter_id=ctx.uid, target_type=body.target_type.value,
            target_id=body.target_id, target_user_id=t.user_id, category=body.category.value,
            description=body.description.strip(), file_ids=files, created_at=ctx.now,
        )  # fmt: skip
        db.add(row)
        await db.flush()
        await write_audit(
            db, action="report.received", entity_type="report", entity_id=row.id,
            actor_id=ctx.uid, actor_role=ctx.principal.role,
            after={"category": row.category, "target_type": row.target_type},
        )  # fmt: skip
        if body.category is URGENT:
            from app.services import admin_alerts  # noqa: PLC0415 - imports the dispute services

            await admin_alerts.raise_alert(
                db, type_="report.threat", severity=AlertSeverity.HIGH, entity_type="report",
                entity_id=row.id, message="Someone reported harassment or a threat. Look at it "
                "first.", details={"target_type": row.target_type}, now=ctx.now,
            )  # fmt: skip
        title = "We received your report"
        text = ("We'll review it and tell you the outcome. The person you reported won't learn "
                "who reported them.")  # fmt: skip
        await notify(db, ctx.uid, NotificationType.REPORT_RECEIVED, title=title, body=text,
                     link="/reports", at=ctx.now,
                     email=_email(title, text))  # fmt: skip
        out = _mine(row)
        await db.commit()
    return out


def _email(title: str, text: str) -> EmailSpec:
    return EmailSpec("report_notice", {"title": title, "detail": text})


def _mine(row: Report) -> MyReport:
    return MyReport(
        id=row.id, target_type=ReportTarget(row.target_type),
        target_label=TARGET_WORDS[ReportTarget(row.target_type)],
        category=ReportCategory(row.category), status=row.status.value,
        created_at=row.created_at, handled_at=row.handled_at,
    )  # fmt: skip


async def mine(ctx: Ctx) -> MyReports:
    """`GET /me/reports`: your reports, newest first, with the outcome in general terms."""
    authorize(ctx.principal, "report.create")
    async with _system() as db:
        rows = await db.scalars(
            select(Report).where(Report.reporter_id == ctx.uid)
            .order_by(Report.created_at.desc(), Report.id.desc()).limit(100)
        )  # fmt: skip
        return MyReports(items=[_mine(r) for r in rows])


# --------------------------------------------------------------------------- the admin queue


def _rank() -> Any:
    return case((Report.category == URGENT.value, 0), else_=1)


def _cursor(values: list[Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(values).encode()).decode()


def _decode(cursor: str, size: int) -> list[Any]:
    try:
        values = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        if not isinstance(values, list) or len(values) != size:
            raise TypeError
        return [int(values[0]), datetime.fromisoformat(values[1]), uuid.UUID(str(values[2]))]
    except (ValueError, TypeError, binascii.Error) as exc:
        raise DomainError("That page link is invalid.", code=ErrorCode.BAD_REQUEST,
                          fields={"cursor": "Invalid"}) from exc  # fmt: skip


async def queue(ctx: Ctx, *, show: str = "OPEN", cursor: str | None = None) -> AdminReportList:
    """`GET /admin/reports`: open ones with threats first, oldest first; or handled, newest first.
    Reports about the admin themselves are left out."""
    authorize(ctx.principal, "admin.report.read")
    async with _system() as db:
        rank = _rank()
        handled = show == "HANDLED"
        q = select(Report, rank.label("rank")).where(
            Report.status.in_([s for s in ReportStatus if (s in OPEN) != handled]),
            Report.target_user_id != ctx.uid,
        )  # fmt: skip
        key = tuple_(rank, Report.created_at, Report.id)
        if cursor:
            r, at, rid = _decode(cursor, 3)
            q = q.where(key < tuple_(r, at, rid) if handled else key > tuple_(r, at, rid))
        order = (
            (rank.desc(), Report.created_at.desc(), Report.id.desc()) if handled
            else (rank, Report.created_at, Report.id)
        )  # fmt: skip
        rows = (await db.execute(q.order_by(*order).limit(PAGE + 1))).all()
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        names = await display_names(db, [r.Report.target_user_id for r in rows])
        items = [_item(r.Report, names) for r in rows]
        last = rows[-1] if rows and more else None
        return AdminReportList(
            items=items,
            next_cursor=_cursor([int(last.rank), last.Report.created_at.isoformat(),
                                 str(last.Report.id)]) if last else None,
        )  # fmt: skip


def _item(r: Report, names: dict[uuid.UUID, str]) -> AdminReportItem:
    return AdminReportItem(
        id=r.id, category=ReportCategory(r.category), status=r.status.value,
        target_type=ReportTarget(r.target_type),
        target_user_name=names.get(r.target_user_id, "Deleted user"),
        urgent=r.category == URGENT.value, created_at=r.created_at,
    )  # fmt: skip


async def _load(db: AsyncSession, ctx: Ctx, report_id: uuid.UUID, *, lock: bool = False) -> Report:
    q = select(Report).where(Report.id == report_id)
    row = await db.scalar(q.with_for_update() if lock else q)
    if row is None or row.target_user_id == ctx.uid:
        raise NotFoundError  # an admin never reads a report about themselves
    return row


async def detail(ctx: Ctx, report_id: uuid.UUID) -> AdminReport:
    """`GET /admin/reports/{id}`. The first eligible admin to open it moves it to UNDER_REVIEW."""
    authorize(ctx.principal, "admin.report.read")
    async with _system() as db:
        row = await _load(db, ctx, report_id, lock=True)
        mine_ = row.reporter_id == ctx.uid
        if row.status is ReportStatus.RECEIVED and not mine_:
            row.status = ReportStatus.UNDER_REVIEW
            await write_audit(db, action="report.opened", entity_type="report", entity_id=row.id,
                              actor_id=ctx.uid, actor_role="ADMIN")  # fmt: skip
        out = await _view(db, row, conflict=CONFLICT if mine_ else None)
        await db.commit()
    return out


async def _view(db: AsyncSession, row: Report, *, conflict: str | None) -> AdminReport:
    kind = ReportTarget(row.target_type)
    t = await _target(db, kind, row.target_id)
    people = [row.reporter_id, row.target_user_id, *([row.handled_by] if row.handled_by else [])]
    names = await display_names(db, people)
    flags = await db.scalars(
        select(IntegrityFlag).where(IntegrityFlag.subject_ids.contains([row.target_user_id]),
                                    IntegrityFlag.status == "OPEN")
        .order_by(IntegrityFlag.created_at.desc()).limit(20)
    )  # fmt: skip
    projects = await _people_projects(db, row.target_user_id)
    case_id = row.action_ref if row.action == ReportAction.MISCONDUCT_CASE.value else None
    target = ReportTargetView(
        type=kind, id=row.target_id, user_id=row.target_user_id,
        user_name=names.get(row.target_user_id, "Deleted user"),
        text=t.text if t else None, hidden=bool(t and t.hidden),
        project_id=t.project_id if t else None, dispute_id=t.dispute_id if t else None,
        can_hide=bool(t and kind in HIDEABLE and t.text and not t.hidden),
    )  # fmt: skip
    return AdminReport(
        **_item(row, names).model_dump(), reporter_id=row.reporter_id,
        reporter_name=names.get(row.reporter_id, "Deleted user"), description=row.description,
        file_ids=list(row.file_ids), target=target,
        projects=[{"id": str(k), "title": v} for k, v in projects.items()],
        open_flags=[OpenFlag(id=f.id, rule=f.rule.value, created_at=f.created_at) for f in flags],
        action=ReportAction(row.action) if row.action else None, outcome_note=row.outcome_note,
        handled_by=names.get(row.handled_by) if row.handled_by else None,
        handled_at=row.handled_at, can_act=row.status in OPEN and conflict is None,
        conflict=conflict, misconduct_case_id=case_id,
    )  # fmt: skip


# --------------------------------------------------------------------------- acting


def _given[T](value: T | None) -> T:
    """A part `ReportActionIn` already requires for this action."""
    if value is None:
        raise RuntimeError("ReportActionIn let a required part through")
    return value


async def act(ctx: Ctx, report_id: uuid.UUID, body: ReportActionIn) -> AdminReport:
    """`POST /admin/reports/{id}/action`: one action ends the report."""
    authorize(ctx.principal, "admin.report.act")
    if body.action in (ReportAction.HIDE_CONTENT, ReportAction.SANCTION):
        require_step_up(ctx)
    async with _system() as db:
        row = await _load(db, ctx, report_id, lock=True)
        if row.reporter_id == ctx.uid:
            raise DomainError(CONFLICT, code=ErrorCode.CONFLICT_OF_INTEREST)
        if row.status not in OPEN:
            raise InvalidStateTransition(row.status.value, [], "This report has been handled.")
        kind = ReportTarget(row.target_type)
        ref: uuid.UUID | None = None
        if body.action is ReportAction.HIDE_CONTENT:
            ref = await _hide(db, ctx, kind, row.target_id, _given(body.hide_rule))
        elif body.action is ReportAction.SANCTION:
            given = _given(body.sanction)
            await sanctions.check_target(db, ctx.uid, [row.target_user_id], {given.kind})
            await sanctions.check_sections(db, given.policy_sections, ctx.now)
            user = await sanctions.lock_user(db, row.target_user_id)
            issued = await sanctions.issue(
                db, user, given, source=SanctionSource.REPORT, source_id=row.id,
                admin_id=ctx.uid, now=ctx.now, settings=(await get_active(db))[1],
            )  # fmt: skip
            ref = issued.id
        elif body.action is ReportAction.MISCONDUCT_CASE:
            ref = await _open_case(db, ctx, row, kind, body)
        await _finish(db, ctx, row, body.action, note=body.note, ref=ref)
        out = await _view(db, row, conflict=None)
        await db.commit()
    if body.action is ReportAction.MISCONDUCT_CASE and ref is not None:
        money_notify.queue_admin_notice(ref)
    return out


async def _finish(
    db: AsyncSession, ctx: Ctx, row: Report, action: ReportAction, *, note: str,
    ref: uuid.UUID | None,
) -> None:  # fmt: skip
    row.status = ReportStatus.NO_ACTION if action is ReportAction.NONE else ReportStatus.ACTIONED
    row.action, row.action_ref, row.outcome_note = action.value, ref, note.strip()
    row.handled_by, row.handled_at = ctx.uid, ctx.now
    await db.flush()
    await write_audit(
        db, action="report.handled", entity_type="report", entity_id=row.id, actor_id=ctx.uid,
        actor_role="ADMIN", after={"action": action.value, "ref": str(ref) if ref else None},
    )  # fmt: skip
    found = action is not ReportAction.NONE
    title = "We reviewed your report"
    text = (
        "We reviewed your report and took action under the rules. For privacy we don't share the "
        "details." if found else
        "We reviewed your report and found no breach of the rules. Thank you for telling us."
    )  # fmt: skip
    await notify(db, row.reporter_id, NotificationType.REPORT_OUTCOME, title=title, body=text,
                 link="/reports", at=ctx.now,
                 email=EmailSpec("report_notice", {"title": title, "detail": text}))  # fmt: skip


async def _hide(
    db: AsyncSession, ctx: Ctx, kind: ReportTarget, target_id: uuid.UUID, rule: ContentRule
) -> uuid.UUID:
    """The words go, the stars stay; the public reason is the rule, never the report."""
    if kind not in HIDEABLE:
        raise _bad("action", "Only a review's comment or a response can be hidden.")
    t = await _target(db, kind, target_id)
    if t is None:
        raise InvalidStateTransition("GONE", [], "This item can no longer be hidden.")
    if t.hidden or not t.text:
        raise InvalidStateTransition("HIDDEN", [], "There is no visible text to hide.")
    reason = CONTENT_RULE_LABELS[rule]
    if kind is ReportTarget.REVIEW:
        review: Review = t.row
        review.comment_hidden, review.comment_hidden_reason = True, reason
        review.comment_hidden_by, review.comment_hidden_at = ctx.uid, ctx.now
    else:
        response: ReviewResponse = t.row
        response.status, response.hidden_reason = ResponseStatus.HIDDEN_BY_ADMIN.value, reason
        response.hidden_by, response.hidden_at = ctx.uid, ctx.now
    await db.flush()
    await write_audit(
        db, action="review.comment_hidden" if kind is ReportTarget.REVIEW else "review.response_"
        "hidden", entity_type="review" if kind is ReportTarget.REVIEW else "review_response",
        entity_id=target_id, actor_id=ctx.uid, actor_role="ADMIN", after={"rule": rule.value},
    )  # fmt: skip
    return target_id


async def _open_case(
    db: AsyncSession, ctx: Ctx, row: Report, kind: ReportTarget, body: ReportActionIn
) -> uuid.UUID:
    """A misconduct case the admin opens in their own name, so the reporter stays unnamed. The
    admin who opens it can't investigate it (`case_eligibility`)."""
    from app.services import dispute_opening  # noqa: PLC0415 - opening imports the stages

    t = await _target(db, kind, row.target_id)
    project_id = t.project_id if t else None
    if kind is ReportTarget.USER or project_id is None:
        allowed = await _people_projects(db, row.target_user_id)
        if body.project_id is None or body.project_id not in allowed:
            raise _bad("project_id", "Choose a project this person took part in.")
        project_id = body.project_id
    elif body.project_id is not None and body.project_id != project_id:
        raise _bad("project_id", "The case belongs to the project of the reported item.")
    project = await db.get(Project, project_id)
    if project is None:
        raise NotFoundError
    case_ = dispute_opening.NewCase(
        category=C.MISCONDUCT, claim=_given(body.description).strip(), wish="MEASURE",
        opened_by=ctx.uid, respondent_id=row.target_user_id, actor_role="ADMIN",
        events=[{"date": to_display(ctx.now).date().isoformat(),
                 "text": "An admin opened this case after reviewing a report."}],
        linked_dispute_id=t.dispute_id if t else None, origin=DisputeOrigin.ADMIN,
    )  # fmt: skip
    settings = (await get_active(db))[1]
    new = await dispute_opening.start(db, project, case_, now=ctx.now, settings=settings)
    await dispute_opening.tell_opened(db, project, new, now=ctx.now)
    return new.id


async def hide(ctx: Ctx, kind: ReportTarget, target_id: uuid.UUID, body: HideIn) -> AdminReport:
    """`/admin/reviews/{id}/hide-comment` and `/admin/review-responses/{id}/hide`: the same as the
    report's HIDE_CONTENT action, from the item; only with the report that names it."""
    authorize(ctx.principal, "admin.report.act")
    require_step_up(ctx)  # before anything is looked up, as on every protected route
    async with _system() as db:
        row = await _load(db, ctx, body.report_id)
        if (ReportTarget(row.target_type), row.target_id) != (kind, target_id):
            raise _bad("report_id", "This report is about something else.")
    action = ReportActionIn(action=ReportAction.HIDE_CONTENT, note=body.reason,
                            hide_rule=body.reason_category)  # fmt: skip
    return await act(ctx, body.report_id, action)
