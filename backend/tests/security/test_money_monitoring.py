"""Monitoring reads the money (spec §9.11, §10.2 Monitoring; D193, D199, D205).

Covered: the risk engine's money inputs are the escrow facts — released, committed (A while
funded), the client's wallet and the next unfunded milestone's G — and a pending submission's
hours to auto-approval; the client's dashboard donut shows the same numbers (one source of
truth) and members get no budget; within 2 days of the automatic approval the client-only
AUTO_APPROVAL_SOON risk opens; after the release `released` moves from committed to released.

Modules driven: `app/services/monitoring.py` (`load_input`, `budget_of`, the dashboard),
`app/services/escrow.py` (`project_money`).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.algorithms import risks as engine
from app.db.context import DbContext
from app.db.session import open_session
from app.models.projects import Project
from app.services import escrow as escrow_svc
from app.services import monitoring
from app.services import workspace as wsp
from tests.helpers import Api
from tests.security.formation_world import BASE, _job
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import approve, live, submit  # noqa: F401

pytestmark = [pytest.mark.security, pytest.mark.api]


async def _inputs(project_id: str, now: datetime) -> tuple[engine.ProjectIn, Any]:
    async with open_session(DbContext.system(), job=True) as db:
        project = await db.get(Project, uuid.UUID(project_id))
        assert project is not None
        team = await wsp.team_of(db, project.id)
        assert team is not None
        loaded = await monitoring.load_input(db, project, team, now)
        money = await escrow_svc.project_money(db, project)
        return loaded.data, (money.released_paisa, money.committed_paisa,
                             money.client_wallet_paisa, money.next_unfunded_gross)  # fmt: skip


def test_the_engine_and_the_dashboard_read_the_escrows(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
) -> None:
    design, build = live["design"], live["build"]
    now = datetime.now(UTC)
    data, facts = _job(_inputs(live["pid"], now))
    m = data.money
    assert (m.released_paisa, m.committed_paisa, m.wallet_paisa, m.next_milestone_paisa) == facts
    assert (m.released_paisa, m.committed_paisa) == (0, design["amount_paisa"])
    assert m.next_milestone_paisa == build["gross_paisa"]
    assert data.submitted == ()
    client = api.get(f"{BASE}/projects/{live['pid']}/dashboard")
    assert client.status_code == 200, client.text
    budget = client.json()["budget"]
    assert (budget["released_paisa"], budget["committed_paisa"]) == (0, design["amount_paisa"])
    assert budget["remaining_paisa"] == budget["budget_paisa"] - design["amount_paisa"]
    member = api2.get(f"{BASE}/projects/{live['pid']}/dashboard")
    assert member.status_code == 200
    assert "budget" not in member.json()

    sub = submit(api2, design["milestone_id"]).json()
    due = datetime.fromisoformat(sub["auto_approve_at"].replace("Z", "+00:00"))
    far, _ = _job(_inputs(live["pid"], due - timedelta(days=3)))
    assert [s.milestone_id for s in far.submitted] == [design["milestone_id"]]
    assert far.submitted[0].hours_to_auto_approval == pytest.approx(72, abs=0.01)
    assert not [r for r in engine.evaluate(far).risks if r.type == "AUTO_APPROVAL_SOON"]
    near, _ = _job(_inputs(live["pid"], due - timedelta(hours=47)))
    soon = [r for r in engine.evaluate(near).risks if r.type == "AUTO_APPROVAL_SOON"]
    assert [(r.entity_id, r.client_only) for r in soon] == [(design["milestone_id"], True)]

    assert approve(api, sub["id"], 5).status_code == 200
    after, facts = _job(_inputs(live["pid"], datetime.now(UTC)))
    assert after.money.committed_paisa == 0
    assert after.money.released_paisa == facts[0] > 0
    assert after.money.released_paisa <= design["amount_paisa"]
    assert after.submitted == ()
