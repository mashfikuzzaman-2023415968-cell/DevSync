"""`app/services/payouts.py`'s ledger functions with §9.12.1's exact paisa (D188, D189, D185):
the release retry (row 6), the bonus return after a reward (row 7), the partial dispute decision
(row 5) after unfreezing, the refund of an un-started escrow, and their refusals — nothing is
released or refunded from a frozen escrow; Phase 12 unfreezes first."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select

from app.core.config import Environment
from app.core.errors import InvalidStateTransition
from app.core.money_types import EscrowStatus, LedgerKind
from app.models.money import Dispute, DisputeCategory, Escrow
from app.models.projects import Milestone, MilestoneStatus, Project
from app.services import ledger, payouts
from tests.helpers import stack_available
from tests.integration.test_ledger_db import (
    assert_ledger_invariants,
    balance_of,
    bonus,
    escrow,
    funded_world,
    system,
    user,
)

pytestmark = pytest.mark.integration
NOW = datetime(2026, 11, 29, 6, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


async def _escrow_row(w: dict[str, Any], status: EscrowStatus = EscrowStatus.FUNDED) -> None:
    """The escrow row for §9.12.1's M2, as funding writes it (D206)."""
    async with system() as db:
        db.add(
            Escrow(
                project_id=w["pid"],
                milestone_id=w["m2"],
                gross_paisa=2_400_000,
                fee_paisa=120_000,
                amount_paisa=2_280_000,
                status=status,
                funded_at=NOW,
                frozen_reason="Dispute opened" if status is EscrowStatus.FROZEN else None,
            )
        )
        await db.commit()


async def _rows(db: Any, w: dict[str, Any]) -> tuple[Project, Milestone, Escrow]:
    project = await db.get(Project, w["pid"])
    milestone = await db.get(Milestone, w["m2"])
    esc = await db.scalar(select(Escrow).where(Escrow.milestone_id == w["m2"]).with_for_update())
    return project, milestone, esc


async def test_release_retry_is_idempotent() -> None:
    """Row 6: the same release key again → the original transaction, no new entries."""
    w = await funded_world()
    entries = [
        ledger.Entry(ledger.escrow(w["m2"]), -2_280_000),
        ledger.Entry(ledger.user(w["dev_a"]), 1_368_000),
        ledger.Entry(ledger.user(w["dev_b"]), 912_000),
    ]
    async with system() as db:
        first = await ledger.post(
            db,
            LedgerKind.RELEASE,
            reference_type="milestone",
            reference_id=w["m2"],
            key=ledger.release_key(w["m2"], 1),
            entries=entries,
            at=NOW,
        )
        await db.commit()
    async with system() as db:
        again = await ledger.post(
            db,
            LedgerKind.RELEASE,
            reference_type="milestone",
            reference_id=w["m2"],
            key=ledger.release_key(w["m2"], 1),
            entries=entries,
            at=NOW,
        )
        await db.commit()
    assert again == first
    assert await balance_of(user(w["dev_a"])) == 1_368_000
    assert await balance_of(escrow(w["m2"])) == 0
    await assert_ledger_invariants()


async def test_bonus_return_after_reward() -> None:
    """Row 7 after row 3: the reward (75,854) out of the pool, then 1,124,146 back to the client."""
    w = await funded_world()
    async with system() as db:
        await ledger.post(
            db,
            LedgerKind.REWARD,
            reference_type="milestone",
            reference_id=w["m2"],
            key=ledger.reward_key(w["m2"], w["member_a"]),
            entries=[
                ledger.Entry(ledger.bonus(w["pid"]), -75_854),
                ledger.Entry(ledger.user(w["dev_a"]), 75_854),
            ],
            at=NOW,
        )
        project = await db.get(Project, w["pid"])
        returned = await payouts.bonus_return(db, project, now=NOW, actor=None)
        assert await payouts.bonus_return(db, project, now=NOW, actor=None) == 0  # empty now
        await db.commit()
    assert returned == 1_124_146
    assert await balance_of(bonus(w["pid"])) == 0
    assert await balance_of(user(w["client"])) == 1_124_146
    await assert_ledger_invariants()


async def test_dispute_partial_after_unfreezing() -> None:
    """Row 5: an admin releases 60 % split 60/40 and refunds 40 %. A frozen escrow must be
    unfrozen first; nothing is released from FROZEN."""
    w = await funded_world()
    await _escrow_row(w, EscrowStatus.FROZEN)
    async with system() as db:
        dispute = Dispute(
            process_version=1,
            project_id=w["pid"],
            milestone_id=w["m2"],
            opened_by=w["dev_a"],
            respondent_id=w["client"],  # Phase 12 (D266): every case names its other side
            category=DisputeCategory.PAYMENT_SPLIT,
            claim="The split ignores my work.",
            requested_outcome="60/40 by hours",
        )
        db.add(dispute)
        await db.flush()
        project, milestone, esc = await _rows(db, w)
        shares = {str(w["member_a"]): 6000, str(w["member_b"]): 4000}
        with pytest.raises(InvalidStateTransition):
            await payouts.dispute_partial(
                db,
                project=project,
                milestone=milestone,
                escrow=esc,
                dispute_id=dispute.id,
                release_bp=6000,
                shares=shares,
                lead_member_id=str(w["member_a"]),
                now=NOW,
                actor=w["admin"],
            )
        await payouts.unfreeze(db, esc)
        paid, refund = await payouts.dispute_partial(
            db,
            project=project,
            milestone=milestone,
            escrow=esc,
            dispute_id=dispute.id,
            release_bp=6000,
            shares=shares,
            lead_member_id=str(w["member_a"]),
            now=NOW,
            actor=w["admin"],
        )
        assert esc.status is EscrowStatus.PARTIALLY_RELEASED
        await db.commit()
    assert paid == {str(w["member_a"]): 820_800, str(w["member_b"]): 547_200}
    assert refund == 912_000
    assert await balance_of(user(w["dev_a"])) == 820_800
    assert await balance_of(user(w["client"])) == 912_000
    assert await balance_of(escrow(w["m2"])) == 0
    await assert_ledger_invariants()


async def test_refund_of_an_unstarted_escrow_and_refusals() -> None:
    w = await funded_world(with_bonus=False)
    await _escrow_row(w)
    async with system() as db:
        project, milestone, esc = await _rows(db, w)
        milestone.status = MilestoneStatus.ACTIVE
        with pytest.raises(InvalidStateTransition, match="started"):
            await payouts.refund_unstarted(
                db, project=project, milestone=milestone, escrow=esc, now=NOW, actor=None
            )
        milestone.status = MilestoneStatus.FUNDED
        refunded = await payouts.refund_unstarted(
            db, project=project, milestone=milestone, escrow=esc, now=NOW, actor=None
        )
        assert (esc.status, milestone.status) == (EscrowStatus.REFUNDED, MilestoneStatus.REFUNDED)
        with pytest.raises(InvalidStateTransition):
            await payouts.refund_unstarted(
                db, project=project, milestone=milestone, escrow=esc, now=NOW, actor=None
            )
        with pytest.raises(InvalidStateTransition):
            await payouts.unfreeze(db, esc)
        await db.commit()
    assert refunded == 2_280_000
    assert await balance_of(user(w["client"])) == 2_280_000  # the fee (120,000) stays
    await assert_ledger_invariants()


def test_the_median_is_exact() -> None:
    """D211: an odd count → the middle price; an even count → the mean, possibly half a paisa."""
    assert payouts.median_paisa([]) is None
    assert payouts.median_paisa([3, 1, 2]) == 2
    assert payouts.median_paisa([1, 3]) == 2
    assert str(payouts.median_paisa([1, 2])) == "1.5"
