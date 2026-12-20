"""A developer's earnings and a client's reviews waiting (spec §10.2 Money, §13.5 screen 17; D191,
D193).

- `earnings`: the wallet balance (available), an estimate of what funded milestones will pay
  (pending: the escrow amount A × your share by the agreed split, or the §9.13 suggestion while
  none is agreed — before any reward or reduction), this Asia/Dhaka month's payments and rewards,
  and your payment history with project and date filters (cursor: time, then id; D140).
- `earnings_csv`: the same history as formula-safe CSV (D191): one row per payment and one per
  reward, amounts as plain taka numbers with a Type column.
- `awaiting_approval`: a client's submitted milestones, soonest automatic approval first.

Your own payouts are read through your web session (RLS: `developer_id` is yours, so a former
member keeps their history); project and milestone names and the estimate are read as SYSTEM
after that.

Members' shares of an admin's dispute decision (`DISPUTE_PARTIAL`, D268) write no `payouts` row,
so they are read from the ledger as SYSTEM (your own entries only) and shown as "Dispute
decision" lines beside your payouts.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.algorithms import weeks
from app.core.authz import authorize
from app.core.clock import LATEST, utc_bound
from app.core.csv_safe import rows_to_csv
from app.core.errors import DomainError, ErrorCode
from app.core.money_labels import WALLET_LINE_LABELS
from app.core.money_types import EscrowStatus, LedgerKind, SplitStatus, SubmissionDecision
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.money import (
    Account,
    ContributionSplit,
    Dispute,
    Escrow,
    LedgerEntry,
    LedgerTransaction,
    MilestoneSubmission,
    Payout,
)
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.schemas.money import AwaitingApproval, AwaitingItem, EarningLine, Earnings
from app.services import ledger
from app.services import splits as splits_svc
from app.services.context import Ctx

CSV_MAX_ROWS = 5000
CSV_HEADER = ("Date", "Project", "Milestone", "Type", "Amount (BDT)")
BP = 10_000


@dataclass(frozen=True)
class Filters:
    project_id: uuid.UUID | None = None
    date_from: date | None = None  # Asia/Dhaka, inclusive
    date_to: date | None = None  # Asia/Dhaka, inclusive

    def check(self) -> None:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise DomainError(
                "The start date is after the end date.",
                code=ErrorCode.VALIDATION_ERROR,
                fields={"from": "After the end date"},
            )


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def _dhaka_start(day: date) -> datetime:
    """Midnight of `day` in Asia/Dhaka as a UTC bound (0001-01-01 starts in year 0 UTC: clamped)."""
    return utc_bound(datetime.combine(day, time(0), tzinfo=weeks.DHAKA))


def _dhaka_end(day: date) -> datetime:
    """The exclusive end of `day` in Asia/Dhaka: the next midnight (none after 9999-12-31)."""
    return LATEST if day == date.max else _dhaka_start(day + timedelta(days=1))


def _cursor(at: datetime, pid: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(json.dumps([at.isoformat(), str(pid)]).encode()).decode()


def _decode(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        at, pid = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(at), uuid.UUID(str(pid))
    except (ValueError, TypeError, binascii.Error) as exc:
        raise DomainError(
            "That page link is invalid.", code=ErrorCode.BAD_REQUEST, fields={"cursor": "Invalid"}
        ) from exc


@dataclass(frozen=True)
class DisputePayment:
    """Your share of an admin's dispute decision (one ledger entry, D268)."""

    id: uuid.UUID  # the ledger transaction
    project_id: uuid.UUID
    milestone_id: uuid.UUID
    paid_paisa: int
    at: datetime


async def dispute_payments(
    db: Any,
    uid: uuid.UUID,
    *,
    project_id: uuid.UUID | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    before: tuple[datetime, uuid.UUID] | None = None,
    limit: int | None = None,
) -> list[DisputePayment]:
    """Your `DISPUTE_PARTIAL` entries as a member (never the client's refund), newest first.
    Runs in the caller's SYSTEM session; only `uid`'s own entries are read."""
    q = (
        select(
            LedgerTransaction.id,
            Dispute.project_id,
            Dispute.milestone_id,
            LedgerEntry.amount_paisa,
            LedgerTransaction.at,
        )
        .select_from(LedgerEntry)
        .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
        .join(Account, Account.id == LedgerEntry.account_id)
        .join(Dispute, Dispute.id == LedgerTransaction.reference_id)
        .join(Project, Project.id == Dispute.project_id)
        .where(
            LedgerTransaction.kind == LedgerKind.DISPUTE_PARTIAL,
            LedgerTransaction.reference_type == "dispute",
            Account.owner_type == "USER",
            Account.owner_id == uid,
            Project.client_id != uid,
            Dispute.milestone_id.is_not(None),
            LedgerEntry.amount_paisa > 0,
        )
    )
    if project_id is not None:
        q = q.where(Dispute.project_id == project_id)
    if start is not None:
        q = q.where(LedgerTransaction.at >= start)
    if end is not None:
        q = q.where(LedgerTransaction.at < end)
    if before is not None:
        at, tid = before
        q = q.where(
            (LedgerTransaction.at < at)
            | ((LedgerTransaction.at == at) & (LedgerTransaction.id < tid))
        )
    q = q.order_by(LedgerTransaction.at.desc(), LedgerTransaction.id.desc())
    if limit is not None:
        q = q.limit(limit)
    return [
        DisputePayment(id=t, project_id=p, milestone_id=m, paid_paisa=int(a), at=at)
        for t, p, m, a, at in (await db.execute(q)).all()
    ]


def _reward(p: Payout) -> int:
    return max(p.adjustment_paisa, 0)


def _mine(ctx: Ctx, f: Filters) -> Any:
    q = select(Payout).where(Payout.developer_id == ctx.uid)
    if f.project_id is not None:
        q = q.where(Payout.project_id == f.project_id)
    if f.date_from is not None:
        q = q.where(Payout.created_at >= _dhaka_start(f.date_from))
    if f.date_to is not None:
        q = q.where(Payout.created_at < _dhaka_end(f.date_to))
    return q.order_by(Payout.created_at.desc(), Payout.id.desc())


async def _names(
    rows: list[Payout] | list[Payout | DisputePayment],
) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, str]]:
    """Project titles and milestone names for your own payouts (as SYSTEM: a former member keeps
    seeing what they were paid for)."""
    pids = {p.project_id for p in rows}
    mids = {p.milestone_id for p in rows}
    if not rows:
        return {}, {}
    async with _system() as db:
        projects = dict(
            (await db.execute(select(Project.id, Project.title).where(Project.id.in_(pids))))
            .tuples()
            .all()
        )
        milestones = dict(
            (await db.execute(select(Milestone.id, Milestone.name).where(Milestone.id.in_(mids))))
            .tuples()
            .all()
        )
    return projects, milestones  # fmt: skip


def _line(
    p: Payout | DisputePayment, projects: dict[uuid.UUID, str], milestones: dict[uuid.UUID, str]
) -> EarningLine:
    if isinstance(p, DisputePayment):
        return EarningLine(
            id=p.id,
            project_id=p.project_id,
            project_title=projects.get(p.project_id, "Project"),
            milestone_id=p.milestone_id,
            milestone_name=milestones.get(p.milestone_id, "Milestone"),
            case="DISPUTE",
            paid_paisa=p.paid_paisa,
            reward_paisa=0,
            total_paisa=p.paid_paisa,
            at=p.at,
        )
    return EarningLine(
        id=p.id,
        project_id=p.project_id,
        project_title=projects.get(p.project_id, "Project"),
        milestone_id=p.milestone_id,
        milestone_name=milestones.get(p.milestone_id, "Milestone"),
        case=p.payout_case.value,
        paid_paisa=p.paid_paisa,
        reward_paisa=_reward(p),
        total_paisa=p.paid_paisa + _reward(p),
        at=p.created_at,
    )


async def _pending_estimate(uid: uuid.UUID) -> int:
    """Σ over funded escrows on your active teams' unpaid milestones: floor(A × your share)."""
    total = 0
    async with _system() as db:
        rows = (
            await db.execute(
                select(TeamMember, Team)
                .join(Team, Team.id == TeamMember.team_id)
                .join(Project, Project.id == Team.project_id)
                .where(
                    TeamMember.developer_id == uid,
                    TeamMember.status == MemberStatus.ACTIVE,
                    Project.status == ProjectStatus.IN_PROGRESS,
                )
            )
        ).all()
        for member, team in rows:
            funded = (
                await db.execute(
                    select(Milestone, Escrow)
                    .join(Escrow, Escrow.milestone_id == Milestone.id)
                    .where(
                        Milestone.project_id == team.project_id,
                        Escrow.status == EscrowStatus.FUNDED,
                        Milestone.status != MilestoneStatus.PAID,
                    )
                    .order_by(Milestone.id)
                )
            ).all()
            for milestone, esc in funded:
                split = await db.scalar(
                    select(ContributionSplit).where(ContributionSplit.milestone_id == milestone.id)
                )
                if split is not None and split.status in (
                    SplitStatus.AGREED, SplitStatus.OVERRIDDEN, SplitStatus.DEFAULT_APPLIED,
                ):  # fmt: skip
                    shares = dict(split.shares)
                else:
                    _members, shares = await splits_svc.suggestion(db, team, milestone)
                bp = int(shares.get(str(member.id), 0))
                total += int(Decimal(esc.amount_paisa) * bp // BP)
    return total


async def earnings(ctx: Ctx, f: Filters, *, cursor: str | None = None, limit: int = 20) -> Earnings:
    """Your earnings (developers, D191)."""
    authorize(ctx.principal, "earnings.read")
    f.check()
    q = _mine(ctx, f)
    before = _decode(cursor) if cursor is not None else None
    if before is not None:
        at, pid = before
        q = q.where((Payout.created_at < at) | ((Payout.created_at == at) & (Payout.id < pid)))
    payouts = list(await ctx.db.scalars(q.limit(limit + 1)))
    month_start = _dhaka_start(weeks.dhaka_date(ctx.now).replace(day=1))
    month = list(
        await ctx.db.scalars(
            select(Payout).where(Payout.developer_id == ctx.uid, Payout.created_at >= month_start)
        )
    )
    async with _system() as db:
        available = await ledger.balance(db, ledger.user(ctx.uid))
        decided = await dispute_payments(
            db, ctx.uid, project_id=f.project_id, start=_start(f), end=_end(f), before=before,
            limit=limit + 1,
        )  # fmt: skip
        month_decided = await dispute_payments(db, ctx.uid, start=month_start)
    # One history, newest first, paged on (time, id) across payouts and dispute decisions.
    merged: list[Payout | DisputePayment] = sorted(
        [*payouts, *decided], key=lambda r: (_at(r), r.id), reverse=True
    )
    more = len(merged) > limit
    rows = merged[:limit]
    projects, milestones = await _names(rows)
    return Earnings(
        available_paisa=available,
        pending_paisa=await _pending_estimate(ctx.uid),
        month_paisa=sum(p.paid_paisa + _reward(p) for p in month)
        + sum(d.paid_paisa for d in month_decided),
        history=[_line(p, projects, milestones) for p in rows],
        next_cursor=_cursor(_at(rows[-1]), rows[-1].id) if more and rows else None,
    )


def _at(r: Payout | DisputePayment) -> datetime:
    return r.at if isinstance(r, DisputePayment) else r.created_at


def _start(f: Filters) -> datetime | None:
    return _dhaka_start(f.date_from) if f.date_from is not None else None


def _end(f: Filters) -> datetime | None:
    return _dhaka_end(f.date_to) if f.date_to is not None else None


def _taka(paisa: int) -> str:
    """A plain unsigned number of taka with two decimals ("12500.00"), for spreadsheets."""
    return f"{paisa // 100}.{paisa % 100:02d}"


async def earnings_csv(ctx: Ctx, f: Filters) -> Iterator[str]:
    """Your payment history as CSV (D191): formula-safe text, at most 5,000 payouts."""
    authorize(ctx.principal, "earnings.read")
    f.check()
    payouts = list(await ctx.db.scalars(_mine(ctx, f).limit(CSV_MAX_ROWS)))
    async with _system() as db:
        decided = await dispute_payments(
            db, ctx.uid, project_id=f.project_id, start=_start(f), end=_end(f), limit=CSV_MAX_ROWS
        )
    rows: list[Payout | DisputePayment] = sorted(
        [*payouts, *decided], key=lambda r: (_at(r), r.id), reverse=True
    )[:CSV_MAX_ROWS]
    projects, milestones = await _names(rows)
    lines: list[tuple[str, ...]] = []
    for p in rows:
        day = weeks.dhaka_date(_at(p)).isoformat()
        project = projects.get(p.project_id, "Project")
        milestone = milestones.get(p.milestone_id, "Milestone")
        if isinstance(p, DisputePayment):
            label = WALLET_LINE_LABELS[LedgerKind.DISPUTE_PARTIAL]
            lines.append((day, project, milestone, label, _taka(p.paid_paisa)))
            continue
        lines.append((day, project, milestone, "Payment", _taka(p.paid_paisa)))
        if _reward(p):
            lines.append((day, project, milestone, "Reward", _taka(_reward(p))))
    return rows_to_csv(CSV_HEADER, lines)


async def awaiting_approval(ctx: Ctx) -> AwaitingApproval:
    """A client's milestones in review, soonest automatic approval first (D193)."""
    authorize(ctx.principal, "milestone.review")
    async with _system() as db:
        found = (
            await db.execute(
                select(MilestoneSubmission, Project.title, Milestone.name)
                .join(Project, Project.id == MilestoneSubmission.project_id)
                .join(Milestone, Milestone.id == MilestoneSubmission.milestone_id)
                .where(
                    Project.client_id == ctx.uid,
                    Project.status == ProjectStatus.IN_PROGRESS,
                    MilestoneSubmission.decision == SubmissionDecision.PENDING,
                    MilestoneSubmission.auto_approve_at.is_not(None),
                )
                .order_by(MilestoneSubmission.auto_approve_at, MilestoneSubmission.id)
                .limit(50)
            )
        ).all()
        items = [
            AwaitingItem(
                project_id=sub.project_id,
                project_title=title,
                milestone_id=sub.milestone_id,
                milestone_name=name,
                round=sub.round,
                auto_approve_at=sub.auto_approve_at,
            )
            for sub, title, name in found
            if sub.auto_approve_at is not None
        ]
    return AwaitingApproval(items=items, server_time=ctx.now)
