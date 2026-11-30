"""The wallet over HTTP (spec §10.1, §10.2 Money, §16.4 "malicious client"; D181–D183, D202,
D207; FR-PAY-1).

Covered: a client adds simulated money and sees it as a wallet line; the deposit is audited and
posted in the client's own session; the `Idempotency-Key` replays the stored response and refuses
the same key with another body; a new key is a new deposit; the bounds ±1 paisa; floats, strings,
booleans, negatives, unknown fields and missing or malformed keys are 422; 20 deposits a day
(Asia/Dhaka), then 429 DEPOSIT_LIMIT; the wallet ceiling; developers have a wallet but can't
deposit (403); admins have none (404) and can't deposit (403); anonymous 401; entries are your
own only, newest first, paged; bad cursors and unknown parameters are 400.

Modules driven: `app/api/v1/wallet.py`, `app/services/wallet.py`, `app/services/ledger.py`,
`app/schemas/money.py`.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.services import wallet as wallet_svc
from tests.helpers import Api
from tests.security.formation_world import _code, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.workspace_world import audits

pytestmark = [pytest.mark.security, pytest.mark.api]

WALLET = "/api/v1/wallet"
DEPOSIT = "/api/v1/wallet/deposit"


def deposit(api: Api, amount: Any, *, key: str | None = None, **extra: Any) -> Any:
    headers = {"Idempotency-Key": key or str(uuid.uuid4())}
    return api.post(DEPOSIT, json={"amount_paisa": amount, **extra}, headers=headers)


def test_FR_PAY_1_a_client_adds_money_and_sees_it(api: Api, migration_url: str) -> None:  # noqa: N802
    client = api.sign_in_as("CLIENT")
    assert api.get(WALLET).json() == {"balance_paisa": 0, "can_deposit": True}
    r = deposit(api, 5_000_000)
    assert r.status_code == 201, r.text
    assert r.json() == {"balance_paisa": 5_000_000, "can_deposit": True}
    assert api.get(WALLET).json()["balance_paisa"] == 5_000_000
    lines = api.get(f"{WALLET}/transactions").json()
    assert lines["next_cursor"] is None
    [line] = lines["items"]
    assert (line["kind"], line["amount_paisa"], line["is_refund"]) == ("DEPOSIT", 5_000_000, False)
    assert line["project_id"] is None
    # Posted in the client's own session (D202) and audited.
    rows = _sql(
        migration_url,
        "SELECT id, created_by, note FROM ledger_transactions WHERE kind = 'DEPOSIT' "
        "AND reference_id = :u",
        u=client.user_id,
    )
    assert len(rows) == 1
    assert str(rows[0][1]) == client.user_id
    assert audits(migration_url, str(rows[0][0]), "wallet.deposit") == 1


def test_the_same_key_replays_and_another_body_is_a_conflict(api: Api) -> None:
    api.sign_in_as("CLIENT")
    key = str(uuid.uuid4())
    first = deposit(api, 1_000_000, key=key)
    again = deposit(api, 1_000_000, key=key)
    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json() == first.json()
    assert api.get(WALLET).json()["balance_paisa"] == 1_000_000
    other = deposit(api, 2_000_000, key=key)
    assert other.status_code == 409
    assert _code(other) == "IDEMPOTENCY_CONFLICT"
    fresh = deposit(api, 2_000_000)
    assert fresh.status_code == 201
    assert fresh.json()["balance_paisa"] == 3_000_000


@pytest.mark.parametrize(
    ("amount", "status"),
    [
        (9_999, 422),
        (10_000, 201),
        (100_000_000, 201),
        (100_000_001, 422),
        (0, 422),
        (-10_000, 422),
        (10_000.5, 422),
        (10_000.0, 422),
        ("10000", 422),
        (True, 422),
        (None, 422),
    ],
)
def test_deposit_bounds_and_types(api: Api, amount: Any, status: int) -> None:
    api.sign_in_as("CLIENT")
    r = deposit(api, amount)
    assert r.status_code == status, r.text
    expected = amount if status == 201 else 0
    assert api.get(WALLET).json()["balance_paisa"] == expected


def test_mass_assignment_and_bad_keys_are_refused(api: Api) -> None:
    api.sign_in_as("CLIENT")
    assert deposit(api, 10_000, balance_paisa=1).status_code == 422
    assert deposit(api, 10_000, owner_id=str(uuid.uuid4())).status_code == 422
    no_key = api.post(DEPOSIT, json={"amount_paisa": 10_000})
    assert no_key.status_code == 422
    bad_key = api.post(DEPOSIT, json={"amount_paisa": 10_000}, headers={"Idempotency-Key": "abc"})
    assert bad_key.status_code == 422
    assert api.get(WALLET).json()["balance_paisa"] == 0


def test_twenty_deposits_a_day_then_429(api: Api) -> None:
    api.sign_in_as("CLIENT")
    for i in range(20):
        if i % 10 == 0:
            api.get("/api/v1/__test__/ratelimits/reset")
        assert deposit(api, 10_000).status_code == 201
    r = deposit(api, 10_000)
    assert r.status_code == 429
    assert _code(r) == "DEPOSIT_LIMIT"
    assert r.json()["error"]["retry_after_seconds"] > 0
    assert api.get(WALLET).json()["balance_paisa"] == 200_000


def test_the_wallet_ceiling(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """D183's ceiling (2·10¹⁰ paisa) is also enforced by post_transaction() (test_ledger_db);
    here the service's own check, with a lowered constant so a test can reach it."""
    monkeypatch.setattr(wallet_svc, "WALLET_MAX_PAISA", 15_000)
    api.sign_in_as("CLIENT")
    assert deposit(api, 10_000).status_code == 201
    r = deposit(api, 10_000)
    assert r.status_code == 429
    assert _code(r) == "DEPOSIT_LIMIT"
    assert r.json()["error"]["room_paisa"] == 5_000


def test_who_has_a_wallet_and_who_may_deposit(api: Api) -> None:
    api.sign_in_as("DEVELOPER")
    assert api.get(WALLET).json() == {"balance_paisa": 0, "can_deposit": False}
    assert api.get(f"{WALLET}/transactions").json() == {"items": [], "next_cursor": None}
    r = deposit(api, 10_000)
    assert (r.status_code, _code(r)) == (403, "ROLE_NOT_ALLOWED")
    api.client.cookies.clear()
    api.sign_in_as("ADMIN")
    assert api.get(WALLET).status_code == 404
    assert api.get(f"{WALLET}/transactions").status_code == 404
    assert deposit(api, 10_000).status_code == 403
    api.client.cookies.clear()
    assert api.get(WALLET).status_code == 401
    assert deposit(api, 10_000).status_code in (401, 403)  # no session (CSRF may answer first)


def test_entries_are_your_own_newest_first_and_paged(api: Api) -> None:
    api.sign_in_as("CLIENT")
    amounts = [10_000, 20_000, 30_000]
    for amount in amounts:
        assert deposit(api, amount).status_code == 201
    page = api.get(f"{WALLET}/transactions", params={"limit": 2}).json()
    assert [i["amount_paisa"] for i in page["items"]] == [30_000, 20_000]
    assert page["next_cursor"]
    rest = api.get(f"{WALLET}/transactions", params={"cursor": page["next_cursor"]}).json()
    assert [i["amount_paisa"] for i in rest["items"]] == [10_000]
    assert rest["next_cursor"] is None
    # Another client sees none of them.
    api.client.cookies.clear()
    api.sign_in_as("CLIENT")
    assert api.get(f"{WALLET}/transactions").json()["items"] == []
    assert api.get(f"{WALLET}/transactions", params={"cursor": "not-a-cursor"}).status_code == 400
    assert api.get(f"{WALLET}/transactions", params={"sort": "amount"}).status_code == 400
    assert api.get(f"{WALLET}/transactions", params={"limit": 0}).status_code == 422


def test_postings_of_one_instant_keep_a_fixed_order_and_page_cleanly(
    api: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
) -> None:
    """D222: the start posts the bonus pool and the first escrow in one database transaction, so
    both lines carry the same `at`. They sort by ledger kind after time (newest first), the same
    on every read, and paging one line at a time neither skips nor repeats either of them."""
    every = api.get(f"{WALLET}/transactions", params={"limit": 100}).json()["items"]
    kinds = [i["kind"] for i in every]
    assert kinds[:2] == ["BONUS_FUND", "ESCROW_FUND"], kinds
    assert every[0]["at"] == every[1]["at"]  # the tie this test is about
    assert api.get(f"{WALLET}/transactions", params={"limit": 100}).json()["items"] == every
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(len(every) + 1):
        params: dict[str, Any] = {"limit": 1}
        if cursor:
            params["cursor"] = cursor
        page = api.get(f"{WALLET}/transactions", params=params).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == [i["id"] for i in every]
