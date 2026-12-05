"""Reputation tools and payments through the admin API (spec §9.1, §9.12.1, §13.5 screens 50
and 51; D92, D190, D279).

Covered: 404 for everyone else; a developer's breakdown names the paper's terms with their
equations; a client is not a developer (404); recalculating needs a step-up, creates the `jobs`
row first (QUEUED, requested by the admin), runs through the worker's function into that same
row, and a second "everyone" while one is queued is 409; the totals by account type sum to zero
(a balanced ledger); the ledger search finds a client's deposit, its detail balances and names
the wallet; the wallet view matches the client's own; the latest check and "Run now".

Modules driven: `app/services/admin_reputation.py`, `app/services/admin_payments.py`,
`app/schemas/admin_reputation.py`, `app/schemas/admin_payments.py`,
`app/api/v1/admin_money.py`, `app/jobs/reputation_jobs.py`, `app/jobs/runs.py`.
"""

from __future__ import annotations

import uuid

import pytest

from app.core import task_queue
from app.jobs import reputation_jobs
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.money_world import deposit
from tests.security.test_disputes_api import _step_up

pytestmark = [pytest.mark.security, pytest.mark.api]


def test_reputation_breakdown_and_recalculation_jobs(
    api: Api, api2: Api, migration_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    dev = api.sign_in_as("DEVELOPER")
    client = api.seed("CLIENT")
    assert api.get(f"{BASE}/admin/reputation/{dev.user_id}").status_code == 404

    admin = api2.sign_in_as("ADMIN")
    view = api2.get(f"{BASE}/admin/reputation/{dev.user_id}")
    assert view.status_code == 200, view.text
    terms = {t["symbol"]: t["equations"] for t in view.json()["terms"]}
    assert terms["β"] == "Eq. 5–9"
    assert terms["P"] == "Eq. 12"
    assert view.json()["log"] == []  # a newcomer has no changes yet
    assert api2.get(f"{BASE}/admin/reputation/{client.user_id}").status_code == 404
    assert api2.get(f"{BASE}/admin/reputation/{uuid.uuid4()}").status_code == 404

    queued: list[tuple[str, tuple[str, ...]]] = []
    monkeypatch.setattr(task_queue, "enqueue", lambda n, *a: queued.append((n, a)) or "j")
    url = f"{BASE}/admin/reputation/recalculate"
    r = api2.post(url, json={"user_id": dev.user_id})
    assert (r.status_code, _code(r)) == (403, "STEP_UP_REQUIRED")
    _step_up(api2, admin)
    assert api2.post(url, json={"user_id": "nobody"}).status_code == 422
    assert api2.post(url, json={"user_id": client.user_id}).status_code == 404
    one = api2.post(url, json={"user_id": dev.user_id})
    assert one.status_code == 202, one.text
    job_id = one.json()["job_id"]
    assert queued[-1] == ("reputation.recalculate_one", (job_id, dev.user_id))
    row = _sql(migration_url, "SELECT status::text, requested_by FROM jobs WHERE id = :j",
               j=job_id)[0]  # fmt: skip
    assert (row[0], str(row[1])) == ("QUEUED", admin.user_id)
    # The worker runs it into the same row.
    out = reputation_jobs.recalculate_one_job(job_id, dev.user_id)
    assert out["developer_id"] == dev.user_id
    status = _sql(migration_url, "SELECT status::text FROM jobs WHERE id = :j", j=job_id)[0][0]
    assert status == "SUCCEEDED"

    everyone = api2.post(url, json={})
    try:
        assert everyone.status_code == 202, everyone.text
        again = api2.post(url, json={})
        assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    finally:  # no worker runs here: close the queued row so later runs aren't blocked
        _sql(migration_url, "UPDATE jobs SET status = 'CANCELLED' WHERE id = :j",
             j=everyone.json()["job_id"])  # fmt: skip


def test_payments_totals_ledger_search_and_a_wallet(
    api: Api, api2: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = api.sign_in_as("CLIENT")
    assert deposit(api, 123_400).status_code in (200, 201)
    own = api.get(f"{BASE}/wallet").json()["balance_paisa"]
    assert api.get(f"{BASE}/admin/payments/summary").status_code == 404

    api2.sign_in_as("ADMIN")
    totals = api2.get(f"{BASE}/admin/payments/summary").json()
    assert sum(totals["balances"].values()) == 0  # every entry has its opposite
    assert {"USER", "ESCROW", "BONUS", "PLATFORM", "EXTERNAL"} <= set(totals["balances"])
    found = api2.get(f"{BASE}/admin/ledger/transactions",
                     params={"user_id": client.user_id, "kind": "DEPOSIT"}).json()  # fmt: skip
    assert [t["volume_paisa"] for t in found["items"]] == [123_400]
    detail = api2.get(f"{BASE}/admin/ledger/transactions/{found['items'][0]['id']}").json()
    assert detail["balanced"] is True
    assert any(e["label"].startswith("Wallet of") and e["amount_paisa"] == 123_400
               for e in detail["entries"])  # fmt: skip
    for bad in ({"kind": "FEE"}, {"user_id": "x"}, {"from": "2026-02-31"}):
        assert api2.get(f"{BASE}/admin/ledger/transactions", params=bad).status_code == 422
    assert api2.get(f"{BASE}/admin/ledger/transactions",
                    params={"cursor": "%%%"}).status_code == 400  # fmt: skip
    wallet = api2.get(f"{BASE}/admin/users/{client.user_id}/wallet").json()
    assert wallet["balance_paisa"] == own
    assert api2.get(f"{BASE}/admin/ledger/transactions/{uuid.uuid4()}").status_code == 404

    queued: list[str] = []
    monkeypatch.setattr(task_queue, "enqueue", lambda n, *a: queued.append(n) or "j")
    assert api2.get(f"{BASE}/admin/ledger/verify").status_code == 200
    run = api2.post(f"{BASE}/admin/ledger/verify")
    assert (run.status_code, run.json(), queued) == (202, {"queued": True}, ["ledger.verify"])
