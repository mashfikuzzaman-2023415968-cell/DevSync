"""How a dispute opened from Phase 14 moves through its stages (§25.2, §25.6.3, D380).

`enter` is the only place that changes such a case's state: it checks `core/dispute_cases.MOVES`,
sets the stage's deadline, and leaves the audit entry and the project's activity. Every caller
holds the case's row lock. `advance_due` is the clock's side: each case it finds is locked and
checked again, so a repeated or overlapping run changes nothing twice.

Every period is a service target ("We aim to…"), never a legal deadline (§25.6.5)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dispute_cases as rules
from app.core import idempotency
from app.core.audit import write_audit
from app.core.authz import DisputeSide, authorize
from app.core.clock import display_time
from app.core.errors import InvalidStateTransition, NotFoundError
from app.core.fair_work_types import InfoRequestStatus, OfferStatus
from app.core.money_types import DisputeStatus as S
from app.core.notification_types import NotificationType
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import DisputeInfoRequest, SettlementOffer
from app.models.money import Dispute, DisputeStatement
from app.models.projects import Project
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import activity
from app.services.context import Ctx
from app.services.notifications import EmailSpec, notify

BATCH = 500
# What the project's activity feed calls the arrival in a stage.
EVENTS: dict[S, str] = {
    S.EVIDENCE: "dispute.formal",
    S.UNDER_REVIEW: "dispute.under_review",
    S.SETTLED: "dispute.settled",
    S.WITHDRAWN: "dispute.withdrawn",
    S.APPEAL_WINDOW: "dispute.decided",
    S.APPEALED: "dispute.appealed",
    S.RESOLVED: "dispute.resolved",
    S.CLOSED: "dispute.closed",
}


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def link(dispute_id: uuid.UUID) -> str:
    return f"/disputes/{dispute_id}"


def parties(d: Dispute) -> list[uuid.UUID]:
    """Who takes part. In a case an admin opened the respondent is the only party (§25.6.6): the
    admin isn't one, and the person who reported stays unnamed."""
    people = [d.respondent_id] if d.origin == "ADMIN" else [d.opened_by, d.respondent_id]
    if d.subject_user_id is not None:
        people.append(d.subject_user_id)
    return list(dict.fromkeys(people))


def side_of(d: Dispute, uid: uuid.UUID) -> str | None:
    if uid == d.opened_by and d.origin != "ADMIN":
        return "OPENER"
    if uid == d.respondent_id:
        return "RESPONDENT"
    return "SUBJECT" if d.subject_user_id is not None and uid == d.subject_user_id else None


def refuse(d: Dispute, message: str) -> InvalidStateTransition:
    return InvalidStateTransition(d.status.value, rules.ACTIONS[d.status], message)


async def first_time(db: AsyncSession, ctx: Ctx, key: str | None, path: str) -> bool:
    """Whether this `Idempotency-Key` is new. A repeat changes nothing and reads the case again."""
    if key is None:
        return True
    stored = await idempotency.begin(
        db, user_id=ctx.uid, key=idempotency.parse_key(key), now=ctx.now,
        fingerprint=idempotency.request_fingerprint("POST", path, {}),
    )  # fmt: skip
    if stored is not None:
        await db.rollback()
    return stored is None


async def finished(db: AsyncSession, ctx: Ctx, key: str | None) -> None:
    if key is not None:
        await idempotency.complete(db, user_id=ctx.uid, key=idempotency.parse_key(key),
                                   status_code=200, body={})  # fmt: skip


async def load(db: AsyncSession, dispute_id: uuid.UUID, *, lock: bool = False) -> Dispute:
    q = select(Dispute).where(Dispute.id == dispute_id)
    d = await db.scalar(
        q.with_for_update().execution_options(populate_existing=True) if lock else q
    )
    if d is None:
        raise NotFoundError
    return d


async def enter(
    db: AsyncSession, d: Dispute, to: S, *, now: datetime, settings: PlatformSettingsValues,
    cause: str, actor: tuple[uuid.UUID, str] | None = None, deadline: datetime | None = None,
) -> None:  # fmt: skip
    """One move of the state machine. `deadline` keeps an earlier one (an appeal that was
    withdrawn doesn't give the other side more time)."""
    before = d.status
    if d.process_version == 1 or to not in rules.MOVES[before]:
        raise refuse(d, "This dispute can't do that in its current stage.")
    d.status = to
    d.stage_deadline = deadline or rules.stage_deadline(
        to, now, negotiation_days=settings.dispute.negotiation_working_days,
        evidence_days=settings.dispute.evidence_working_days,
        appeal_days=settings.dispute.appeal_days, holidays=frozenset(settings.calendar.holidays),
    )  # fmt: skip
    if before is S.NEGOTIATION:
        await _lapse_offers(db, d.id, now)
    await db.flush()
    await write_audit(
        db, action=f"dispute.{to.value.lower()}", entity_type="dispute", entity_id=d.id,
        actor_id=actor[0] if actor else None, actor_role=actor[1] if actor else "SYSTEM",
        before={"status": before.value}, after={"status": to.value, "cause": cause},
    )  # fmt: skip
    if before is not S.OPEN and to in EVENTS:  # opening has its own entry
        activity.record_system(
            db, project_id=d.project_id, type=EVENTS[to], entity_type="DISPUTE", entity_id=d.id,
            actor_id=actor[0] if actor and actor[1] != "ADMIN" else None, subject_id=None,
            data={"dispute_id": d.id, "category": d.category.value,
                  "milestone_id": d.milestone_id}, at=now,
        )  # fmt: skip


async def withdraw(db: AsyncSession, d: Dispute, now: datetime) -> None:
    """The opener's withdrawal; `disputes.withdraw_in` gives back what the case held and leaves the
    audit entry, the activity and the notices."""
    if S.WITHDRAWN not in rules.MOVES[d.status]:
        raise refuse(d, "A case can be withdrawn until its investigation starts.")
    d.status = S.WITHDRAWN
    d.withdrawn_at = now
    d.stage_deadline = None
    await _lapse_offers(db, d.id, now)
    await db.flush()


async def _lapse_offers(db: AsyncSession, dispute_id: uuid.UUID, now: datetime) -> None:
    """An offer lives as long as direct resolution does (§25.2)."""
    await db.execute(
        update(SettlementOffer)
        .where(
            SettlementOffer.dispute_id == dispute_id,
            SettlementOffer.status == OfferStatus.OPEN.value,
        )
        .values(status=OfferStatus.LAPSED.value, responded_at=now)
    )


async def tell(
    db: AsyncSession, d: Dispute, kind: NotificationType, *, title: str, body: str, now: datetime,
    to: list[uuid.UUID] | None = None, email: bool = True,
) -> None:  # fmt: skip
    """One notice about the case, to every party unless `to` says who."""
    for uid in dict.fromkeys(parties(d) if to is None else to):
        await notify(
            db, uid, kind, title=title, body=body, link=link(d.id), at=now,
            email=EmailSpec("dispute_update", {"title": title, "detail": body}) if email else None,
        )  # fmt: skip
        await db.flush()


async def project_title(db: AsyncSession, d: Dispute) -> str:
    return (
        await db.scalar(select(Project.title).where(Project.id == d.project_id)) or "your project"
    )


# --------------------------------------------------------------------------- direct → formal


async def to_formal(
    db: AsyncSession, d: Dispute, *, now: datetime, settings: PlatformSettingsValues, cause: str,
    actor: tuple[uuid.UUID, str] | None = None,
) -> None:  # fmt: skip
    await enter(db, d, S.EVIDENCE, now=now, settings=settings, cause=cause, actor=actor)
    title = await project_title(db, d)
    until = display_time(d.stage_deadline) if d.stage_deadline else "the end of this stage"
    await tell(
        db, d, NotificationType.DISPUTE_FORMAL_STAGE,
        title=f"The dispute on “{title}” is now a formal case",
        body=f"Add your statement and files. We aim to finish this stage by {until}, or earlier "
             "once everyone has answered. An admin then looks into the case.", now=now,
    )  # fmt: skip


async def escalate(ctx: Ctx, dispute_id: uuid.UUID, key: str | None = None) -> uuid.UUID:
    """`POST /disputes/{id}/escalate`: either party may ask for the formal stage early (policy
    9.3)."""
    authorize(ctx.principal, "dispute.statement")
    from app.services import platform_settings  # noqa: PLC0415 - keeps this module importable first

    async with _system() as db:
        if not await first_time(db, ctx, key, f"/disputes/{dispute_id}/escalate"):
            return dispute_id
        d = await load(db, dispute_id, lock=True)
        side = side_of(d, ctx.uid)
        if side is None:
            raise NotFoundError
        authorize(ctx.principal, "dispute.statement", DisputeSide(side))
        if d.status is not S.NEGOTIATION:
            raise refuse(d, "Only a case in direct resolution can become a formal case.")
        _version, settings = await platform_settings.get_active(db)
        await to_formal(db, d, now=ctx.now, settings=settings, cause="PARTY",
                        actor=(ctx.uid, ctx.principal.role))  # fmt: skip
        await finished(db, ctx, key)
        await db.commit()
    return dispute_id


# --------------------------------------------------------------------------- formal → review


async def everyone_answered(db: AsyncSession, d: Dispute) -> bool:
    """Every party has posted since the case became formal: words exchanged in direct resolution
    don't end the evidence stage."""
    spoke = set(
        await db.scalars(
            select(DisputeStatement.author_id).where(
                DisputeStatement.dispute_id == d.id, DisputeStatement.kind == "STATEMENT"
            )
        )
    )
    return all(uid in spoke for uid in parties(d))


async def to_review(
    db: AsyncSession, d: Dispute, *, now: datetime, settings: PlatformSettingsValues, cause: str
) -> None:
    await enter(db, d, S.UNDER_REVIEW, now=now, settings=settings, cause=cause)
    await tell(
        db, d, NotificationType.DISPUTE_UNDER_REVIEW, title="Your dispute is being investigated",
        body="The evidence stage has ended. An admin with no link to this project looks into the "
             "case and may ask you a question. Nobody is presumed at fault.",
        now=now, email=False,
    )  # fmt: skip


# --------------------------------------------------------------------------- the clock


async def advance_due(now: datetime) -> dict[str, int]:
    """`disputes.advance`: direct resolution and evidence stages whose time has passed, and
    questions nobody answered. One transaction per case."""
    from app.services import platform_settings  # noqa: PLC0415

    async with _system() as db:
        _version, settings = await platform_settings.get_active(db)
        due = list(
            await db.scalars(
                select(Dispute.id)
                .where(
                    Dispute.process_version != 1,
                    Dispute.status.in_([S.NEGOTIATION, S.EVIDENCE]),
                    Dispute.stage_deadline <= now,
                )
                .order_by(Dispute.stage_deadline, Dispute.id)
                .limit(BATCH)
            )
        )
    moved = {"formal": 0, "under_review": 0}
    for dispute_id in due:
        async with _system() as db:
            d = await load(db, dispute_id, lock=True)
            if d.stage_deadline is None or d.stage_deadline > now:
                continue
            if d.status is S.NEGOTIATION:
                await to_formal(db, d, now=now, settings=settings, cause="DEADLINE")
                moved["formal"] += 1
            elif d.status is S.EVIDENCE:
                await to_review(db, d, now=now, settings=settings, cause="DEADLINE")
                moved["under_review"] += 1
            await db.commit()
    return {**moved, "questions_lapsed": await _lapse_questions(now)}


async def _lapse_questions(now: datetime) -> int:
    """A question nobody answered lapses; the case goes on without the answer (§25.6.3)."""
    async with _system() as db:
        rows = await db.scalars(
            update(DisputeInfoRequest)
            .where(
                DisputeInfoRequest.status == InfoRequestStatus.OPEN.value,
                DisputeInfoRequest.due_at <= now,
            )
            .values(status=InfoRequestStatus.LAPSED.value)
            .returning(DisputeInfoRequest.id)
        )
        count = len(list(rows))
        await db.commit()
    return count
