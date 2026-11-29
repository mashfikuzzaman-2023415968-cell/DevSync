"""Role-shaped money privacy (spec §14.13 row 10; D130, D181, D192): after a release with a
reward, every response a member can fetch about the project — payments, the dashboard, the plan,
the split, the rounds, their earnings and their CSV, their wallet entries and their
notifications — is scanned for a teammate's reward, market value V and claimed cost c (sealed
bid prices). None of them may appear; the member's own figures do.

Modules driven: `app/services/payments.py`, `app/services/submissions.py`,
`app/services/earnings.py`, `app/services/money_notify.py`, `app/services/monitoring.py`.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import approve, live, other_member, submit  # noqa: F401
from tests.security.test_team_api import as_dev

pytestmark = [pytest.mark.security, pytest.mark.api]


def _secrets(url: str, milestone_id: str, developer_id: str) -> set[int]:
    """One member's private numbers on a milestone: their reward, V and c (paisa)."""
    rows = _sql(
        url,
        "SELECT adjustment_paisa, policy->>'V_i', policy->>'c_reward' FROM payouts "
        "WHERE milestone_id = :m AND developer_id = :d",
        m=milestone_id, d=developer_id,
    )  # fmt: skip
    out: set[int] = set()
    for reward, v, c in rows:
        out |= {int(reward)} if int(reward) > 0 else set()
        out |= {int(x) for x in (v, c) if x is not None}
    return {n for n in out if n >= 1000}  # tiny numbers would match unrelated digits


def _appears(number: int, text: str) -> bool:
    return re.search(rf"(?<![0-9.]){number}(?![0-9])", text) is not None


def test_a_member_never_sees_a_teammates_private_figures(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid, pid = live["design"]["milestone_id"], live["pid"]
    sub = submit(api2, mid).json()
    assert approve(api, sub["id"], 5).status_code == 200
    lead, other = live["lead"], other_member(live, migration_url)
    for viewer, teammate in ((other, lead), (lead, other)):
        hidden = _secrets(migration_url, mid, teammate.user_id)
        own = _secrets(migration_url, mid, viewer.user_id)
        as_dev(api2, viewer)
        seen = []
        for path in (
            f"/projects/{pid}/payments", f"/projects/{pid}/dashboard", f"/projects/{pid}/plan",
            f"/milestones/{mid}/split", f"/milestones/{mid}/submissions", "/me/earnings",
            "/me/earnings.csv", "/wallet/transactions", "/notifications?limit=100",
        ):  # fmt: skip
            r = api2.get(f"{BASE}{path}")
            assert r.status_code == 200, (path, r.text)
            seen.append((path, r.text))
        for path, text in seen:
            leaked = sorted(n for n in hidden - own if _appears(n, text))
            assert not leaked, f"{path} shows a teammate's private figure {leaked}"
        payments = next(t for p, t in seen if p.endswith("/payments"))
        assert any(_appears(n, payments) for n in own) or not own  # their own figures are there
