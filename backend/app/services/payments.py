"""The project's payments overview (spec §10.2 `GET /projects/{id}/payments`, §13.5 screens 26 and
37; D181, D191, D199).

Participants and admins read it; anyone else gets 404 (as for the workspace, D142). It is
role-shaped (the D130 pattern): the client and admins get `PaymentsForClient` (with the wallet,
and the start quote while the project waits to start), members `PaymentsForMember`. Every amount
and stage comes from `escrow.project_money`, the one function every money response reads (D199).
The flags (`can_fund`) come from the same guards the write routes use.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.core.money_types import EscrowStatus
from app.db.context import DbContext
from app.db.session import open_session
from app.models.money import Payout
from app.models.projects import Project, ProjectStatus
from app.schemas.money import (
    BonusPoolOut,
    MilestoneMoneyOut,
    PaymentsForClient,
    PaymentsForMember,
    PendingSubmissionOut,
    QuoteLine,
    StartQuote,
)
from app.services import escrow, submissions
from app.services import workspace as wsp
from app.services.context import Ctx
from app.services.workspace import WorkspaceRole


def _milestone_out(
    mm: escrow.MilestoneMoney, project: Project, role: WorkspaceRole
) -> MilestoneMoneyOut:
    """One milestone's money and the caller's flags (D199: the write paths' own conditions)."""
    esc = mm.escrow
    m = mm.milestone
    status = esc.status if esc else EscrowStatus.UNFUNDED
    funded = status is not EscrowStatus.UNFUNDED
    client = role is WorkspaceRole.CLIENT
    client_live = client and project.status == ProjectStatus.IN_PROGRESS
    can_fund = client_live and not funded and m.status in escrow.FUNDABLE
    pending = mm.pending_submission
    return MilestoneMoneyOut(
        milestone_id=mm.milestone.id,
        name=mm.milestone.name,
        position=mm.milestone.position,
        share_bp=mm.milestone.share_bp,
        status=mm.milestone.status.value,
        escrow_status=(esc.status if esc else EscrowStatus.UNFUNDED).value,
        payment_stage=mm.stage.value,
        waiting_for_funding=mm.waiting_for_funding,
        gross_paisa=esc.gross_paisa if funded and esc else mm.quote.gross,
        fee_paisa=esc.fee_paisa if funded and esc else mm.quote.fee,
        amount_paisa=esc.amount_paisa if funded and esc else mm.quote.amount,
        is_quote=not funded,
        funded_at=esc.funded_at if esc else None,
        released_at=esc.released_at if esc else None,
        frozen_reason=esc.frozen_reason if esc else None,
        revision_count=m.revision_count,
        revisions_included=m.revisions_included,
        change_order=m.change_order,
        submission=PendingSubmissionOut(
            id=pending.id,
            round=pending.round,
            submitted_at=pending.submitted_at,
            auto_approve_at=pending.auto_approve_at,
        )
        if pending is not None
        else None,
        can_fund=can_fund,
        can_submit=role is WorkspaceRole.LEAD
        and submissions.may_submit(project, m, status, pending is not None),
        can_review=client and submissions.may_review(project, m, pending is not None),
        can_request_changes=client
        and submissions.may_request_changes(project, m, pending is not None),
        can_open_dispute=client and submissions.may_dispute(project, m, status),
    )


async def overview(ctx: Ctx, project_id: uuid.UUID) -> PaymentsForClient | PaymentsForMember:
    """The project's money for the caller (participants and admins; 404 otherwise)."""
    ws = await wsp.load(ctx, project_id, admin_read=True)
    # Read as SYSTEM after `load` admitted the caller (members never read raw escrow entries).
    async with open_session(DbContext.system(), job=True) as db:
        project = await db.get(type(ws.project), ws.project.id)
        if project is None:  # pragma: no cover - load just found it
            raise RuntimeError("project vanished")
        money = await escrow.project_money(db, project)
        quote: StartQuote | None = None
        if ws.role is WorkspaceRole.CLIENT and project.status == ProjectStatus.TEAM_PENDING:
            q = await escrow.start_quote(db, project)
            quote = StartQuote(
                milestones=[
                    QuoteLine(
                        milestone_id=m.id,
                        name=m.name,
                        gross_paisa=a.gross,
                        fee_paisa=a.fee,
                        amount_paisa=a.amount,
                    )
                    for m, a in q.lines
                ],
                bonus_pool_paisa=q.bonus_pool_paisa,
                total_without_pool_paisa=q.total_without_pool,
                total_with_pool_paisa=q.total_with_pool,
                fee_bp=q.fee_bp,
            )
        # Built while the session is open: the rows expire when it closes.
        sees_all = ws.role in (WorkspaceRole.CLIENT, WorkspaceRole.ADMIN)
        rows = list(await db.scalars(select(Payout).where(Payout.project_id == project.id)))
        order = {mm.milestone.id: i for i, mm in enumerate(money.milestones)}
        rows.sort(key=lambda p: (order.get(p.milestone_id, 0), str(p.member_id)))
        if ws.role in (WorkspaceRole.CLIENT, WorkspaceRole.ADMIN):
            client_payouts = await submissions.payouts_for_client(db, rows)
            # People in a human order (name, then id for a tie), D140/D222: ids are random.
            client_payouts.sort(
                key=lambda p: (order.get(p.milestone_id, 0), p.name.casefold(), str(p.member_id))
            )
        else:
            member_payouts = await submissions.payouts_for_member(db, rows, ctx.uid)
            member_payouts.sort(
                key=lambda p: (order.get(p.milestone_id, 0), p.name.casefold(), str(p.member_id))
            )
        common = {
            "project_id": project.id,
            "project_status": project.status.value,
            "budget_paisa": project.budget_paisa,
            "fee_bp": money.fee_bp,
            "milestones": [_milestone_out(mm, project, ws.role) for mm in money.milestones],
            # D220: a member sees what was funded, never how much the rewards took.
            "bonus_pool": BonusPoolOut(
                funded_paisa=money.bonus_funded,
                rewards_paisa=money.bonus_rewards if sees_all else None,
                returned_paisa=money.bonus_returned if sees_all else None,
                remaining_paisa=money.bonus_remaining if sees_all else None,
            ),
            "server_time": ctx.now,
        }
    if ws.role in (WorkspaceRole.CLIENT, WorkspaceRole.ADMIN):
        return PaymentsForClient(
            **common,
            wallet_paisa=money.client_wallet_paisa if ws.role is WorkspaceRole.CLIENT else None,
            start_quote=quote,
            payouts=client_payouts,
        )
    return PaymentsForMember(**common, payouts=member_payouts)
