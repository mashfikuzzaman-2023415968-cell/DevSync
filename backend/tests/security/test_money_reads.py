"""Money reads never write (spec §16.4 "GET never mutates"; D181, D191).

Every new GET — payments, a milestone's rounds and split, the wallet and its entries, earnings
and their CSV, reviews waiting, a dispute, the dashboard and the plan — is called as the client,
the lead and a member, and a checksum of every money table plus notifications, audit, outbox and
idempotency rows is the same before and after. The money responses (the CSV included) carry
`Cache-Control: no-store`.

Modules driven: `app/services/{payments,submissions,splits,wallet,earnings,disputes}.py`.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live, other_member, submit  # noqa: F401
from tests.security.test_team_api import as_dev

pytestmark = [pytest.mark.security, pytest.mark.api]

TABLES = (
    "accounts", "account_balances", "ledger_transactions", "ledger_entries", "escrows",
    "milestone_submissions", "contribution_splits", "payouts", "disputes", "platform_alerts",
    "notifications", "email_outbox", "audit_log", "idempotency_keys", "milestones", "projects",
)  # fmt: skip


def _checksum(url: str) -> dict[str, str]:
    out = {}
    for table in TABLES:
        row = _sql(url, f"SELECT count(*)::text || ':' || coalesce(md5(string_agg(t::text, '|' "  # noqa: S608 - fixed table names
                        f"ORDER BY t::text)), '') FROM {table} t")  # fmt: skip
        out[table] = str(row[0][0])
    return out


def test_money_reads_never_write(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    pid, mid = live["pid"], live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    dispute = api.post(
        f"{BASE}/__test__/disputes/old",
        json={"category": "MILESTONE_QUALITY", "milestone_id": mid,
              "claim": "The screens don't match the agreed designs.",
              "requested_outcome": "Rework"},
    )  # fmt: skip
    assert dispute.status_code == 201, dispute.text
    did = dispute.json()["id"]
    reads = [
        f"/projects/{pid}/payments", f"/projects/{pid}/dashboard", f"/projects/{pid}/plan",
        f"/milestones/{mid}/submissions", f"/milestones/{mid}/split", "/wallet",
        "/wallet/transactions", f"/disputes/{did}",
    ]  # fmt: skip

    def only_reads(caller: Api, paths: list[str]) -> None:
        # Checked around the GETs alone: signing in (as_dev) is audited, as it should be.
        before = _checksum(migration_url)
        for path in paths:
            r = caller.get(f"{BASE}{path}")
            assert r.status_code == 200, (path, r.text)
            assert r.headers["cache-control"] == "no-store", path
        after = _checksum(migration_url)
        changed = sorted(t for t in TABLES if before[t] != after[t])
        assert not changed, f"a GET wrote to {changed}"

    only_reads(api, [*reads, "/me/awaiting-approval"])
    for user in (live["lead"], other_member(live, migration_url)):
        as_dev(api2, user)
        only_reads(api2, [*reads, "/me/earnings", "/me/earnings.csv"])
