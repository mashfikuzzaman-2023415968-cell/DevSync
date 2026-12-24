"""Project agreements over HTTP (§25.5.1, §25.5.2; D370, D405, D423).

Covered: publishing needs a scope, deliverables and criteria (every gap named at once) and writes
version 1 with the client's acceptance; a developer reads the current version while bidding is
open and never who accepted; another client gets 404; an edit while bidding writes version 2, keeps
item ids, tells the bidders, and is refused with an old project version, a foreign item, no change
or somebody else's project; the bid keeps the version it saw; accepting an invitation needs the
version on the screen; everyone's acceptance puts it in force, and a budget raise after that asks
the members again, so "Start project" is refused with their names until they accept; the hash
matches the terms; unknown fields are refused.

Modules driven: `app/services/agreements.py`, `app/api/v1/agreements.py`,
`app/services/projects.py` (publish), `app/services/team.py` (accept, start),
`app/services/bidding_terms.py`.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.canonical import sha256_hex
from tests.agreements import AGREED, SCOPE, accept_invitation
from tests.helpers import Api
from tests.security.formation_world import BASE, _bidder, _code, _publish, _skill_id, _sql
from tests.security.money_world import start
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_team_api import as_dev, bidder_of, confirmed, my_invitation
from tests.security.workspace_world import act_as, audits, reset_limits

pytestmark = [pytest.mark.security, pytest.mark.api]


def agreement(api: Api, pid: str) -> dict[str, Any]:
    r = api.get(f"{BASE}/projects/{pid}/agreement")
    assert r.status_code == 200, r.text
    return dict(r.json())


def notes(url: str, user_id: str, kind: str, pid: str) -> int:
    rows = _sql(
        url,
        "SELECT count(*) FROM notifications WHERE user_id = :u AND type = :t AND link_path LIKE :l",
        u=user_id, t=kind, l=f"%{pid}%",
    )  # fmt: skip
    return int(rows[0][0])


def test_publishing_needs_an_agreement(api: Api) -> None:
    api.sign_in_as("CLIENT")
    sid = _skill_id(api)
    body = {"title": "Ordering system", "budget_paisa": 5_000_000, "deadline_days": 20}
    created = api.post(f"{BASE}/projects", json={**body, "team_size": 2, "requirements": "Short."})
    pid = created.json()["id"]
    assert created.json()["review_days"] == 5  # the settings' defaults
    api.put(f"{BASE}/projects/{pid}/slots", json={"slots": [{"skill_id": sid, "count": 2}]})
    milestone = {"name": "Build", "duration_days": 9, "share_bp": 10_000, "skill_ids": [sid]}
    api.put(f"{BASE}/projects/{pid}/milestones", json={"milestones": [milestone]})
    assert api.post(f"{BASE}/me/payment-method/verify").status_code == 204
    r = api.post(f"{BASE}/projects/{pid}/publish", json={})
    assert r.status_code == 422, r.text
    assert set(r.json()["error"]["fields"]) == {
        "requirements", "milestones.0.deliverables", "milestones.0.acceptance_criteria",
    }  # fmt: skip
    assert api.get(f"{BASE}/projects/{pid}/agreement").status_code == 404

    assert api.patch(f"{BASE}/projects/{pid}", json={"requirements": SCOPE, "review_days": 7,
                                                     }).status_code == 200  # fmt: skip
    api.put(f"{BASE}/projects/{pid}/milestones", json={"milestones": [{**milestone, **AGREED}]})
    r = api.post(f"{BASE}/projects/{pid}/publish", json={})
    assert r.status_code == 200, r.text
    got = agreement(api, pid)
    assert (got["version"], got["status"], got["you_accepted"]) == (1, "PROPOSED", True)
    assert (got["terms"]["review_days"], got["terms"]["platform_fee_bp"]) == (7, 500)
    assert got["terms"]["milestones"][0]["deliverables"][0]["id"] == "d1"
    assert got["terms"]["milestones"][0]["gross_paisa"] == 5_000_000
    assert got["can_edit"]
    assert not got["can_accept"]
    assert len(got["standard_terms"]) > 5


def test_bidders_read_it_and_edits_make_a_new_version(
    api: Api, api2: Api, migration_url: str
) -> None:
    client = api.sign_in_as("CLIENT")
    pid, slot = _publish(api)
    dev, bid_id = _bidder(api2, migration_url, pid, slot, price=2_000_000, days=20, p=0.8, c=0.8)
    seen = agreement(api2, pid)
    assert (seen["accepted_by"], seen["waiting_for"]) == ([], [])  # not a bidder's business
    assert not seen["can_edit"]
    design = seen["terms"]["milestones"][0]
    url = f"{BASE}/projects/{pid}/agreement"
    version = api.get(f"{BASE}/projects/{pid}").json()["version"]
    change = {
        "reason": "A clearer definition of done.",
        "response_hours": 24,
        "milestones": [{
            "id": design["id"],
            "acceptance_criteria": [
                design["acceptance_criteria"][0], {"text": "Works on a phone screen too."},
            ],
        }],
    }  # fmt: skip
    assert api.patch(url, json=change, headers={"If-Match": str(version - 1)}).status_code == 409
    r = api.patch(url, json=change, headers={"If-Match": str(version)})
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["version"], got["status"], got["reason"]) == (2, "PROPOSED", change["reason"])
    assert [c["id"] for c in got["terms"]["milestones"][0]["acceptance_criteria"]] == ["c1", "c2"]
    assert len(got["changed"]) == 2
    assert notes(migration_url, dev.user_id, "AGREEMENT_CHANGED", pid) == 1
    assert audits(migration_url, _current_id(migration_url, pid), "agreement.changed") == 1

    # Refused: nothing changes, an item of another milestone, unknown fields, not yours.
    again = {**change, "milestones": []}
    assert api.patch(url, json=again).status_code == 422
    unknown_item = {"id": design["id"], "deliverables": [{"id": "d9", "text": "Something"}]}
    foreign = {**change, "milestones": [unknown_item]}
    assert api.patch(url, json=foreign).status_code == 422
    for extra in ({"budget_paisa": 1}, {"status": "ACCEPTED"}, {"sha256": "0" * 64}):
        assert api.patch(url, json={**change, **extra}).status_code == 422
    assert api2.patch(url, json=change).status_code == 403  # a developer never edits

    # The bidder reads the current version only; the first one is history for the project.
    assert agreement(api2, pid)["version"] == 2
    assert api2.get(f"{url}/versions/1").status_code == 404
    assert [v["version"] for v in api2.get(f"{url}/versions").json()["items"]] == [2]
    assert [v["version"] for v in api.get(f"{url}/versions").json()["items"]] == [2, 1]
    assert api.get(f"{url}/versions/1").json()["status"] == "SUPERSEDED"
    seen_by_bid = _sql(migration_url, "SELECT agreement_version FROM bids WHERE id = :b",
                       b=bid_id)  # fmt: skip
    assert seen_by_bid[0][0] == 1
    for row in _sql(migration_url, "SELECT terms, sha256 FROM project_agreements "
                                   "WHERE project_id = :p", p=pid):  # fmt: skip
        assert sha256_hex(row[0]) == row[1]

    api2.client.cookies.clear()
    reset_limits(api2)
    api2.sign_in_as("CLIENT")  # another client: the project isn't theirs to see
    assert api2.get(url).status_code == 404
    assert api2.patch(url, json=change).status_code == 404
    assert client.user_id == got["accepted_by"][0]["user_id"]


def _current_id(url: str, pid: str) -> str:
    return str(_sql(url, "SELECT id FROM project_agreements WHERE project_id = :p "
                         "AND status <> 'SUPERSEDED'", p=pid)[0][0])  # fmt: skip


def test_joining_accepts_the_version_on_the_screen(
    api: Api, api2: Api, world: dict[str, Any], migration_url: str
) -> None:
    pid = world["pid"]
    run = confirmed(api, world)
    first, second = (bidder_of(world, bid) for bid in run["team_bids"])
    as_dev(api2, first)
    inv = my_invitation(api2, pid)
    assert inv["agreement_version"] == 1
    url = f"{BASE}/invitations/{inv['id']}/accept"
    assert api2.post(url).status_code == 422
    old = api2.post(url, json={"agreement_version": 2})
    assert (old.status_code, _code(old)) == (409, "VERSION_CONFLICT")
    assert accept_invitation(api2, inv).status_code == 200
    half = agreement(api, pid)
    assert half["status"] == "PROPOSED"  # the second place is still open
    assert len(half["accepted_by"]) == 2
    as_dev(api2, second)
    assert accept_invitation(api2, my_invitation(api2, pid)).status_code == 200
    full = agreement(api2, pid)
    assert (full["status"], full["waiting_for"]) == ("ACCEPTED", [])
    assert full["accepted_at"] is not None
    assert notes(migration_url, api.get(f"{BASE}/me").json()["id"], "AGREEMENT_ACCEPTED", pid) == 1


def test_a_budget_raise_asks_the_members_again(
    api: Api,
    api2: Api,
    ready: dict[str, Any],  # noqa: F811 - fixture
    migration_url: str,
) -> None:
    pid = ready["pid"]
    # The team's own route raises the budget before the start (D405): here straight through the
    # service, as repair does.
    from app.db.context import DbContext  # noqa: PLC0415
    from app.db.session import open_session  # noqa: PLC0415
    from app.models.projects import Project  # noqa: PLC0415
    from app.services import agreements  # noqa: PLC0415
    from tests.security.formation_world import _job  # noqa: PLC0415

    async def raise_budget() -> None:
        from app.core.clock import get_clock  # noqa: PLC0415

        async with open_session(DbContext.system(), job=True) as db:
            project = await db.get(Project, pid)
            assert project is not None
            project.budget_paisa += 1_000_000
            await db.flush()
            await agreements.after_client_change(
                db, project, client_id=project.client_id, reason="A higher budget.",
                now=get_clock().now(),
            )  # fmt: skip
            await db.commit()

    _job(raise_budget())
    r = start(api, pid)
    assert (r.status_code, _code(r)) == (409, "AGREEMENT_NOT_ACCEPTED"), r.text
    assert len(r.json()["error"]["waiting_for"]) == 2
    url = f"{BASE}/projects/{pid}/agreement/accept"
    for user in (bidder_of(ready, bid) for bid in ready["run"]["team_bids"]):
        act_as(api2, user)
        assert agreement(api2, pid)["can_accept"]
        assert api2.post(url, json={"version": 1}).status_code == 409
        r = api2.post(url, json={"version": 2})
        assert r.status_code == 200, r.text
        assert api2.post(url, json={"version": 2}).status_code == 200  # again: nothing changes
    assert _sql(migration_url, "SELECT count(*) FROM agreement_acceptances a "
                "JOIN project_agreements g ON g.id = a.agreement_id WHERE g.project_id = :p",
                p=pid)[0][0] == 6  # fmt: skip
    outsider = next(u for u, b in ready["bidders"] if b not in ready["run"]["team_bids"])
    act_as(api2, outsider)
    assert api2.post(url, json={"version": 2}).status_code == 404
    assert start(api, pid).status_code == 200
