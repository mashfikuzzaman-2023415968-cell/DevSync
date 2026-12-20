"""D268: a milestone REFUNDED by a dispute decision is a finished one everywhere "done" means
finished, so its successors start and the plan counts it as done."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.models.projects import MilestoneStatus
from app.services import escrow, payouts, repair, team

pytestmark = pytest.mark.unit


def _funded() -> object:
    return SimpleNamespace(id=uuid.uuid4(), status=MilestoneStatus.FUNDED)


@pytest.mark.parametrize(
    ("predecessors", "ready"),
    [
        ([MilestoneStatus.REFUNDED], True),
        ([MilestoneStatus.PAID, MilestoneStatus.REFUNDED], True),
        ([MilestoneStatus.APPROVED, MilestoneStatus.AUTO_APPROVED], True),
        ([MilestoneStatus.REFUNDED, MilestoneStatus.DISPUTED], False),
        ([MilestoneStatus.ACTIVE], False),
        ([MilestoneStatus.SUBMITTED], False),
        ([], True),
    ],
)
def test_fr_dis_3_a_refunded_predecessor_lets_the_successor_start(
    predecessors: list[MilestoneStatus], ready: bool
) -> None:
    m = _funded()
    assert escrow.is_ready(m, predecessors) is ready  # type: ignore[arg-type]
    assert escrow.may_activate(m, predecessors) is ready  # type: ignore[arg-type]


def test_fr_dis_3_every_done_set_counts_refunded_and_no_open_state() -> None:
    open_states = {
        MilestoneStatus.PLANNED, MilestoneStatus.FUNDED, MilestoneStatus.ACTIVE,
        MilestoneStatus.SUBMITTED, MilestoneStatus.CHANGES_REQUESTED, MilestoneStatus.DISPUTED,
    }  # fmt: skip
    for done in (escrow.PREDECESSOR_DONE, set(repair.DONE), set(team.DONE_MILESTONE)):
        assert MilestoneStatus.REFUNDED in done
        assert not open_states & set(done)
    assert {MilestoneStatus.PAID, MilestoneStatus.REFUNDED} == payouts.FINISHED_MILESTONES
