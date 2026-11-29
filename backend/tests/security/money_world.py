"""Helpers for the money flows over HTTP (Phase 10; D183, D184): deposit, read the start quote and
start a project with its funding, as a client's browser does. Every request sends its own
Idempotency-Key, as the UI does per intent."""

from __future__ import annotations

import uuid
from typing import Any

from tests.helpers import Api

BASE = "/api/v1"


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def deposit(api: Api, amount_paisa: int) -> Any:
    """Add money to the signed-in client's wallet (in chunks within the per-deposit bound)."""
    last: Any = None
    left = amount_paisa
    while left > 0:
        chunk = min(max(left, 10_000), 100_000_000)
        last = api.post(f"{BASE}/wallet/deposit", json={"amount_paisa": chunk}, headers=key())
        assert last.status_code == 201, last.text
        left -= chunk
    return last


def start_quote(api: Api, project_id: str) -> dict[str, Any]:
    r = api.get(f"{BASE}/projects/{project_id}/payments")
    assert r.status_code == 200, r.text
    quote = r.json()["start_quote"]
    assert quote is not None, "the start quote is shown while the project waits to start"
    return dict(quote)


def start(
    api: Api,
    project_id: str,
    *,
    bonus_pool: bool = False,
    fund_wallet: bool = True,
    headers: dict[str, str] | None = None,
) -> Any:
    """Start the project as its client: quote → (deposit) → start with the quoted total."""
    quote = start_quote(api, project_id)
    total = quote["total_with_pool_paisa" if bonus_pool else "total_without_pool_paisa"]
    if fund_wallet and total > 0:
        wallet = api.get(f"{BASE}/wallet").json()["balance_paisa"]
        if wallet < total:
            deposit(api, total - wallet)
    return api.post(
        f"{BASE}/projects/{project_id}/start",
        json={"expected_total_paisa": total, "bonus_pool": bonus_pool},
        headers={**key(), **(headers or {})},
    )


def start_early(api: Api, project_id: str) -> Any:
    """A start request sent before the team is ready (the state check answers first)."""
    return api.post(
        f"{BASE}/projects/{project_id}/start",
        json={"expected_total_paisa": 0, "bonus_pool": False},
        headers=key(),
    )
