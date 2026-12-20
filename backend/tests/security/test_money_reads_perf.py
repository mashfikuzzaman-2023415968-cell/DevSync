"""Money reads at a fixed cost (spec §15.1 "no N+1", §17 Phase 10 perf).

The payments overview, a developer's earnings and a wallet's entries each answer in under 2 s,
and their number of SQL statements doesn't grow with the data: more payouts on the project, more
payments in the history, more wallet entries — the same count (both engines are counted: the
caller's web session and the SYSTEM reads).

Modules driven: `app/services/payments.py`, `app/services/earnings.py`, `app/services/wallet.py`.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from tests.helpers import Api
from tests.security.formation_world import BASE
from tests.security.money_world import deposit, key
from tests.security.test_funding_api import fund, payments, ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import approve, live, submit  # noqa: F401
from tests.security.test_team_api import as_dev

pytestmark = [pytest.mark.perf, pytest.mark.api]

BUDGET_S = 2.0


@contextmanager
def counting() -> Iterator[dict[str, int]]:
    seen = {"queries": 0}

    def count(*_args: object) -> None:
        seen["queries"] += 1

    # Every engine: a test client's app has its own pooled engines (D307).
    event.listen(Engine, "before_cursor_execute", count)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", count)


def _measure(api: Api, path: str) -> tuple[int, float]:
    with counting() as seen:
        start = time.perf_counter()
        r = api.get(f"{BASE}{path}")
        elapsed = time.perf_counter() - start
    assert r.status_code == 200, (path, r.text)
    assert seen["queries"] > 0, path  # the listener saw the request's statements
    return seen["queries"], elapsed


def test_payments_earnings_and_wallet_reads_have_a_fixed_cost(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
) -> None:
    pid, design, build = live["pid"], live["design"], live["build"]
    # One paid milestone.
    first = submit(api2, design["milestone_id"]).json()
    assert approve(api, first["id"], 5).status_code == 200
    pay_one, t1 = _measure(api, f"/projects/{pid}/payments")
    earn_one, t2 = _measure(api2, "/me/earnings")
    # A second paid milestone: more payouts and history rows.
    deposit(api, build["gross_paisa"])
    gross = next(m for m in payments(api, pid)["milestones"]
                 if m["milestone_id"] == build["milestone_id"])["gross_paisa"]  # fmt: skip
    assert fund(api, build["milestone_id"], gross).status_code == 200
    second = submit(api2, build["milestone_id"]).json()
    assert approve(api, second["id"], 4).status_code == 200
    pay_two, t3 = _measure(api, f"/projects/{pid}/payments")
    earn_two, t4 = _measure(api2, "/me/earnings")
    # Never more statements with more data (a warm settings cache can make the second read one
    # statement cheaper).
    assert pay_two <= pay_one, f"payments: {pay_one} → {pay_two} statements"
    assert earn_two <= earn_one, f"earnings: {earn_one} → {earn_two} statements"
    # Wallet entries: ten more deposits, the same count.
    lines_before, t5 = _measure(api, "/wallet/transactions?limit=100")
    for _ in range(10):
        r = api.post(f"{BASE}/wallet/deposit", json={"amount_paisa": 10_000}, headers=key())
        assert r.status_code == 201, r.text
    lines_after, t6 = _measure(api, "/wallet/transactions?limit=100")
    assert lines_after <= lines_before, f"wallet: {lines_before} → {lines_after} statements"
    slowest = max(t1, t2, t3, t4, t5, t6)
    assert slowest < BUDGET_S, f"slowest money read {slowest:.2f} s"
    as_dev(api2, live["lead"])  # leaves the lead signed in, as the shared fixture expects
