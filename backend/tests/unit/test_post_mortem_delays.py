"""The post-mortem's delays from forecast snapshots (D151, D233): each day the forecast's impact
grew, by how much, and that day's causes — the "+2 days because Dashboard frontend finished late"
of §17's E2E. Module: `app.services.post_mortem.delays_from`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.models.workspace import ForecastSnapshot
from app.services.post_mortem import delays_from

pytestmark = pytest.mark.unit
DASH = str(uuid.uuid4())


def snap(day: int, impact: int, causes: list[dict[str, Any]] | None = None) -> ForecastSnapshot:
    return ForecastSnapshot(
        id=uuid.uuid4(), project_id=uuid.uuid4(), day=date(2026, 11, day), impact_days=impact,
        evaluated_at=datetime(2026, 11, day, tzinfo=UTC), forecast={"causes": causes or []},
    )  # fmt: skip


def test_the_plus_two_days_and_its_cause() -> None:
    cause = {"milestone_id": DASH, "name": "Dashboard frontend", "days_late": 2, "critical": True}
    delays = delays_from([snap(10, 0), snap(12, 2, [cause]), snap(11, 0), snap(13, 2, [cause])])
    assert len(delays) == 1
    d = delays[0]
    assert (d.day, d.added_days, d.total_days) == (date(2026, 11, 12), 2, 2)
    assert [(c.name, c.days_late) for c in d.causes] == [("Dashboard frontend", 2)]


def test_a_recovery_then_a_new_slip_counts_again_and_no_snapshots_is_empty() -> None:
    delays = delays_from([snap(1, 1), snap(2, 0), snap(3, 3)])
    assert [(d.added_days, d.total_days) for d in delays] == [(1, 1), (3, 3)]
    assert delays_from([]) == []
