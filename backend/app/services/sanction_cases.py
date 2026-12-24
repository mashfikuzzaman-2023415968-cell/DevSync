"""What people and admins do with sanctions (spec §25.7, §25.10; D386): reading them, issuing one
directly, lifting, the appeal of a sanction that isn't part of a decision, and senior admins.

The appeal goes to a senior admin who didn't issue the sanction. It can end or soften it, never make
it harder: appealing must not be a risk.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.case_eligibility import AdminFacts, CaseFacts, CaseRole, Conflict, refusal
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.fair_work_types import (
    AppealPart,
    AppealResult,
    AppealStatus,
    AppealSubject,
    SanctionKind,
    SanctionSource,
    SanctionStatus,
)
from app.core.legal_text import LEGAL_BOUNDARY
from app.core.money_types import AlertSeverity
from app.core.money_types import DisputeStatus as S
from app.core.notification_types import NotificationType
from app.models.fair_work import Appeal, DisputeDecision, UserSanction
from app.models.identity import User, UserRole, UserStatus
from app.models.money import Dispute
from app.schemas.platform_settings import PlatformSettingsValues
from app.schemas.sanctions import (
    AdminSanctionOut,
    AdminUserSanctions,
    DirectSanctionIn,
    FindingLine,
    MySanctions,
    SanctionAppealDecisionIn,
    SanctionAppealIn,
    SanctionAppealItem,
    SanctionAppealOut,
    SanctionAppealQueue,
    SanctionIn,
    SanctionOut,
    SectionOut,
)
from app.services import case_records, sanctions
from app.services import dispute_investigation as cases
from app.services import dispute_stages as stages
from app.services.context import Ctx, require_step_up
from app.services.notifications import EmailSpec, notify
from app.services.people import display_names

GONE = "Deleted user"
RANK = {kind: i for i, kind in enumerate(SanctionKind)}  # mildest first, as the enum lists them
APPEALABLE_STATES = (SanctionStatus.ACTIVE, SanctionStatus.EXPIRED)


async def _settings(db: AsyncSession) -> PlatformSettingsValues:
    from app.services import platform_settings  # noqa: PLC0415

    _version, values = await platform_settings.get_active(db)
    return values


# --------------------------------------------------------------------------- reading


def with_case(row: UserSanction) -> bool:
    """Part of a decision: appealed with it, on the case's page, once (§25.7.3)."""
    return row.source == SanctionSource.DISPUTE.value and not row.protective


async def _after_appeal(db: AsyncSession, row: UserSanction) -> bool:
    """Issued by an appeal's decision in place of the one appealed: it had its appeal."""
    return (
        await db.scalar(
            select(Appeal.id)
            .where(Appeal.subject == AppealSubject.SANCTION.value,
                   Appeal.appellant_id == row.user_id,
                   Appeal.result == AppealResult.MODIFIED.value,
                   Appeal.decided_at == row.created_at)
            .limit(1)
        )
    ) is not None  # fmt: skip


async def _appeal_until(
    db: AsyncSession, row: UserSanction, settings: PlatformSettingsValues
) -> datetime | None:
    """Until when the person can appeal it here; None if they can't at all."""
    if row.kind is SanctionKind.INFORMAL_WARNING or with_case(row) or await _after_appeal(db, row):
        return None
    return row.created_at + timedelta(days=settings.dispute.appeal_days)


def _appeal_out(a: Appeal) -> SanctionAppealOut:
    return SanctionAppealOut(
        id=a.id, status=a.status, grounds=a.grounds, overlooked_evidence=a.overlooked_evidence,
        procedural_issue=a.procedural_issue,
        result=AppealResult(a.result) if a.result else None, result_reason=a.result_reason,
        created_at=a.created_at, decided_at=a.decided_at,
    )  # fmt: skip


async def _rows(
    db: AsyncSession, user_id: uuid.UUID, now: datetime, settings: PlatformSettingsValues
) -> list[tuple[UserSanction, Appeal | None, SanctionOut]]:
    rows = list(
        await db.scalars(
            select(UserSanction)
            .where(UserSanction.user_id == user_id)
            .order_by(UserSanction.created_at.desc(), UserSanction.id)
            .limit(200)
        )
    )
    filed = {
        a.sanction_id: a
        for a in await db.scalars(
            select(Appeal).where(Appeal.sanction_id.in_([r.id for r in rows]))
        )
    }
    # Its case can still be appealed; after that a decision's sanction stands.
    open_cases = set(
        await db.scalars(
            select(Dispute.id).where(
                Dispute.id.in_([r.source_id for r in rows if with_case(r)]),
                Dispute.status.in_([S.APPEAL_WINDOW, S.APPEALED]),
                Dispute.stage_deadline >= now,
            )
        )
    )
    headings = await sanctions.current_sections(db, now)
    out = []
    for r in rows:
        appeal = filed.get(r.id)
        until = await _appeal_until(db, r, settings)
        out.append((r, appeal, SanctionOut(
            id=r.id, kind=r.kind, scopes=r.scopes, status=r.status, protective=r.protective,
            reason=r.reason,
            policy_sections=[SectionOut(id=s, heading=headings.get(s, "")) for s in
                             r.policy_sections],
            source=r.source,
            dispute_id=r.source_id if r.source == SanctionSource.DISPUTE.value else None,
            starts_at=r.starts_at, ends_at=r.ends_at, final_at=r.final_at,
            lifted_reason=r.lifted_reason,
            can_appeal=appeal is None and r.status in APPEALABLE_STATES and until is not None
            and now <= until,
            appeal_until=until, appeal_with_case=r.source_id in open_cases,
            appeal=_appeal_out(appeal) if appeal is not None else None,
        )))  # fmt: skip
    return out


async def mine(ctx: Ctx) -> MySanctions:
    """`GET /me/sanctions`."""
    authorize(ctx.principal, "account.read")
    async with sanctions._system() as db:
        user = await db.get(User, ctx.uid)
        if user is None:
            raise NotFoundError
        found = await _rows(db, ctx.uid, ctx.now, await _settings(db))
        return MySanctions(
            restricted=user.status is UserStatus.SUSPENDED,
            final=any(r.status is SanctionStatus.FINAL for r, _a, _o in found),
            items=[o for _r, _a, o in found], legal_boundary=LEGAL_BOUNDARY,
        )  # fmt: skip


async def for_admin(ctx: Ctx, user_id: uuid.UUID) -> AdminUserSanctions:
    """`GET /admin/users/{id}/sanctions`: the history and earlier findings, as a guide."""
    authorize(ctx.principal, "admin.user.read")
    async with sanctions._system() as db:
        user = await db.get(User, user_id)
        if user is None:
            raise NotFoundError
        settings = await _settings(db)
        me_senior = await sanctions.is_senior(db, ctx.uid)
        found = await _rows(db, user_id, ctx.now, settings)
        names = await display_names(db, [r.decided_by for r, _a, _o in found])
        items = []
        for r, appeal, out in found:
            conflict = _conflict(r, ctx.uid, me_senior) if appeal is not None else None
            open_ = r.status is SanctionStatus.ACTIVE
            items.append(AdminSanctionOut(
                **out.model_dump(), factors={k: str(v) for k, v in r.factors.items()},
                decided_by=names.get(r.decided_by, GONE),
                can_lift=open_ and user_id != ctx.uid
                and (r.kind is not SanctionKind.BAN or me_senior),
                can_claim_appeal=appeal is not None and conflict is None
                and appeal.status == AppealStatus.FILED.value,
                can_decide_appeal=appeal is not None and conflict is None
                and appeal.status == AppealStatus.UNDER_REVIEW.value
                and appeal.reviewer_id == ctx.uid,
                appeal_conflict=conflict,
            ))  # fmt: skip
        live = user.status in (UserStatus.ACTIVE, UserStatus.SUSPENDED)
        own = user_id == ctx.uid
        return AdminUserSanctions(
            user_id=user_id, display_name=user.display_name, senior=user.admin_senior, items=items,
            findings=await _findings(db, user_id),
            policy_sections=[SectionOut(id=k, heading=v) for k, v in
                             (await sanctions.current_sections(db, ctx.now)).items()],
            max_days=settings.sanction.max_days, can_issue=live and not own,
            can_ban=live and not own and me_senior,
            can_change_senior=me_senior and user.role is UserRole.ADMIN
            and user.status is UserStatus.ACTIVE,
            cannot_reason="You can't sanction your own account." if own
            else None if live else "This account can't be sanctioned.",
        )  # fmt: skip


async def _findings(db: AsyncSession, user_id: uuid.UUID) -> list[FindingLine]:
    """Decisions that found against this person and still stand: not one an appeal reversed or sent
    back, and not one whose time to appeal is running (§14.1: an open case is not a finding)."""
    rows = await db.execute(
        select(DisputeDecision, Dispute.category)
        .join(Dispute, Dispute.id == DisputeDecision.dispute_id)
        .where(DisputeDecision.finding_subjects.contains([user_id]),
               Dispute.status.in_([S.RESOLVED, S.CLOSED]))
        .order_by(DisputeDecision.dispute_id, DisputeDecision.created_at.desc())
    )  # fmt: skip
    latest: dict[uuid.UUID, uuid.UUID] = {}
    found = []
    for row, category in rows.all():
        if row.dispute_id not in latest:
            last = await db.scalar(
                select(DisputeDecision.id).where(DisputeDecision.dispute_id == row.dispute_id)
                .order_by(DisputeDecision.created_at.desc(), DisputeDecision.id.desc()).limit(1)
            )  # fmt: skip
            latest[row.dispute_id] = last or row.id
        if latest[row.dispute_id] == row.id:
            found.append(FindingLine(dispute_id=row.dispute_id, category=category.value,
                                     summary=row.summary[:300],
                                     decided_at=row.created_at))  # fmt: skip
    return sorted(found, key=lambda f: f.decided_at, reverse=True)[:50]


# --------------------------------------------------------------------------- issuing, lifting


async def issue_direct(ctx: Ctx, user_id: uuid.UUID, body: DirectSanctionIn) -> AdminUserSanctions:
    """`POST /admin/users/{id}/sanctions` (step-up)."""
    authorize(ctx.principal, "admin.user.suspend")
    require_step_up(ctx)
    async with sanctions._system() as db:
        source, source_id = SanctionSource.DIRECT, None
        if body.dispute_id is not None:
            await _protects(db, ctx, body.dispute_id, user_id)
            source, source_id = SanctionSource.DISPUTE, body.dispute_id
        await sanctions.check_target(db, ctx.uid, [user_id], {body.kind})
        await sanctions.check_sections(db, body.policy_sections, ctx.now)
        user = await sanctions.lock_user(db, user_id)
        await sanctions.issue(
            db, user, body, source=source, source_id=source_id, admin_id=ctx.uid, now=ctx.now,
            settings=await _settings(db), protective=body.dispute_id is not None,
        )  # fmt: skip
        await db.commit()
    return await for_admin(ctx, user_id)


async def _protects(db: AsyncSession, ctx: Ctx, dispute_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Only the case's investigator, before the decision, and only for one of its parties."""
    d = await stages.load(db, dispute_id, lock=True)
    if d.status not in (S.EVIDENCE, S.UNDER_REVIEW):
        raise stages.refuse(d, "A protective measure belongs to a case that isn't decided yet.")
    await cases.require(db, d, ctx.uid, CaseRole.INVESTIGATE)
    cases.require_assigned(d, ctx.uid)
    if user_id not in stages.parties(d):
        raise sanctions.bad("dispute_id", "This person isn't a party of that case.")


async def _load(db: AsyncSession, sanction_id: uuid.UUID) -> tuple[User, UserSanction]:
    """The person, then their sanction, locked in that order everywhere."""
    owner = await db.scalar(select(UserSanction.user_id).where(UserSanction.id == sanction_id))
    if owner is None:
        raise NotFoundError
    user = await sanctions.lock_user(db, owner)
    row = await db.scalar(
        select(UserSanction).where(UserSanction.id == sanction_id).with_for_update()
        .execution_options(populate_existing=True)
    )  # fmt: skip
    if row is None:
        raise NotFoundError
    return user, row


async def lift(ctx: Ctx, sanction_id: uuid.UUID, reason: str) -> AdminUserSanctions:
    """`POST /admin/sanctions/{id}/lift` (step-up)."""
    authorize(ctx.principal, "admin.user.restore")
    require_step_up(ctx)
    async with sanctions._system() as db:
        user, row = await _load(db, sanction_id)
        if user.id == ctx.uid:
            raise ForbiddenError("You can't lift a sanction of your own account.")
        if row.kind is SanctionKind.BAN and not await sanctions.is_senior(db, ctx.uid):
            raise ForbiddenError("Only a senior admin can lift a ban.")
        if row.status is not SanctionStatus.ACTIVE:
            raise InvalidStateTransition(row.status.value, [], "This sanction isn't active.")
        await sanctions.close_appeal(db, row, ctx.uid, reason.strip(), ctx.now)
        await sanctions.end(db, user, row, SanctionStatus.LIFTED, now=ctx.now, actor_id=ctx.uid,
                            reason=reason.strip())  # fmt: skip
        await db.commit()
        user_id = user.id
    return await for_admin(ctx, user_id)


async def set_senior(
    ctx: Ctx, user_id: uuid.UUID, *, senior: bool, reason: str
) -> AdminUserSanctions:
    """`POST /admin/users/{id}/senior` (step-up): a senior admin grants or revokes it."""
    authorize(ctx.principal, "admin.admin.create")
    require_step_up(ctx)
    async with sanctions._system() as db:
        admins, seniors = await sanctions.lock_admins(db)
        if ctx.uid not in seniors:
            raise ForbiddenError("This needs a senior admin.")
        user = await db.get(User, user_id)
        if user is None:
            raise NotFoundError
        if user_id not in admins:
            raise InvalidStateTransition(user.status.value, [], "Only an active admin can be "
                                         "senior.")  # fmt: skip
        if user.admin_senior is senior:
            raise InvalidStateTransition("SENIOR" if senior else "ADMIN", [],
                                         "Nothing would change.")  # fmt: skip
        if not senior and seniors == [user_id]:
            raise ForbiddenError("This is the last senior admin; make another admin senior first.",
                                 code=ErrorCode.LAST_ADMIN)  # fmt: skip
        user.admin_senior = senior
        await db.flush()
        await write_audit(
            db, action="admin.senior_granted" if senior else "admin.senior_revoked",
            entity_type="user", entity_id=user_id, actor_id=ctx.uid, actor_role="ADMIN",
            before={"senior": not senior}, after={"senior": senior, "reason": reason.strip()},
        )  # fmt: skip
        await db.commit()
    return await for_admin(ctx, user_id)


# --------------------------------------------------------------------------- appeals


def _conflict(row: UserSanction, admin_id: uuid.UUID, senior: bool) -> str | None:
    """Reviewing needs a senior admin who neither issued it nor is the person it is about."""
    case = CaseFacts(
        parties=frozenset({row.user_id}), participants=frozenset(),
        deciders=frozenset({row.decided_by}),
    )  # fmt: skip
    why = refusal(AdminFacts(admin_id, senior), case, CaseRole.APPEAL)
    return SANCTION_CONFLICT.get(why, cases.CONFLICT_TEXT[why]) if why is not None else None


SANCTION_CONFLICT = {
    Conflict.PARTY: "This sanction is about you, so another admin reviews it.",
    Conflict.DECIDED_IT: "You issued this sanction, so another admin reviews it.",
}


async def _reviewers(db: AsyncSession, row: UserSanction) -> list[uuid.UUID]:
    admins = await db.execute(
        select(User.id, User.admin_senior)
        .where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE).order_by(User.id)
    )  # fmt: skip
    return [a for a, senior in admins if _conflict(row, a, senior) is None]


async def file_appeal(ctx: Ctx, sanction_id: uuid.UUID, body: SanctionAppealIn) -> MySanctions:
    """`POST /me/sanctions/{id}/appeal`, once, within the appeal window."""
    authorize(ctx.principal, "account.read")
    async with sanctions._system() as db:
        user, row = await _load(db, sanction_id)
        if user.id != ctx.uid:
            raise NotFoundError
        if with_case(row):
            raise InvalidStateTransition(
                row.status.value, [], "This sanction is part of a decision. Appeal the decision on "
                "the dispute's page.")  # fmt: skip
        until = await _appeal_until(db, row, await _settings(db))
        if until is None:
            raise InvalidStateTransition(row.status.value, [], "This can't be appealed.")
        if row.status not in APPEALABLE_STATES:
            raise InvalidStateTransition(row.status.value, [], "This sanction no longer applies.")
        if ctx.now > until:
            raise DomainError(code=ErrorCode.APPEAL_WINDOW_CLOSED)
        appeal = Appeal(
            subject=AppealSubject.SANCTION.value, sanction_id=row.id, appellant_id=ctx.uid,
            parts=[AppealPart.SANCTION.value], grounds=body.grounds.strip(),
            overlooked_evidence=body.overlooked_evidence, procedural_issue=body.procedural_issue,
            created_at=ctx.now,
        )  # fmt: skip
        appeal.sha256 = case_records.seal(appeal)
        db.add(appeal)
        try:
            await db.flush()
        except IntegrityError as exc:
            raise DomainError("You already appealed this sanction.",
                              code=ErrorCode.INVALID_STATE) from exc  # fmt: skip
        await write_audit(
            db, action="user.sanction_appealed", entity_type="user", entity_id=ctx.uid,
            actor_id=ctx.uid, actor_role=ctx.principal.role,
            after={"sanction_id": str(row.id), "appeal_id": str(appeal.id),
                   "sha256": appeal.sha256},
        )  # fmt: skip
        if not await _reviewers(db, row):
            from app.services import admin_alerts  # noqa: PLC0415

            await admin_alerts.raise_alert(
                db, type_="sanction.no_reviewer", severity=AlertSeverity.CRITICAL,
                entity_type="user", entity_id=ctx.uid, details={}, now=ctx.now,
                message="No senior admin can review an appeal of a sanction. Make another admin "
                "senior.",
            )  # fmt: skip
        await db.commit()
    return await mine(ctx)


async def withdraw_appeal(ctx: Ctx, sanction_id: uuid.UUID) -> MySanctions:
    """The person takes their appeal back before anyone reviews it."""
    authorize(ctx.principal, "account.read")
    async with sanctions._system() as db:
        user, row = await _load(db, sanction_id)
        appeal_id = await db.scalar(select(Appeal.id).where(Appeal.sanction_id == row.id))
        if user.id != ctx.uid or appeal_id is None:
            raise NotFoundError
        appeal = await _appeal(db, appeal_id)
        if appeal.status != AppealStatus.FILED.value:
            raise InvalidStateTransition(appeal.status, [], "This appeal is already in review.")
        appeal.status = AppealStatus.WITHDRAWN.value
        await db.flush()
        await write_audit(
            db, action="user.sanction_appeal_withdrawn", entity_type="user", entity_id=ctx.uid,
            actor_id=ctx.uid, actor_role=ctx.principal.role,
            after={"sanction_id": str(row.id), "appeal_id": str(appeal.id)},
        )  # fmt: skip
        await db.commit()
    return await mine(ctx)


async def _appeal(db: AsyncSession, appeal_id: uuid.UUID) -> Appeal:
    appeal = await db.scalar(
        select(Appeal).where(Appeal.id == appeal_id).with_for_update()
        .execution_options(populate_existing=True)
    )  # fmt: skip
    if appeal is None:
        raise NotFoundError
    return appeal


async def _reviewed(
    db: AsyncSession, ctx: Ctx, appeal_id: uuid.UUID
) -> tuple[Appeal, User, UserSanction]:
    """The appeal with its person and sanction, for an admin who may review it."""
    sanction_id = await db.scalar(select(Appeal.sanction_id).where(Appeal.id == appeal_id))
    if sanction_id is None:
        raise NotFoundError
    user, row = await _load(db, sanction_id)
    conflict = _conflict(row, ctx.uid, await sanctions.is_senior(db, ctx.uid))
    if conflict is not None:
        raise DomainError(conflict, code=ErrorCode.CONFLICT_OF_INTEREST)
    return await _appeal(db, appeal_id), user, row


async def claim_appeal(ctx: Ctx, appeal_id: uuid.UUID) -> uuid.UUID:
    """A senior admin takes the appeal; returns whose it is."""
    authorize(ctx.principal, "admin.dispute.resolve")
    async with sanctions._system() as db:
        appeal, user, row = await _reviewed(db, ctx, appeal_id)
        if appeal.status != AppealStatus.FILED.value:
            raise InvalidStateTransition(appeal.status, [], "This appeal isn't waiting any more.")
        appeal.status, appeal.reviewer_id = AppealStatus.UNDER_REVIEW.value, ctx.uid
        await db.flush()
        await write_audit(
            db, action="user.sanction_appeal_claimed", entity_type="user", entity_id=user.id,
            actor_id=ctx.uid, actor_role="ADMIN",
            after={"sanction_id": str(row.id), "appeal_id": str(appeal.id)},
        )  # fmt: skip
        user_id = user.id
        await db.commit()
    return user_id


async def decide_appeal(
    ctx: Ctx, appeal_id: uuid.UUID, body: SanctionAppealDecisionIn
) -> AdminUserSanctions:
    """`POST /admin/sanction-appeals/{id}/decision` (step-up)."""
    authorize(ctx.principal, "admin.dispute.resolve")
    require_step_up(ctx)
    async with sanctions._system() as db:
        appeal, user, row = await _reviewed(db, ctx, appeal_id)
        if appeal.status != AppealStatus.UNDER_REVIEW.value or appeal.reviewer_id != ctx.uid:
            raise InvalidStateTransition(appeal.status, ["claim"], "Claim this appeal first.")
        reason = body.reason.strip()
        if body.replacement is not None:
            _milder(row, body.replacement, ctx.now)
            await sanctions.check_sections(db, body.replacement.policy_sections, ctx.now)
        appeal.status, appeal.result = AppealStatus.DECIDED.value, body.result
        appeal.result_reason, appeal.decided_at = reason, ctx.now
        await db.flush()
        await write_audit(
            db, action="user.sanction_appeal_decided", entity_type="user", entity_id=user.id,
            actor_id=ctx.uid, actor_role="ADMIN",
            after={"sanction_id": str(row.id), "appeal_id": str(appeal.id), "result": body.result},
        )  # fmt: skip
        if body.replacement is not None:
            # The new one first: the account never opens for a moment between the two.
            await sanctions.issue(
                db, user, body.replacement, source=SanctionSource(row.source),
                source_id=row.source_id, admin_id=ctx.uid, now=ctx.now,
                settings=await _settings(db), protective=row.protective, appealable=False,
            )  # fmt: skip
        if body.result == "CONFIRMED":
            if row.kind is SanctionKind.BAN and row.status is SanctionStatus.ACTIVE:
                await sanctions.finalise(db, user, row, ctx.now)
        elif row.status in APPEALABLE_STATES:
            await sanctions.end(db, user, row, SanctionStatus.OVERTURNED, now=ctx.now,
                                actor_id=ctx.uid, reason=reason, tell=False)  # fmt: skip
        await _tell_result(db, user, row, body, ctx.now)
        user_id = user.id
        await db.commit()
    return await for_admin(ctx, user_id)


def _milder(row: UserSanction, new: SanctionIn, now: datetime) -> None:
    """An appeal never leaves someone worse off."""
    same = new.kind is row.kind
    longer = (
        same and new.days is not None and row.ends_at is not None
        and now + timedelta(days=new.days) > row.ends_at
    )  # fmt: skip
    wider = same and not {s.value for s in new.scopes} <= set(row.scopes)
    if RANK[new.kind] > RANK[row.kind] or longer or wider or (same and new.days is None):
        raise sanctions.bad("replacement", "An appeal can only make a sanction milder or shorter.")


RESULTS = {
    "CONFIRMED": "The sanction stays as it was.",
    "MODIFIED": "The sanction was replaced by a milder one.",
    "REVERSED": "The sanction was ended.",
}


async def _tell_result(
    db: AsyncSession, user: User, row: UserSanction, body: SanctionAppealDecisionIn, now: datetime
) -> None:
    if user.status is UserStatus.DELETED:
        return
    title = "Your appeal was decided"
    text = f"{RESULTS[body.result]} {body.reason.strip()[:600]} "
    if row.kind in sanctions.LOCKS_ACCOUNT and user.status is UserStatus.ACTIVE:
        text += "Your account is active again. "
    text += f"This decision is final on DevSync. {LEGAL_BOUNDARY}"
    await notify(db, user.id, NotificationType.APPEAL_DECIDED, title=title, body=text,
                 link=sanctions.link(row.id), at=now,
                 email=EmailSpec("sanction_notice", {"title": title, "detail": text}))  # fmt: skip


async def queue(ctx: Ctx) -> SanctionAppealQueue:
    """`GET /admin/sanction-appeals`: still to be decided, the oldest first."""
    authorize(ctx.principal, "admin.dispute.read")
    async with sanctions._system() as db:
        rows = (await db.execute(
            select(Appeal, UserSanction).join(UserSanction, UserSanction.id == Appeal.sanction_id)
            .where(Appeal.status.in_([AppealStatus.FILED.value, AppealStatus.UNDER_REVIEW.value]))
            .order_by(Appeal.created_at, Appeal.id).limit(100)
        )).all()  # fmt: skip
        senior = await sanctions.is_senior(db, ctx.uid)
        names = await display_names(
            db, [u for a, _s in rows for u in (a.appellant_id, a.reviewer_id) if u is not None]
        )
        return SanctionAppealQueue(items=[
            SanctionAppealItem(
                id=a.id, sanction_id=s.id, user_id=a.appellant_id,
                appellant=names.get(a.appellant_id, GONE), kind=s.kind, status=a.status,
                reviewer=names.get(a.reviewer_id) if a.reviewer_id else None,
                conflict=_conflict(s, ctx.uid, senior), created_at=a.created_at,
            ) for a, s in rows
        ])  # fmt: skip
