"""The payment timeline (§25.5.6, D390): what was agreed, funded, submitted, approved, released,
refunded, frozen and decided, in order, each with its ledger transaction where money moved.

Read-only, from the agreement versions, submissions, disputes and the append-only ledger; there is
no table of its own. The client and admins see every line. The lead sees the milestone lines
without rewards or what a payment policy took back (D220), plus their own payouts; another member
sees only their own payouts (D130).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money_types import LedgerKind, SubmissionDecision
from app.db.context import DbContext
from app.db.session import open_session
from app.models.agreements import ProjectAgreement
from app.models.money import (
    Account,
    Dispute,
    LedgerEntry,
    LedgerTransaction,
    MilestoneSubmission,
)
from app.models.projects import Milestone, Project
from app.schemas.payment_timeline import PaymentEvent, PaymentTimeline
from app.services import workspace as wsp
from app.services.context import Ctx
from app.services.workspace import WorkspaceRole

# The order of lines that share one moment: the money follows the decision that moved it.
_ORDER = (
    "AGREED", "FUNDED", "BONUS_FUNDED", "SUBMITTED", "CHANGES_REQUESTED", "APPROVED",
    "AUTO_APPROVED", "FROZEN", "DISPUTE_DECIDED", "RELEASED", "PAID_TO_YOU", "REWARD",
    "REFUNDED", "BONUS_RETURNED",
)  # fmt: skip


def _agreed(
    versions: Sequence[ProjectAgreement], names: dict[uuid.UUID, str]
) -> list[PaymentEvent]:
    """A milestone's amount when it was first agreed and every time it changed."""
    seen: dict[str, int] = {}
    out = []
    for v in versions:
        for m in v.terms["milestones"]:
            if seen.get(m["id"]) == m["gross_paisa"]:
                continue
            seen[m["id"]] = m["gross_paisa"]
            mid = uuid.UUID(m["id"])
            out.append(
                PaymentEvent(
                    at=v.created_at,
                    kind="AGREED",
                    milestone_id=mid,
                    milestone_name=names.get(mid, m["name"]),
                    amount_paisa=m["gross_paisa"],
                    agreement_version=v.version,
                )
            )
    return out


async def _work(
    db: AsyncSession, project_id: uuid.UUID, names: dict[uuid.UUID, str]
) -> list[PaymentEvent]:
    out = []
    for s in await db.scalars(
        select(MilestoneSubmission).where(MilestoneSubmission.project_id == project_id)
    ):
        name = names.get(s.milestone_id)
        out.append(
            PaymentEvent(at=s.submitted_at, kind="SUBMITTED", milestone_id=s.milestone_id,
                         milestone_name=name, round=s.round)
        )  # fmt: skip
        if s.decided_at is not None and s.decision is not SubmissionDecision.PENDING:
            kind = (
                "CHANGES_REQUESTED"
                if s.decision is SubmissionDecision.CHANGES
                else s.decision.value
            )
            if kind in _ORDER:
                out.append(
                    PaymentEvent(at=s.decided_at, kind=kind, milestone_id=s.milestone_id,
                                 milestone_name=name, round=s.round)
                )  # fmt: skip
    for d in await db.scalars(
        select(Dispute).where(Dispute.project_id == project_id, Dispute.milestone_id.is_not(None))
    ):
        mid = d.milestone_id
        name = names.get(mid) if mid is not None else None
        out.append(
            PaymentEvent(at=d.created_at, kind="FROZEN", milestone_id=mid, milestone_name=name,
                         dispute_id=d.id)
        )  # fmt: skip
        if d.resolved_at is not None:
            out.append(
                PaymentEvent(at=d.resolved_at, kind="DISPUTE_DECIDED", milestone_id=mid,
                             milestone_name=name, dispute_id=d.id)
            )  # fmt: skip
    return out


async def _postings(
    db: AsyncSession, project: Project, milestone_ids: Sequence[uuid.UUID]
) -> list[tuple[LedgerTransaction, uuid.UUID | None, list[tuple[Account, int]]]]:
    """The project's ledger transactions with their milestone and entries. A dispute's payment
    names the dispute, whose milestone is the one paid (D268)."""
    disputes = dict(
        (
            await db.execute(
                select(Dispute.id, Dispute.milestone_id).where(Dispute.project_id == project.id)
            )
        )
        .tuples()
        .all()
    )
    rows = await db.execute(
        select(LedgerTransaction, LedgerEntry.amount_paisa, Account)
        .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
        .join(Account, Account.id == LedgerEntry.account_id)
        .where(
            or_(
                (LedgerTransaction.reference_type == "milestone")
                & LedgerTransaction.reference_id.in_(list(milestone_ids)),
                (LedgerTransaction.reference_type == "project")
                & (LedgerTransaction.reference_id == project.id),
                (LedgerTransaction.reference_type == "dispute")
                & LedgerTransaction.reference_id.in_(list(disputes)),
            )
        )
        .order_by(LedgerTransaction.at, LedgerTransaction.id, LedgerEntry.id)
    )
    found: dict[uuid.UUID, tuple[LedgerTransaction, list[tuple[Account, int]]]] = {}
    for txn, amount, account in rows.tuples():
        found.setdefault(txn.id, (txn, []))[1].append((account, amount))
    out = []
    for txn, entries in found.values():
        milestone = txn.reference_id if txn.reference_type == "milestone" else None
        if txn.reference_type == "dispute" and txn.reference_id is not None:
            milestone = disputes.get(txn.reference_id)
        out.append((txn, milestone, entries))
    return out


def _money(
    txn: LedgerTransaction,
    entries: list[tuple[Account, int]],
    client: uuid.UUID,
) -> list[tuple[str, int]]:
    """What a posting means to the client: (kind, amount), positive amounts only."""
    to_client = sum(a for acc, a in entries if acc.owner_id == client)
    to_team = sum(
        a for acc, a in entries if acc.owner_type == "USER" and acc.owner_id != client and a > 0
    )
    found = {
        LedgerKind.ESCROW_FUND: [("FUNDED", -to_client)],
        LedgerKind.BONUS_FUND: [("BONUS_FUNDED", -to_client)],
        LedgerKind.BONUS_RETURN: [("BONUS_RETURNED", to_client)],
        LedgerKind.REWARD: [("REWARD", to_team)],
        LedgerKind.REFUND: [("REFUNDED", to_client)],
        LedgerKind.RELEASE: [("RELEASED", to_team), ("REFUNDED", to_client)],
        LedgerKind.DISPUTE_PARTIAL: [("RELEASED", to_team), ("REFUNDED", to_client)],
    }.get(txn.kind, [])
    return [(kind, amount) for kind, amount in found if amount > 0]


async def lines(
    db: AsyncSession, project: Project, *, role: WorkspaceRole, uid: uuid.UUID
) -> list[PaymentEvent]:
    """The timeline in a SYSTEM session, after the caller was admitted."""
    names = dict(
        (
            await db.execute(
                select(Milestone.id, Milestone.name).where(Milestone.project_id == project.id)
            )
        )
        .tuples()
        .all()
    )
    everything = role in (WorkspaceRole.CLIENT, WorkspaceRole.ADMIN)
    out: list[PaymentEvent] = []
    if everything or role is WorkspaceRole.LEAD:
        versions = list(
            await db.scalars(
                select(ProjectAgreement)
                .where(ProjectAgreement.project_id == project.id)
                .order_by(ProjectAgreement.version)
            )
        )
        out += _agreed(versions, names)
        out += await _work(db, project.id, names)
    for txn, mid, entries in await _postings(db, project, list(names)):
        name = names.get(mid) if mid is not None else None
        for kind, moved in _money(txn, entries, project.client_id):
            amount = moved
            if not everything:
                if role is not WorkspaceRole.LEAD or kind in ("REWARD", "BONUS_RETURNED"):
                    continue
                if txn.kind is LedgerKind.RELEASE:
                    # Never how a policy divided it: the milestone's whole amount left escrow.
                    if kind == "REFUNDED":
                        continue
                    amount = -sum(a for acc, a in entries if acc.owner_type == "ESCROW")
            out.append(
                PaymentEvent(at=txn.at, kind=kind, milestone_id=mid, milestone_name=name,
                             amount_paisa=amount, transaction_ref=txn.id)
            )  # fmt: skip
        if not everything:
            mine = sum(a for acc, a in entries if acc.owner_type == "USER" and acc.owner_id == uid)
            if mine > 0:
                out.append(
                    PaymentEvent(at=txn.at, kind="PAID_TO_YOU", milestone_id=mid,
                                 milestone_name=name, amount_paisa=mine, transaction_ref=txn.id)
                )  # fmt: skip
    # The agreed amounts keep the plan's order (the sort is stable).
    out.sort(
        key=lambda e: (
            (e.at, _ORDER.index(e.kind))
            + (("", "") if e.kind == "AGREED" else (e.milestone_name or "", str(e.milestone_id)))
        )
    )
    return out


async def timeline(ctx: Ctx, project_id: uuid.UUID) -> PaymentTimeline:
    ws = await wsp.load(ctx, project_id, admin_read=True)
    async with open_session(DbContext.system(), job=True) as db:
        return PaymentTimeline(items=await lines(db, ws.project, role=ws.role, uid=ctx.uid))
