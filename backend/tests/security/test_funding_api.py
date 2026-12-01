"""Funding and the start over HTTP (spec §8 Milestone and Escrow, §9.12.1 "Funding rule", §10.1;
D182, D184, D199, D206; FR-PAY-2).

Covered: the start quote (client only, while the project waits); "Start project" funds the first
milestones (G, F, A from the current budget) and, if asked, the bonus pool, then they activate;
a changed total is AMOUNT_CHANGED and a short wallet INSUFFICIENT_FUNDS (with the shortfall), with
nothing applied; the Idempotency-Key replays and conflicts; a fresh key after success is
INVALID_STATE; the client funds a later milestone (it activates only when its predecessors are
done: activation whichever comes last; "waiting for funding" before that); a legacy ACTIVE
unfunded milestone can be funded; a 0 % milestone is funded without a posting; a budget raise
after funding leaves funded amounts alone; members, other clients and admins can't fund; the
payments overview is role-shaped and hidden from outsiders.

Modules driven: `app/services/escrow.py`, `app/services/payments.py`, `app/api/v1/escrow.py`,
`app/services/team.py` (`start_project`, `milestone_may_activate`).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.money_world import deposit, key, start, start_quote
from tests.security.test_team_api import accept_all, as_dev, bidder_of, confirmed, team
from tests.security.workspace_world import audits

pytestmark = [pytest.mark.security, pytest.mark.api]


@pytest.fixture
def ready(api: Api, api2: Api, world: dict[str, Any]) -> dict[str, Any]:
    """The formation world with every place accepted and a lead chosen: ready to start."""
    run = confirmed(api, world)
    accept_all(api2, world, run)
    lead = team(api, world["pid"])["recommendation"]["member_id"]
    r = api.post(f"{BASE}/projects/{world['pid']}/team/lead", json={"member_id": lead})
    assert r.status_code == 200, r.text
    world["run"], world["lead_member"] = run, lead
    return world


def payments(api: Api, pid: str) -> dict[str, Any]:
    r = api.get(f"{BASE}/projects/{pid}/payments")
    assert r.status_code == 200, r.text
    return dict(r.json())


def by_name(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {m["name"]: m for m in view["milestones"]}


def budget_and_shares(url: str, pid: str) -> tuple[int, dict[str, int]]:
    rows = _sql(
        url,
        "SELECT p.budget_paisa, m.name, m.share_bp FROM projects p JOIN milestones m "
        "ON m.project_id = p.id WHERE p.id = :p",
        p=pid,
    )
    return int(rows[0][0]), {r[1]: int(r[2]) for r in rows}


def wallet(api: Api) -> int:
    return int(api.get(f"{BASE}/wallet").json()["balance_paisa"])


def fund(api: Api, milestone_id: str, gross: int, **kw: Any) -> Any:
    headers = kw.pop("headers", None) or key()
    return api.post(
        f"{BASE}/milestones/{milestone_id}/escrow/fund",
        json={"expected_gross_paisa": gross},
        headers=headers,
    )


# --------------------------------------------------------------------------- the start


def test_FR_PAY_2_the_start_funds_the_first_milestones(  # noqa: N802
    api: Api, ready: dict[str, Any], migration_url: str
) -> None:
    pid = ready["pid"]
    budget, shares = budget_and_shares(migration_url, pid)
    quote = start_quote(api, pid)
    [line] = quote["milestones"]  # Design has no predecessors; Build waits for it
    g = budget * shares[line["name"]] // 10_000
    f = g * 500 // 10_000
    assert (line["gross_paisa"], line["fee_paisa"], line["amount_paisa"]) == (g, f, g - f)
    assert quote["bonus_pool_paisa"] == budget * 1000 // 10_000
    assert quote["total_without_pool_paisa"] == g
    assert quote["total_with_pool_paisa"] == g + quote["bonus_pool_paisa"]
    deposit(api, g + 10_000)
    r = start(api, pid)
    assert r.status_code == 200, r.text
    assert wallet(api) == 10_000
    view = payments(api, pid)
    assert view["start_quote"] is None  # started
    ms = by_name(view)
    design = ms[line["name"]]
    assert (design["status"], design["escrow_status"], design["payment_stage"]) == (
        "ACTIVE", "FUNDED", "FUNDED",
    )  # fmt: skip
    assert (design["gross_paisa"], design["amount_paisa"], design["is_quote"]) == (g, g - f, False)
    other = next(m for n, m in ms.items() if n != line["name"])
    assert (other["status"], other["escrow_status"], other["is_quote"]) == (
        "PLANNED",
        "UNFUNDED",
        True,
    )
    assert other["can_fund"] is True
    assert view["bonus_pool"] == {
        "funded_paisa": 0, "rewards_paisa": 0, "returned_paisa": 0, "remaining_paisa": 0,
    }  # fmt: skip
    # Every milestone has its escrow row; the funding is in the ledger and the audit log.
    rows = _sql(migration_url, "SELECT count(*) FROM escrows WHERE project_id = :p", p=pid)
    assert rows[0][0] == len(shares)
    txns = _sql(
        migration_url,
        "SELECT t.idempotency_key, t.created_by::text FROM ledger_transactions t "
        "WHERE t.kind = 'ESCROW_FUND' AND t.reference_id = :m",
        m=line["milestone_id"],
    )
    assert [tuple(t) for t in txns] == [(f"fund:{line['milestone_id']}", ready["client"].user_id)]
    assert audits(migration_url, line["milestone_id"], "escrow.fund") == 1
    assert audits(migration_url, pid, "project.started") == 1


def test_the_start_with_the_bonus_pool(api: Api, ready: dict[str, Any]) -> None:
    pid = ready["pid"]
    quote = start_quote(api, pid)
    r = start(api, pid, bonus_pool=True)
    assert r.status_code == 200, r.text
    pool = payments(api, pid)["bonus_pool"]
    assert pool["funded_paisa"] == pool["remaining_paisa"] == quote["bonus_pool_paisa"] > 0
    assert wallet(api) == 0  # exactly the quoted total was deposited and charged


@pytest.mark.parametrize("delta", [-1, 1])
def test_a_changed_total_applies_nothing(
    api: Api, ready: dict[str, Any], migration_url: str, delta: int
) -> None:
    pid = ready["pid"]
    total = start_quote(api, pid)["total_without_pool_paisa"]
    deposit(api, total + 10_000)
    r = api.post(
        f"{BASE}/projects/{pid}/start",
        json={"expected_total_paisa": total + delta, "bonus_pool": False},
        headers=key(),
    )
    assert (r.status_code, _code(r)) == (409, "AMOUNT_CHANGED")
    assert r.json()["error"]["current_paisa"] == total
    assert api.get(f"{BASE}/projects/{pid}").json()["status"] == "TEAM_PENDING"
    assert wallet(api) == total + 10_000
    assert (
        _sql(migration_url, "SELECT count(*) FROM escrows WHERE project_id = :p", p=pid)[0][0] == 0
    )


def test_a_short_wallet_names_the_shortfall_and_applies_nothing(
    api: Api, ready: dict[str, Any]
) -> None:
    pid = ready["pid"]
    total = start_quote(api, pid)["total_with_pool_paisa"]
    deposit(api, total - 1)
    r = start(api, pid, bonus_pool=True, fund_wallet=False)
    assert (r.status_code, _code(r)) == (409, "INSUFFICIENT_FUNDS")
    assert r.json()["error"]["shortfall_paisa"] == 1
    assert r.json()["error"]["needed_paisa"] == total
    assert api.get(f"{BASE}/projects/{pid}").json()["status"] == "TEAM_PENDING"
    assert wallet(api) == total - 1


def test_the_start_replays_and_never_charges_twice(api: Api, ready: dict[str, Any]) -> None:
    pid = ready["pid"]
    total = start_quote(api, pid)["total_without_pool_paisa"]
    deposit(api, 2 * total)
    body = {"expected_total_paisa": total, "bonus_pool": False}
    headers = key()
    first = api.post(f"{BASE}/projects/{pid}/start", json=body, headers=headers)
    again = api.post(f"{BASE}/projects/{pid}/start", json=body, headers=headers)
    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json() == first.json()
    assert wallet(api) == total
    other = api.post(
        f"{BASE}/projects/{pid}/start", json={**body, "bonus_pool": True}, headers=headers
    )
    assert (other.status_code, _code(other)) == (409, "IDEMPOTENCY_CONFLICT")
    fresh = api.post(f"{BASE}/projects/{pid}/start", json=body, headers=key())
    assert (fresh.status_code, _code(fresh)) == (409, "INVALID_STATE")
    assert wallet(api) == total


def test_start_bodies_are_strict(api: Api, ready: dict[str, Any]) -> None:
    pid = ready["pid"]
    url = f"{BASE}/projects/{pid}/start"
    for body in (
        {"expected_total_paisa": 1.5, "bonus_pool": False},
        {"expected_total_paisa": "100", "bonus_pool": False},
        {"expected_total_paisa": 100, "bonus_pool": 1},
        {"expected_total_paisa": -1, "bonus_pool": False},
        {"expected_total_paisa": 100, "bonus_pool": False, "amount_paisa": 5},
        {"bonus_pool": False},
    ):
        assert api.post(url, json=body, headers=key()).status_code == 422, body
    assert api.post(url, json={"expected_total_paisa": 0}).status_code == 422  # no key


# --------------------------------------------------------------------------- later milestones


@pytest.fixture
def started(api: Api, ready: dict[str, Any]) -> dict[str, Any]:
    r = start(api, ready["pid"])
    assert r.status_code == 200, r.text
    view = payments(api, ready["pid"])
    ready["design"] = view["milestones"][0]
    ready["build"] = view["milestones"][1]
    return ready


def test_funding_a_later_milestone_waits_for_its_predecessor(
    api: Api, started: dict[str, Any], migration_url: str
) -> None:
    build = started["build"]
    assert build["waiting_for_funding"] is False  # Design isn't done yet
    deposit(api, build["gross_paisa"])
    headers = key()
    r = fund(api, build["milestone_id"], build["gross_paisa"], headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["milestone_status"], body["escrow_status"], body["payment_stage"]) == (
        "FUNDED", "FUNDED", "FUNDED",
    )  # fmt: skip
    assert body["gross_paisa"] == build["gross_paisa"]
    assert fund(api, build["milestone_id"], build["gross_paisa"], headers=headers).json() == body
    again = fund(api, build["milestone_id"], build["gross_paisa"])
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    # Design approved and paid (Phase 10's later items do this through the services): Build,
    # funded first, activates when the predecessor is done — whichever comes last (D184).
    _sql(migration_url, "UPDATE milestones SET status = 'PAID' WHERE id = :m",
         m=started["design"]["milestone_id"])  # fmt: skip
    view = by_name(payments(api, started["pid"]))
    assert view[build["name"]]["status"] == "FUNDED"  # activation happens on the event


def test_a_ready_unfunded_milestone_waits_and_activates_when_funded(
    api: Api, started: dict[str, Any], migration_url: str
) -> None:
    build = started["build"]
    _sql(migration_url, "UPDATE milestones SET status = 'PAID' WHERE id = :m",
         m=started["design"]["milestone_id"])  # fmt: skip
    view = by_name(payments(api, started["pid"]))
    assert view[build["name"]]["waiting_for_funding"] is True
    deposit(api, build["gross_paisa"])
    r = fund(api, build["milestone_id"], build["gross_paisa"])
    assert r.status_code == 200, r.text
    assert r.json()["milestone_status"] == "ACTIVE"
    started_on = _sql(migration_url, "SELECT actual_start FROM milestones WHERE id = :m",
                      m=build["milestone_id"])[0][0]  # fmt: skip
    assert started_on is not None
    assert audits(migration_url, build["milestone_id"], "milestone.activate") == 1


def test_fund_refusals(api: Api, api2: Api, started: dict[str, Any], migration_url: str) -> None:
    build = started["build"]
    wrong = fund(api, build["milestone_id"], build["gross_paisa"] + 1)
    assert (wrong.status_code, _code(wrong)) == (409, "AMOUNT_CHANGED")
    short = fund(api, build["milestone_id"], build["gross_paisa"])
    assert (short.status_code, _code(short)) == (409, "INSUFFICIENT_FUNDS")
    assert short.json()["error"]["shortfall_paisa"] == build["gross_paisa"] - wallet(api)
    assert fund(api, str(uuid.uuid4()), 100).status_code == 404
    for body in ({"expected_gross_paisa": 1.5}, {"expected_gross_paisa": True},
                 {"expected_gross_paisa": 100, "amount_paisa": 100}):  # fmt: skip
        r = api.post(f"{BASE}/milestones/{build['milestone_id']}/escrow/fund", json=body,
                     headers=key())  # fmt: skip
        assert r.status_code == 422, body
    # A member can't fund (403), another client sees nothing (404), nor can an admin (403).
    member = bidder_of(started, started["run"]["team_bids"][0])
    as_dev(api2, member)
    assert fund(api2, build["milestone_id"], build["gross_paisa"]).status_code == 403
    api2.client.cookies.clear()
    api2.sign_in_as("CLIENT")
    assert fund(api2, build["milestone_id"], build["gross_paisa"]).status_code == 404
    api2.client.cookies.clear()
    api2.sign_in_as("ADMIN")
    assert fund(api2, build["milestone_id"], build["gross_paisa"]).status_code == 403
    rows = _sql(migration_url, "SELECT status::text FROM escrows WHERE milestone_id = :m",
                m=build["milestone_id"])  # fmt: skip
    assert rows[0][0] == "UNFUNDED"


def test_funding_needs_the_project_in_progress(api: Api, ready: dict[str, Any]) -> None:
    milestone = start_quote(api, ready["pid"])["milestones"][0]
    r = fund(api, milestone["milestone_id"], milestone["gross_paisa"])
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")


def test_legacy_active_unfunded_and_zero_share_milestones(
    api: Api, started: dict[str, Any], migration_url: str
) -> None:
    """D184: a milestone ACTIVE without funding (started before Phase 10) may be funded while
    ACTIVE; a milestone with share 0 is funded without a posting."""
    build = started["build"]
    _sql(migration_url, "UPDATE milestones SET status = 'ACTIVE' WHERE id = :m",
         m=build["milestone_id"])  # fmt: skip
    deposit(api, build["gross_paisa"])
    r = fund(api, build["milestone_id"], build["gross_paisa"])
    assert r.status_code == 200, r.text
    assert (r.json()["milestone_status"], r.json()["escrow_status"]) == ("ACTIVE", "FUNDED")
    # A 0 % milestone (made so directly): G = F = A = 0 and no ledger transaction.
    other = _sql(
        migration_url,
        "INSERT INTO milestones (project_id, name, duration_days, share_bp, position, status) "
        "VALUES (:p, 'Zero', 1, 0, 9, 'PLANNED') RETURNING id::text",
        p=started["pid"],
    )[0][0]
    z = fund(api, other, 0)
    assert z.status_code == 200, z.text
    assert (z.json()["gross_paisa"], z.json()["escrow_status"]) == (0, "FUNDED")
    assert _sql(migration_url, "SELECT count(*) FROM ledger_transactions WHERE reference_id = :m",
                m=other)[0][0] == 0  # fmt: skip


def test_a_budget_raise_after_funding_leaves_funded_amounts_alone(
    api: Api, started: dict[str, Any], migration_url: str
) -> None:
    design, build = started["design"], started["build"]
    _sql(migration_url, "UPDATE projects SET budget_paisa = budget_paisa * 2 WHERE id = :p",
         p=started["pid"])  # fmt: skip
    view = by_name(payments(api, started["pid"]))
    assert view[design["name"]]["gross_paisa"] == design["gross_paisa"]  # funded: fixed (D206)
    assert view[build["name"]]["gross_paisa"] == 2 * build["gross_paisa"]  # a quote: current


def test_the_overview_is_role_shaped_and_hidden_from_outsiders(
    api: Api, api2: Api, started: dict[str, Any]
) -> None:
    pid = started["pid"]
    client_view = payments(api, pid)
    assert client_view["wallet_paisa"] is not None
    member = bidder_of(started, started["run"]["team_bids"][0])
    as_dev(api2, member)
    member_view = payments(api2, pid)
    assert "wallet_paisa" not in member_view
    assert "start_quote" not in member_view
    assert [m["gross_paisa"] for m in member_view["milestones"]] == [
        m["gross_paisa"] for m in client_view["milestones"]
    ]
    assert not any(m["can_fund"] for m in member_view["milestones"])
    api2.client.cookies.clear()
    api2.sign_in_as("CLIENT")
    assert api2.get(f"{BASE}/projects/{pid}/payments").status_code == 404
    api2.client.cookies.clear()
    api2.sign_in_as("DEVELOPER")
    assert api2.get(f"{BASE}/projects/{pid}/payments").status_code == 404
    api2.client.cookies.clear()
    api2.sign_in_as("ADMIN")
    admin_view = payments(api2, pid)
    assert admin_view["wallet_paisa"] is None
    assert not any(m["can_fund"] for m in admin_view["milestones"])
