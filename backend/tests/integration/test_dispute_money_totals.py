"""D268's totals fix: a dispute decision's payments are counted (FR-DIS-3).

`payouts.dispute_partial` posts a `DISPUTE_PARTIAL` that references the dispute, not the
milestone, so `escrow.project_money` joins it through `disputes.milestone_id`. Members' own totals
(Earnings, the post-mortem) read their entries from the ledger because a decision writes no
`payouts` row. §9.12.1 row 5's paisa at 100 %, 60 % and 0 %."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select

from app.core.config import Environment
from app.core.money_types import EscrowStatus
from app.models.money import Dispute, DisputeCategory, Escrow
from app.models.projects import Milestone, Project
from app.services import escrow as escrow_svc
from app.services import payouts
from app.services.earnings import dispute_payments
from tests.helpers import stack_available
from tests.integration.test_ledger_db import (
    assert_ledger_invariants,
    balance_of,
    funded_world,
    system,
    user,
)

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 4, 6, tzinfo=UTC)
A = 2_280_000  # escrow of §9.12.1's M2
FUNDED = 2_400_000
FEE = 120_000


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


async def _decide(w: dict[str, Any], release_bp: int) -> Any:
    """Freeze M2's escrow as a dispute does, then unfreeze and decide (D268's order)."""
    async with system() as db:
        db.add(
            Escrow(
                project_id=w["pid"], milestone_id=w["m2"], gross_paisa=FUNDED, fee_paisa=FEE,
                amount_paisa=A, status=EscrowStatus.FROZEN, funded_at=NOW,
                frozen_reason="Dispute about the work",
            )
        )  # fmt: skip
        dispute = Dispute(
            process_version=1,
            project_id=w["pid"], milestone_id=w["m2"], opened_by=w["client"],
            respondent_id=w["dev_a"],
            category=DisputeCategory.MILESTONE_QUALITY, claim="The work is unfinished.",
            requested_outcome="A partial refund",
        )  # fmt: skip
        db.add(dispute)
        await db.flush()
        project = await db.get(Project, w["pid"])
        milestone = await db.get(Milestone, w["m2"])
        esc = await db.scalar(select(Escrow).where(Escrow.milestone_id == w["m2"]))
        await payouts.unfreeze(db, esc)
        await payouts.dispute_partial(
            db, project=project, milestone=milestone, escrow=esc, dispute_id=dispute.id,
            release_bp=release_bp, shares={str(w["member_a"]): 6000, str(w["member_b"]): 4000},
            lead_member_id=str(w["member_a"]), now=NOW, actor=w["admin"],
        )  # fmt: skip
        status = esc.status
        money = await escrow_svc.project_money(db, project)
        mine_a = await dispute_payments(db, w["dev_a"], project_id=w["pid"])
        mine_b = await dispute_payments(db, w["dev_b"], project_id=w["pid"])
        client = await dispute_payments(db, w["client"], project_id=w["pid"])
        await db.commit()
    return status, money, mine_a, mine_b, client


@pytest.mark.parametrize(
    ("release_bp", "status", "paid_a", "paid_b"),
    [
        (10_000, EscrowStatus.RELEASED, 1_368_000, 912_000),
        (6_000, EscrowStatus.PARTIALLY_RELEASED, 820_800, 547_200),
        (0, EscrowStatus.REFUNDED, 0, 0),
    ],
)
async def test_fr_dis_3_a_decision_is_counted_in_every_total(
    release_bp: int, status: EscrowStatus, paid_a: int, paid_b: int
) -> None:
    """Post-mortem identity funded = fees + paid + refunded; the client's refund is exactly the
    refunded part; each member's total includes their share; the client is never "paid"."""
    w = await funded_world(with_bonus=False)
    got_status, money, mine_a, mine_b, client = await _decide(w, release_bp)
    assert got_status is status
    paid = paid_a + paid_b
    refund = A - paid
    assert money.released_paisa == paid
    assert money.committed_paisa == 0
    # The post-mortem's "Refunded to you" (funded − fees − released − committed).
    assert FUNDED - FEE - money.released_paisa - money.committed_paisa == refund
    assert await balance_of(user(w["client"])) == refund
    assert [p.paid_paisa for p in mine_a] == ([paid_a] if paid_a else [])
    assert [p.paid_paisa for p in mine_b] == ([paid_b] if paid_b else [])
    assert all(p.milestone_id == w["m2"] for p in [*mine_a, *mine_b])
    assert client == []  # a refund to the client is not a member's payment
    await assert_ledger_invariants()
