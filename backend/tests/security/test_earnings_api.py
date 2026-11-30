"""Earnings, its CSV and the client's reviews waiting (spec §10.2 Money, §13.5 screen 17; D191,
D193; FR-PAY-4).

Covered: before an approval a member's pending estimate is their suggested share of the funded
escrow and nothing is available; after it each member sees only their own payment (available,
this month, history), and a teammate's payout never appears; the CSV is an attachment, no-store,
one row per payment (and per reward), plain unsigned amounts; filters (project, dates, an empty
range, from after to, the first and last days a date can name), a bad cursor and unknown
parameters; clients and admins can't read earnings; a client's awaiting-approval list shows
their submitted milestone with its countdown, and nobody else's.

Modules driven: `app/services/earnings.py`, `app/api/v1/earnings.py`, `app/core/csv_safe.py`.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import approve, live, other_member, submit  # noqa: F401
from tests.security.test_team_api import as_dev

pytestmark = [pytest.mark.security, pytest.mark.api]


def _earnings(api: Api, **params: str) -> Any:
    return api.get(f"{BASE}/me/earnings", params=params)


def _paid(url: str, milestone_id: str) -> dict[str, tuple[str, int, int]]:
    rows = _sql(url, "SELECT developer_id, id, paid_paisa, adjustment_paisa FROM payouts "
                     "WHERE milestone_id = :m", m=milestone_id)  # fmt: skip
    return {str(r[0]): (str(r[1]), int(r[2]), max(int(r[3]), 0)) for r in rows}


def test_FR_PAY_4_each_member_sees_only_their_own_earnings(  # noqa: N802
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    design = live["design"]
    before = _earnings(api2)
    assert before.status_code == 200, before.text
    body = before.json()
    assert (body["available_paisa"], body["history"], body["pending_is_estimate"]) == (0, [], True)
    assert body["pending_paisa"] == design["amount_paisa"] * 5000 // 10_000  # equal suggestion
    sub = submit(api2, design["milestone_id"]).json()
    assert approve(api, sub["id"], 5).status_code == 200
    paid = _paid(migration_url, design["milestone_id"])
    other = other_member(live, migration_url)
    for user in (live["lead"], other):
        as_dev(api2, user)
        r = _earnings(api2)
        assert r.status_code == 200, r.text
        mine = r.json()
        payout_id, amount, reward = paid[user.user_id]
        assert [h["id"] for h in mine["history"]] == [payout_id]
        line = mine["history"][0]
        assert (line["paid_paisa"], line["reward_paisa"]) == (amount, reward)
        assert line["total_paisa"] == amount + reward
        assert (line["project_id"], line["milestone_id"]) == (live["pid"], design["milestone_id"])
        assert mine["available_paisa"] == amount + reward  # a fresh developer's wallet
        assert mine["month_paisa"] == amount + reward
        assert mine["pending_paisa"] == 0  # nothing else is funded
        theirs = {pid for dev, (pid, _a, _r) in paid.items() if dev != user.user_id}
        assert not theirs & {h["id"] for h in mine["history"]}
        assert r.headers["cache-control"] == "no-store"


def test_the_csv_and_the_filters(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    design = live["design"]
    sub = submit(api2, design["milestone_id"]).json()
    assert approve(api, sub["id"], 5).status_code == 200
    _payout, amount, reward = _paid(migration_url, design["milestone_id"])[live["lead"].user_id]
    r = api2.get(f"{BASE}/me/earnings.csv")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"].startswith("attachment;")
    assert r.headers["cache-control"] == "no-store"
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0] == ["Date", "Project", "Milestone", "Type", "Amount (BDT)"]
    assert rows[1][2:] == [design["name"], "Payment", f"{amount // 100}.{amount % 100:02d}"]
    assert len(rows) == (3 if reward else 2)
    if reward:
        assert rows[2][3:] == ["Reward", f"{reward // 100}.{reward % 100:02d}"]
    for row in rows[1:]:  # plain, unsigned numbers; text never starts a formula
        assert not row[4].startswith(("-", "+", "="))
        assert all(not cell.startswith(("=", "+", "-", "@")) for cell in row[1:4])
    # Filters: this project, a range that contains today, one that doesn't.
    today = datetime.now(ZoneInfo("Asia/Dhaka")).date().isoformat()
    assert len(_earnings(api2, project_id=live["pid"]).json()["history"]) == 1
    assert len(_earnings(api2, **{"from": today, "to": today}).json()["history"]) == 1
    assert _earnings(api2, **{"to": "2020-01-01"}).json()["history"] == []
    assert len(list(csv.reader(io.StringIO(
        api2.get(f"{BASE}/me/earnings.csv", params={"to": "2020-01-01"}).text)))) == 1  # fmt: skip
    # The widest days a date can name (D222): 0001-01-01 starts in year 0 UTC, 9999-12-31 has no
    # next midnight. Both are valid filters, answered like any other, never a 500.
    widest = _earnings(api2, **{"from": "0001-01-01", "to": "9999-12-31"})
    assert widest.status_code == 200, widest.text
    assert len(widest.json()["history"]) == 1
    assert _earnings(api2, **{"from": "9999-12-31"}).json()["history"] == []
    assert _earnings(api2, **{"to": "0001-01-01"}).json()["history"] == []
    widest_csv = api2.get(
        f"{BASE}/me/earnings.csv", params={"from": "0001-01-01", "to": "9999-12-31"}
    )
    assert widest_csv.status_code == 200, widest_csv.text
    backwards = _earnings(api2, **{"from": "2026-12-02", "to": "2026-12-01"})
    assert (backwards.status_code, _code(backwards)) == (422, "VALIDATION_ERROR")
    assert _earnings(api2, cursor="not-a-cursor").status_code == 400
    assert _earnings(api2, sort="amount").status_code == 400  # unknown parameter
    assert _earnings(api2, project_id="nope").status_code == 422
    assert api2.get(f"{BASE}/me/earnings.csv", params={"limit": "5"}).status_code == 400


def test_who_may_read_earnings_and_reviews(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
) -> None:
    assert _earnings(api).status_code == 403  # the client
    assert api.get(f"{BASE}/me/earnings.csv").status_code == 403
    assert api2.get(f"{BASE}/me/awaiting-approval").status_code == 403  # a developer
    sub = submit(api2, live["design"]["milestone_id"]).json()
    r = api.get(f"{BASE}/me/awaiting-approval")
    assert r.status_code == 200, r.text
    items = [i for i in r.json()["items"] if i["project_id"] == live["pid"]]
    assert [(i["milestone_id"], i["round"]) for i in items] == [(live["design"]["milestone_id"], 1)]
    assert (
        items[0]["auto_approve_at"].replace("Z", "+00:00")[:16]
        == sub["auto_approve_at"].replace("Z", "+00:00")[:16]
    )
    assert "server_time" in r.json()
    assert api.get(f"{BASE}/me/awaiting-approval", params={"x": "1"}).status_code == 400
    api.sign_in_as("CLIENT")  # another client sees none of it
    other = api.get(f"{BASE}/me/awaiting-approval").json()["items"]
    assert all(i["project_id"] != live["pid"] for i in other)
    api.sign_in_as("ADMIN")
    assert _earnings(api).status_code == 403
    assert api.get(f"{BASE}/me/awaiting-approval").status_code == 403
