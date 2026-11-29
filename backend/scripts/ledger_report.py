"""`make ledger-report [PROJECT=<id>]`: trace a project's money through the ledger (spec §17
Phase 10 "Manual check", until Phase 12's admin Payments page; D190).

For each project (or the one given) and each funded milestone: G, F and A as funded, each
member's payout with its case, the client's refund, the rewards from the bonus pool, the escrow
left; then the project's bonus pool (funded, rewards, returned, left) and the six-invariant check
over the whole ledger. Read-only, as the worker role (SYSTEM); prints names, never contact data.

    python scripts/ledger_report.py [--project <uuid>]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid

from sqlalchemy import select

from app.core.money import format_taka
from app.core.money_labels import ESCROW_LABELS, PAYOUT_CASE_LABELS
from app.db.context import DbContext
from app.db.session import open_session
from app.models.identity import User
from app.models.money import Escrow, Payout
from app.models.projects import Project
from app.services import escrow as escrow_svc
from app.services import ledger
from app.services import ledger_verify


def _line(label: str, paisa: int) -> str:
    return f"      {label:<26}{format_taka(paisa):>18}  ({paisa} paisa)"


async def report(project_id: uuid.UUID | None) -> int:
    async with open_session(DbContext.system(), job=True) as db:
        stmt = select(Project).where(
            Project.id.in_(select(Escrow.project_id).distinct())
        ).order_by(Project.title, Project.id)  # fmt: skip
        if project_id is not None:
            stmt = select(Project).where(Project.id == project_id)
        projects = list(await db.scalars(stmt))
        if not projects:
            print("ledger-report: no project with escrow found")
        for project in projects:
            money = await escrow_svc.project_money(db, project)
            budget = format_taka(project.budget_paisa)
            print(f"\n{project.title}  [{project.status.value}]  budget {budget}")
            for mm in money.milestones:
                esc = mm.escrow
                if esc is None or esc.funded_at is None:
                    print(f"  · {mm.milestone.name}: not funded")
                    continue
                print(f"  · {mm.milestone.name}: {ESCROW_LABELS[esc.status]}")
                print(_line("G (client paid)", esc.gross_paisa))
                print(_line("F (platform fee)", esc.fee_paisa))
                print(_line("A (held for the team)", esc.amount_paisa))
                payouts = list(
                    await db.scalars(
                        select(Payout).where(Payout.milestone_id == mm.milestone.id)
                        .order_by(Payout.member_id)
                    )
                )  # fmt: skip
                names = {
                    row[0]: row[1]
                    for row in (
                        await db.execute(
                            select(User.id, User.display_name).where(
                                User.id.in_([p.developer_id for p in payouts] or [uuid.uuid4()])
                            )
                        )
                    ).all()
                }
                paid = 0
                for p in payouts:
                    who = names.get(p.developer_id, "Developer")
                    share = f"{p.share_bp // 100}.{p.share_bp % 100:02d} %"  # integers only
                    print(_line(f"{who} ({share})", p.paid_paisa)
                          + f"  {PAYOUT_CASE_LABELS[p.payout_case]}")  # fmt: skip
                    if p.adjustment_paisa > 0:
                        print(_line(f"  reward to {who}", p.adjustment_paisa))
                    paid += p.paid_paisa
                if payouts:
                    print(_line("refund to the client", esc.amount_paisa - paid))
                left = await ledger.balance(db, ledger.escrow(mm.milestone.id))
                print(_line("escrow left", left))
            print("  Bonus pool")
            print(_line("funded", money.bonus_funded))
            print(_line("rewards", money.bonus_rewards))
            print(_line("returned", money.bonus_returned))
            print(_line("left", money.bonus_remaining))
        result = await ledger_verify.check(db)
    state = "PASS" if result.ok else f"FAIL ({len(result.mismatches)} problems)"
    print(f"\nledger.verify: {state}  {result.counts}")
    for miss in result.mismatches[:20]:
        print(f"  invariant {miss['invariant']}: {miss['entity_type']} {miss['entity_id']} "
              f"{miss['detail']}")  # fmt: skip
    return 0 if result.ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", type=uuid.UUID, default=None)
    args = parser.parse_args()
    return asyncio.run(report(args.project))


if __name__ == "__main__":
    sys.exit(main())
