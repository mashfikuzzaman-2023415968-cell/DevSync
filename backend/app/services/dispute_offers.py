"""Settling a dispute directly (spec §25.6.3 stage 1; D381, D413).

Either side may offer a result the case allows; the other accepts or declines. One offer is open at
a time, and offers end with the stage. Accepting carries the result out at once through the same
engine a decision uses, under the same locks, with what it does compared with what the offer showed
(409 `PREVIEW_STALE` otherwise). A settlement has no appeal: both sides agreed to it."""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.authz import DisputeSide, authorize
from app.core.canonical import sha256_hex
from app.core.dispute_cases import CaseState, outcomes
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.fair_work_types import OfferStatus
from app.core.money_types import DisputeCategory as C
from app.core.money_types import DisputeOutcome as O
from app.core.money_types import DisputeStatus as S
from app.core.notification_types import NotificationType as N
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import SettlementOffer
from app.models.formation import TeamMember
from app.models.money import Dispute
from app.schemas.dispute_process import OfferIn
from app.schemas.disputes import OutcomeIn, Posting, PreviewOut
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import client_trust, money_notify, monitoring
from app.services import dispute_engine as engine
from app.services import dispute_stages as stages
from app.services.context import Ctx
from app.services.dispute_outcomes import Case, Plan

# Only an admin's finding can remove or keep a review or take someone out of a team, and "claim
# rejected" is what withdrawing does.
ADMIN_ONLY = frozenset({O.REMOVE_REVIEW, O.KEEP_REVIEW, O.CLAIM_REJECTED, O.HANDOVER})
SETTLED_REASON = "A settlement both sides accepted in a dispute."


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def offerable(state: CaseState) -> list[O]:
    return [o for o in outcomes(state) if o not in ADMIN_ONLY]


async def _settings(db: AsyncSession) -> PlatformSettingsValues:
    from app.services import platform_settings  # noqa: PLC0415

    _version, values = await platform_settings.get_active(db)
    return values


def _side(ctx: Ctx, d: Dispute) -> str:
    side = stages.side_of(d, ctx.uid)
    if side is None:
        raise NotFoundError
    authorize(ctx.principal, "dispute.statement", DisputeSide(side))
    return side


def _negotiating(d: Dispute) -> None:
    if d.status is not S.NEGOTIATION:
        raise stages.refuse(d, "Offers are made while the case is in direct resolution.")


def _act(ctx: Ctx, settings: PlatformSettingsValues) -> engine.Act:
    return engine.Act(ctx.uid, ctx.now, SETTLED_REASON, settings, settled=True)


async def _check_shares(db: AsyncSession, case: Case, order: OutcomeIn) -> None:
    """D413: the two may move shares between themselves; nobody else's share falls."""
    if case.d.category is not C.PAYMENT_SPLIT or case.split is None or not order.shares:
        return
    ours = {
        str(i)
        for i in await db.scalars(
            select(TeamMember.id).where(
                TeamMember.id.in_(case.split.members),
                TeamMember.developer_id.in_(stages.parties(case.d)),
            )
        )
    }
    given = {str(s.member_id): s.share_bp for s in order.shares}
    lowered = [k for k, bp in case.split.shares.items() if k not in ours and given.get(k, 0) < bp]
    if lowered:
        message = "Only your two shares can go down; the others didn't agree to this."
        raise DomainError(message, code=ErrorCode.VALIDATION_ERROR, fields={"shares": message})


async def _checked(db: AsyncSession, case: Case, order: OutcomeIn) -> None:
    if O(order.kind) in ADMIN_ONLY:
        message = "Only an admin's decision can have this result."
        raise DomainError(message, code=ErrorCode.VALIDATION_ERROR, fields={"kind": message})
    await _check_shares(db, case, order)


def for_reader(out: PreviewOut, uid: uuid.UUID) -> PreviewOut:
    """A person sees their own part and the totals, not another member's pay (D220)."""
    mine = [p for p in out.postings if p.account != "MEMBER" or p.user_id == uid]
    rest = sum(p.amount_paisa for p in out.postings if p not in mine)
    if rest:
        mine.append(Posting(account="MEMBER", user_id=None, name="The team's members",
                            amount_paisa=rest))  # fmt: skip
    return out.model_copy(update={"postings": mine})


async def preview(ctx: Ctx, dispute_id: uuid.UUID, order: OutcomeIn) -> PreviewOut:
    """`POST /disputes/{id}/offers/preview`: what accepting it would do. Changes nothing."""
    authorize(ctx.principal, "dispute.statement")
    async with _system() as db:
        case = await engine.load(db, dispute_id, lock=True)
        _side(ctx, case.d)
        _negotiating(case.d)
        await _checked(db, case, order)
        out, _record = await engine.preview(db, dispute_id, order, _act(ctx, await _settings(db)))
        await db.rollback()
    return for_reader(out, ctx.uid)


async def make(ctx: Ctx, dispute_id: uuid.UUID, body: OfferIn) -> uuid.UUID:
    """`POST /disputes/{id}/offers`."""
    authorize(ctx.principal, "dispute.statement")
    async with _system() as db:
        case = await engine.load(db, dispute_id, lock=True)
        side = _side(ctx, case.d)
        _negotiating(case.d)
        await _checked(db, case, body.outcome)
        out, record = await engine.preview(
            db, dispute_id, body.outcome, _act(ctx, await _settings(db))
        )
        if not hmac.compare_digest(body.preview_hash, out.preview_hash):
            raise DomainError(code=ErrorCode.PREVIEW_STALE)
        d = await stages.load(db, dispute_id, lock=True)
        message = body.message.strip()
        offer = SettlementOffer(
            dispute_id=d.id, offered_by=ctx.uid, outcome=record, preview_hash=out.preview_hash,
            message=message, created_at=ctx.now,
            sha256=sha256_hex({"dispute_id": str(d.id), "offered_by": str(ctx.uid),
                               "outcome": record, "message": message}),
        )  # fmt: skip
        db.add(offer)
        try:
            await db.flush()
        except IntegrityError as exc:  # the unique index: one open offer per case
            raise DomainError("Answer or withdraw the open offer first.",
                              code=ErrorCode.INVALID_STATE) from exc  # fmt: skip
        await _record(db, ctx, offer, "offered", {"side": side, "outcome": body.outcome.kind})
        title = await stages.project_title(db, d)
        await stages.tell(
            db, d, N.SETTLEMENT_OFFERED, title=f"An offer to settle the dispute on “{title}”",
            body="Open the case to see exactly what it does, then accept or decline it.",
            now=ctx.now, to=[u for u in stages.parties(d) if u != ctx.uid],
        )  # fmt: skip
        await db.commit()
        return offer.id


async def _record(
    db: AsyncSession, ctx: Ctx, offer: SettlementOffer, what: str, after: dict[str, Any]
) -> None:
    await write_audit(
        db, action=f"dispute.settlement_{what}", entity_type="dispute", entity_id=offer.dispute_id,
        actor_id=ctx.uid, actor_role=ctx.principal.role,
        after={"offer_id": str(offer.id), "sha256": offer.sha256, **after},
    )  # fmt: skip


async def _open_offer(
    db: AsyncSession, ctx: Ctx, offer_id: uuid.UUID, *, own: bool
) -> tuple[Case, SettlementOffer]:
    """The offer and its case, locked; `own`: only its author, else only the other side."""
    dispute_id = await db.scalar(
        select(SettlementOffer.dispute_id).where(SettlementOffer.id == offer_id)
    )
    if dispute_id is None:
        raise NotFoundError
    case = await engine.load(db, dispute_id, lock=True)
    _side(ctx, case.d)
    offer = await db.scalar(
        select(SettlementOffer).where(SettlementOffer.id == offer_id).with_for_update()
    )
    if offer is None:
        raise NotFoundError
    if offer.status != OfferStatus.OPEN.value:
        raise InvalidStateTransition(offer.status, [], "This offer was already answered.")
    _negotiating(case.d)
    if (offer.offered_by == ctx.uid) != own:
        message = "Only its author withdraws an offer." if own else "The other side answers it."
        raise InvalidStateTransition(offer.status, [], message)
    return case, offer


async def _case_of(db: AsyncSession, ctx: Ctx, offer_id: uuid.UUID) -> uuid.UUID:
    """The case of an offer, for its parties; 404 for anyone else."""
    d = await db.scalar(
        select(Dispute).join(SettlementOffer, SettlementOffer.dispute_id == Dispute.id)
        .where(SettlementOffer.id == offer_id)
    )  # fmt: skip
    if d is None:
        raise NotFoundError
    _side(ctx, d)
    return d.id


async def _answer(
    ctx: Ctx, offer_id: uuid.UUID, to: OfferStatus, key: str | None, *, own: bool
) -> uuid.UUID:
    authorize(ctx.principal, "dispute.statement")
    async with _system() as db:
        case_id = await _case_of(db, ctx, offer_id)
        if not await stages.first_time(db, ctx, key, f"/offers/{offer_id}/{to.value}"):
            return case_id
        case, offer = await _open_offer(db, ctx, offer_id, own=own)
        offer.status, offer.responded_at = to.value, ctx.now
        await db.flush()
        await _record(db, ctx, offer, to.value.lower(), {})
        if to is OfferStatus.DECLINED:
            title = await stages.project_title(db, case.d)
            await stages.tell(
                db, case.d, N.SETTLEMENT_DECLINED, title="Your settlement offer was declined",
                body=f"The dispute on “{title}” goes on. You can make another offer, or ask for a "
                     "formal case.", now=ctx.now, to=[offer.offered_by], email=False,
            )  # fmt: skip
        await stages.finished(db, ctx, key)
        await db.commit()
    return case_id


async def decline(ctx: Ctx, offer_id: uuid.UUID, key: str | None = None) -> uuid.UUID:
    return await _answer(ctx, offer_id, OfferStatus.DECLINED, key, own=False)


async def take_back(ctx: Ctx, offer_id: uuid.UUID, key: str | None = None) -> uuid.UUID:
    return await _answer(ctx, offer_id, OfferStatus.WITHDRAWN, key, own=True)


async def accept(ctx: Ctx, offer_id: uuid.UUID, key: str | None = None) -> uuid.UUID:
    """`POST /offers/{id}/accept`: the result, the offer and the end of the case together. A
    second click finds the offer answered and changes nothing."""
    authorize(ctx.principal, "dispute.statement")
    async with _system() as db:
        case_id = await _case_of(db, ctx, offer_id)
        if not await stages.first_time(db, ctx, key, f"/offers/{offer_id}/ACCEPTED"):
            return case_id
        case, offer = await _open_offer(db, ctx, offer_id, own=False)
        d, settings = case.d, await _settings(db)
        order = engine.order_of(offer.outcome)
        await _checked(db, case, order)
        plan = await engine.run(db, case, order, _act(ctx, settings))
        if not hmac.compare_digest(
            offer.preview_hash, engine.preview_out(order, plan).preview_hash
        ):
            raise DomainError(code=ErrorCode.PREVIEW_STALE)
        offer.status, offer.responded_at = OfferStatus.ACCEPTED.value, ctx.now
        await _record(db, ctx, offer, "accepted", {
            "offered_by": str(offer.offered_by), "released_paisa": plan.released,
            "refund_paisa": plan.refund})  # fmt: skip
        # Together with the state, in one write: a settled case has its result, and only then.
        d.outcome, d.resolved_at = engine.record_of(order, plan), ctx.now
        await stages.enter(db, d, S.SETTLED, now=ctx.now, settings=settings, cause="SETTLEMENT",
                           actor=(ctx.uid, ctx.principal.role))  # fmt: skip
        title = await stages.project_title(db, d)
        await stages.tell(
            db, d, N.SETTLEMENT_ACCEPTED, title=f"The dispute on “{title}” is settled",
            body="Both sides accepted the offer, and it was carried out.", now=ctx.now,
        )  # fmt: skip
        await stages.finished(db, ctx, key)
        await db.commit()
    await after_commit(d.project_id, plan, ctx.now)
    return d.id


async def after_commit(project_id: uuid.UUID, plan: Plan, now: datetime) -> None:
    """What follows a carried-out result once it stands: the forecast, the client's payment
    records, a reputation update, the search for a replacement and the new cases' notices."""
    from app.services import repair, reviews  # noqa: PLC0415

    if plan.rerun_project is not None:
        reviews.after_completion(plan.rerun_project)
    if plan.repair is not None:
        repair.queue(plan.repair)
    for case_id in plan.new_cases:
        money_notify.queue_admin_notice(case_id)
    await monitoring.mark_dirty(project_id, now)
    client_trust.touch(project_id)
