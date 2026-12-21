"""Sanctions through the API (spec §25.7, §25.10; D386, D387, D410): who may issue which kind, what
each one does, its notice, its end, its one appeal, senior admins, and banned identities.

Modules driven: `app/api/v1/admin_sanctions.py`, `app/api/v1/sanctions.py`,
`app/services/sanctions.py`, `app/services/sanction_cases.py`.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.security import derive_key, hmac_sha256
from app.services import sanctions
from tests.helpers import POLICY_VERSIONS, STRONG_PASSWORD, Api, SeededUser
from tests.security.formation_world import BASE, _code, _sql
from tests.security.sanction_world import (
    GROUNDS,
    REASON,
    admin_in,
    issue,
    make_senior,
    mine,
    sanction,
    status_of,
    suspension,
)

pytestmark = [pytest.mark.security, pytest.mark.api]
WHY = "The two messages were quotes, so this sanction doesn't stand any more."


def _expire(api: Api, at: str | datetime) -> dict[str, int]:
    when = at if isinstance(at, str) else at.isoformat()
    r = api.post(f"{BASE}/__test__/sanctions/expire", json={"as_of": when})
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _notices(url: str, user_id: str, kind: str) -> list[Any]:
    return _sql(url, "SELECT title, body FROM notifications WHERE user_id = :u AND type = :t "
                     "ORDER BY created_at", u=user_id, t=kind)  # fmt: skip


# --------------------------------------------------------------------------- issuing


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "RESTRICTION", "scopes": [], "days": 5},
        {"kind": "RESTRICTION", "scopes": ["MESSAGING", "MESSAGING"], "days": 5},
        {"kind": "RESTRICTION", "scopes": ["EVERYTHING"], "days": 5},
        {"kind": "RESTRICTION", "scopes": ["MESSAGING"], "days": None},
        {"kind": "SUSPENSION", "scopes": ["MESSAGING"], "days": 5},
        {"kind": "SUSPENSION", "days": 0},
        {"kind": "SUSPENSION", "days": 91},
        {"kind": "BAN", "days": 5},
        {"kind": "FORMAL_WARNING", "days": 5},
        {"kind": "FINE", "days": None},
        {"kind": "SUSPENSION", "days": 5, "reason": "x" * 49},
        {"kind": "SUSPENSION", "days": 5, "reason": " " * 60},
        {"kind": "SUSPENSION", "days": 5, "policy_sections": ["99.9"]},
        {"kind": "SUSPENSION", "days": 5, "policy_sections": []},
        {"kind": "SUSPENSION", "days": 5, "factors": {"severity": "High"}},
        {"kind": "SUSPENSION", "days": 5, "status": "FINAL"},
        {"kind": "SUSPENSION", "days": 5, "decided_by": str(uuid.uuid4())},
    ],
)
def test_an_incomplete_or_disproportionate_sanction_is_refused(
    api: Api, api2: Api, migration_url: str, changes: dict[str, Any]
) -> None:
    target = api.seed("DEVELOPER")
    admin_in(api2, migration_url, senior=True)
    r = api2.post(f"{BASE}/admin/users/{target.user_id}/sanctions",
                  json={**suspension(), **changes})  # fmt: skip
    assert r.status_code == 422, r.text
    assert _sql(migration_url, "SELECT count(*) FROM user_sanctions WHERE user_id = :u",
                u=target.user_id)[0][0] == 0  # fmt: skip


def test_step_up_own_account_and_unknown_people(api: Api, api2: Api, migration_url: str) -> None:
    target = api.seed("DEVELOPER")
    admin = api2.sign_in_as("ADMIN")
    url = f"{BASE}/admin/users/{target.user_id}/sanctions"
    r = api2.post(url, json=sanction("FORMAL_WARNING"))
    assert (r.status_code, _code(r)) == (403, "STEP_UP_REQUIRED")
    admin = admin_in(api2, migration_url)
    r = api2.post(f"{BASE}/admin/users/{admin.user_id}/sanctions", json=sanction("FORMAL_WARNING"))
    assert (r.status_code, _code(r)) == (403, "ROLE_NOT_ALLOWED")
    r = api2.post(f"{BASE}/admin/users/{uuid.uuid4()}/sanctions", json=sanction("FORMAL_WARNING"))
    assert r.status_code == 404
    assert api2.post(f"{BASE}/admin/sanctions/{uuid.uuid4()}/lift",
                     json={"reason": REASON}).status_code == 404  # fmt: skip


def test_warnings_change_nothing_and_an_informal_one_is_only_a_note(
    api: Api, api2: Api, migration_url: str
) -> None:
    target = api.sign_in_as("DEVELOPER")
    admin_in(api2, migration_url)
    informal = issue(api2, target.user_id, "INFORMAL_WARNING")
    formal = issue(api2, target.user_id, "FORMAL_WARNING")
    own = mine(api)
    assert (own["restricted"], own["final"]) == (False, False)
    by_id = {s["id"]: s for s in own["items"]}
    assert by_id[informal["id"]]["can_appeal"] is False
    assert by_id[formal["id"]]["can_appeal"] is True
    assert "not legal judgments" in own["legal_boundary"]
    # The person reads why, never who decided or how the factors were weighed.
    assert not {"decided_by", "factors"} & set(own["items"][0])
    r = api.post(f"{BASE}/me/sanctions/{informal['id']}/appeal", json={"grounds": GROUNDS})
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")
    titles = [n[0] for n in _notices(migration_url, target.user_id, "SANCTION_ISSUED")]
    assert titles == ["You received an informal warning", "You received a formal warning"]
    assert api.get(f"{BASE}/me/projects").status_code == 200


def test_a_restriction_stops_its_scope_until_it_ends(
    api: Api, api2: Api, migration_url: str
) -> None:
    client = api.sign_in_as("CLIENT")
    admin_in(api2, migration_url)
    row = issue(api2, client.user_id, "RESTRICTION", scopes=["PUBLISHING"], days=2)
    assert api.get(f"{BASE}/me").json()["status"] == "ACTIVE"
    publish = f"{BASE}/projects/{uuid.uuid4()}/publish"
    r = api.post(publish)
    assert (r.status_code, _code(r)) == (403, "RESTRICTED")
    assert r.json()["error"]["scope"] == "PUBLISHING"
    assert api.post(f"{BASE}/projects/{uuid.uuid4()}/cancel",
                    json={"reason": REASON}).status_code != 403  # fmt: skip
    end = _at(row["ends_at"])
    # A day before the end the person is told, once.
    assert _expire(api2, end - timedelta(hours=2))["reminded"] >= 1
    _expire(api2, end - timedelta(hours=1))
    assert len(_notices(migration_url, client.user_id, "SANCTION_ENDING")) == 1
    assert mine(api)["items"][0]["status"] == "ACTIVE"
    assert _expire(api2, end)["ended"] >= 1
    assert mine(api)["items"][0]["status"] == "EXPIRED"
    assert _code(api.post(publish)) != "RESTRICTED"
    assert len(_notices(migration_url, client.user_id, "SANCTION_ENDED")) == 1


def test_overlapping_suspensions_and_the_account_opens_after_the_last(
    api: Api, api2: Api, migration_url: str
) -> None:
    target = api.sign_in_as("DEVELOPER")
    admin_in(api2, migration_url)
    first = issue(api2, target.user_id, "SUSPENSION", days=3)
    assert api.get(f"{BASE}/me").status_code == 401  # signed out everywhere
    second = issue(api2, target.user_id, "SUSPENSION", days=10)
    _expire(api2, first["ends_at"])
    assert status_of(migration_url, target.user_id) == "SUSPENDED"
    r = api2.post(f"{BASE}/admin/sanctions/{second['id']}/lift", json={"reason": "x" * 19})
    assert r.status_code == 422
    r = api2.post(f"{BASE}/admin/sanctions/{second['id']}/lift", json={"reason": REASON})
    assert r.status_code == 200, r.text
    assert status_of(migration_url, target.user_id) == "ACTIVE"
    r = api2.post(f"{BASE}/admin/sanctions/{second['id']}/lift", json={"reason": REASON})
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")
    lifted = _notices(migration_url, target.user_id, "SANCTION_LIFTED")
    assert len(lifted) == 1
    assert "Your account is active again" in lifted[0][1]


# --------------------------------------------------------------------------- appeals


def _suspended(api: Api, api2: Api, url: str, **changes: Any) -> tuple[SeededUser, dict[str, Any]]:
    """A suspended person, signed in to restricted mode, and the sanction."""
    target = api.seed("DEVELOPER")
    admin_in(api2, url)
    row = issue(api2, target.user_id, "SUSPENSION", **changes)
    r = api.login(target)
    assert (r.status_code, r.json()["restricted"]) == (200, True)
    return target, row


def _file(api: Api, sanction_id: str) -> str:
    r = api.post(f"{BASE}/me/sanctions/{sanction_id}/appeal", json={"grounds": GROUNDS})
    assert r.status_code == 200, r.text
    item = next(s for s in r.json()["items"] if s["id"] == sanction_id)
    return str(item["appeal"]["id"])


def test_an_appeal_is_reviewed_by_another_senior_admin_and_reversed(
    api: Api, api2: Api, migration_url: str
) -> None:
    target, row = _suspended(api, api2, migration_url)
    appeal = _file(api, row["id"])
    r = api.post(f"{BASE}/me/sanctions/{row['id']}/appeal", json={"grounds": GROUNDS})
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")  # once
    claim, decide = (f"{BASE}/admin/sanction-appeals/{appeal}/{x}" for x in ("claim", "decision"))
    # The admin who issued it can't review it, senior or not.
    r = api2.post(claim, json={"no_conflict": True})
    assert (r.status_code, _code(r)) == (403, "CONFLICT_OF_INTEREST")
    admin_in(api2, migration_url)
    r = api2.post(claim, json={"no_conflict": True})
    assert (r.status_code, _code(r)) == (403, "CONFLICT_OF_INTEREST")  # not senior

    admin_in(api2, migration_url, senior=True)
    body = {"result": "REVERSED", "reason": WHY}
    r = api2.post(decide, json=body)
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")  # claimed first
    assert appeal in {i["id"] for i in api2.get(f"{BASE}/admin/sanction-appeals").json()["items"]}
    assert api2.post(claim, json={"no_conflict": True}).status_code == 200
    assert api2.post(claim, json={"no_conflict": True}).status_code == 409
    r = api.post(f"{BASE}/me/sanctions/{row['id']}/appeal/withdraw")
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")  # already in review
    r = api2.post(decide, json=body)
    assert r.status_code == 200, r.text
    assert api2.post(decide, json=body).status_code == 409  # once
    assert status_of(migration_url, target.user_id) == "ACTIVE"
    assert api.login(target).json()["restricted"] is False
    item = mine(api)["items"][0]
    assert (item["status"], item["appeal"]["result"]) == ("OVERTURNED", "REVERSED")
    told = _notices(migration_url, target.user_id, "APPEAL_DECIDED")
    assert len(told) == 1
    assert "not legal judgments" in told[0][1]


def test_an_appeal_can_only_make_it_milder(api: Api, api2: Api, migration_url: str) -> None:
    target, row = _suspended(api, api2, migration_url, days=10)
    appeal = _file(api, row["id"])
    admin_in(api2, migration_url, senior=True)
    url = f"{BASE}/admin/sanction-appeals/{appeal}"
    assert api2.post(f"{url}/claim", json={"no_conflict": True}).status_code == 200
    for worse in (sanction("BAN"), sanction("SUSPENSION", days=30)):
        r = api2.post(f"{url}/decision",
                      json={"result": "MODIFIED", "reason": WHY, "replacement": worse})  # fmt: skip
        assert r.status_code == 422, r.text
        assert "replacement" in r.json()["error"]["fields"]
    assert api2.post(f"{url}/decision",
                     json={"result": "MODIFIED", "reason": WHY}).status_code == 422  # fmt: skip
    milder = sanction("RESTRICTION", scopes=["MESSAGING"], days=5)
    r = api2.post(f"{url}/decision",
                  json={"result": "MODIFIED", "reason": WHY, "replacement": milder})  # fmt: skip
    assert r.status_code == 200, r.text
    assert status_of(migration_url, target.user_id) == "ACTIVE"
    api.login(target)
    new, old = mine(api)["items"]
    assert (new["kind"], new["status"], new["can_appeal"]) == ("RESTRICTION", "ACTIVE", False)
    assert (old["kind"], old["status"]) == ("SUSPENSION", "OVERTURNED")
    r = api.post(f"{BASE}/me/sanctions/{new['id']}/appeal", json={"grounds": GROUNDS})
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")  # it had its appeal


def test_the_appeal_window_strangers_and_withdrawing(
    api: Api, api2: Api, migration_url: str
) -> None:
    _target, row = _suspended(api, api2, migration_url)
    url = f"{BASE}/me/sanctions/{row['id']}/appeal"
    assert api.post(f"{url}/withdraw").status_code == 404  # nothing filed yet
    assert api.post(url, json={"grounds": "x" * 49}).status_code == 422
    _sql(migration_url, "ALTER TABLE user_sanctions DISABLE TRIGGER USER")
    _sql(migration_url, "UPDATE user_sanctions SET created_at = now() - interval '7 days 1 minute' "
                        "WHERE id = :s", s=row["id"])  # fmt: skip
    r = api.post(url, json={"grounds": GROUNDS})
    assert (r.status_code, _code(r)) == (409, "APPEAL_WINDOW_CLOSED")
    _sql(migration_url, "UPDATE user_sanctions SET created_at = now() - interval '6 days 23 hours' "
                        "WHERE id = :s", s=row["id"])  # fmt: skip
    _sql(migration_url, "ALTER TABLE user_sanctions ENABLE TRIGGER USER")
    _file(api, row["id"])
    assert api.post(f"{url}/withdraw").status_code == 200
    assert mine(api)["items"][0]["appeal"]["status"] == "WITHDRAWN"
    # Someone else's sanction looks like none at all.
    api.client.cookies.clear()
    api.sign_in_as("CLIENT")
    assert api.post(url, json={"grounds": GROUNDS}).status_code == 404
    assert api.post(f"{url}/withdraw").status_code == 404
    assert row["id"] not in json.dumps(mine(api))


# --------------------------------------------------------------------------- bans


def _phone(url: str, user_id: str) -> str:
    return str(_sql(url, "SELECT phone_e164 FROM users WHERE id = :u", u=user_id)[0][0])


def _register(api: Api, email: str, phone: str) -> Any:
    api.client.cookies.clear()
    api.get(f"{BASE}/__test__/ratelimits/reset")
    return api.post(f"{BASE}/auth/register", json={
        "role": "DEVELOPER", "email": email, "password": STRONG_PASSWORD, "display_name": "Rafi",
        "phone": phone, "captcha": "test-bypass", "accept_policy": True, "accept_role": True,
        "policy_versions": POLICY_VERSIONS,
    })  # fmt: skip


def test_a_ban_is_senior_only_becomes_final_and_keeps_only_digests(
    api: Api, api2: Api, migration_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    target = api.seed("DEVELOPER")
    phone = _phone(migration_url, target.user_id)
    admin_in(api2, migration_url)
    r = api2.post(f"{BASE}/admin/users/{target.user_id}/sanctions", json=sanction("BAN"))
    assert (r.status_code, _code(r)) == (403, "ROLE_NOT_ALLOWED")
    admin_in(api2, migration_url, senior=True)
    ban = issue(api2, target.user_id, "BAN")
    # Until it is final it works like a suspension, and nothing is kept about the person.
    assert api.login(target).json()["restricted"] is True
    assert mine(api)["final"] is False
    kept = "SELECT kind, digest FROM banned_identities WHERE sanction_id = :s ORDER BY kind"
    assert _sql(migration_url, kept, s=ban["id"]) == []

    after = _at(ban["starts_at"]) + timedelta(days=7)
    _expire(api2, after)  # exactly seven days: the person can still appeal
    assert mine(api)["final"] is False
    assert _expire(api2, after + timedelta(seconds=1))["bans_final"] >= 1
    own = mine(api)
    assert (own["final"], own["items"][0]["status"]) == (True, "FINAL")
    rows = _sql(migration_url, kept, s=ban["id"])
    assert [k for k, _d in rows] == ["EMAIL", "PHONE"]
    everything = str(rows) + caplog.text
    assert target.email not in everything
    assert phone not in everything
    # A final ban stays: not even a senior admin lifts it.
    r = api2.post(f"{BASE}/admin/sanctions/{ban['id']}/lift", json={"reason": REASON})
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")

    # Neither the address nor the phone registers again; the answer doesn't say why.
    fresh = f"new-{uuid.uuid4().hex[:10]}@example.com"
    for email, number in ((target.email.upper(), "+8801712345678"), (fresh, phone)):
        r = _register(api, email, number)
        assert r.status_code == 403, r.text
        assert "ban" not in r.text.lower()
        assert "exist" not in r.text.lower()


def test_an_appealed_ban_waits_and_a_confirmed_one_is_final(
    api: Api, api2: Api, migration_url: str
) -> None:
    target = api.seed("DEVELOPER")
    admin_in(api2, migration_url, senior=True)
    ban = issue(api2, target.user_id, "BAN")
    api.login(target)
    appeal = _file(api, ban["id"])
    _expire(api2, _at(ban["starts_at"]) + timedelta(days=30))
    assert mine(api)["final"] is False  # an open appeal holds it
    admin_in(api2, migration_url, senior=True)
    url = f"{BASE}/admin/sanction-appeals/{appeal}"
    assert api2.post(f"{url}/claim", json={"no_conflict": True}).status_code == 200
    r = api2.post(f"{url}/decision", json={"result": "CONFIRMED", "reason": WHY})
    assert r.status_code == 200, r.text
    assert mine(api)["final"] is True


def test_deleting_the_account_does_not_escape_a_ban_and_lifting_it_forgets(
    api: Api, api2: Api, migration_url: str
) -> None:
    target = api.seed("DEVELOPER")
    admin_in(api2, migration_url, senior=True)
    ban = issue(api2, target.user_id, "BAN")
    api.login(target)
    r = api.post(f"{BASE}/me/delete", json={"password": target.password, "confirm": "DELETE"})
    assert r.status_code in (200, 202, 204), r.text
    count = "SELECT count(*) FROM banned_identities WHERE sanction_id = :s"
    assert _sql(migration_url, count, s=ban["id"])[0][0] == 2
    assert _register(api, target.email, "+8801712345679").status_code == 403
    r = api2.post(f"{BASE}/admin/sanctions/{ban['id']}/lift", json={"reason": REASON})
    assert r.status_code == 200, r.text
    assert _sql(migration_url, count, s=ban["id"])[0][0] == 0
    assert status_of(migration_url, target.user_id) == "DELETED"  # lifting never brings it back


def test_the_digest_is_keyed_and_pinned(monkeypatch: pytest.MonkeyPatch) -> None:
    class Fixed:
        SECRET_KEY = "k" * 64

    monkeypatch.setattr(sanctions, "get_settings", Fixed)
    key = derive_key("k" * 64, "banned-identity:v1")
    found = dict(sanctions.digests("Rafi@Example.com ", "+8801712345678"))
    assert {k.value: v for k, v in found.items()} == {
        "EMAIL": hmac_sha256(key, "email:rafi@example.com"),
        "PHONE": hmac_sha256(key, "phone:+8801712345678"),
    }
    assert sanctions.digests(None, None) == []
    assert all(len(v) == 32 for v in found.values())


# --------------------------------------------------------------------------- senior admins


def test_only_a_senior_admin_changes_who_is_senior(api: Api, api2: Api, migration_url: str) -> None:
    other = api.sign_in_as("ADMIN")
    developer = api.seed("DEVELOPER")
    url = f"{BASE}/admin/users/{other.user_id}/senior"
    body = {"senior": True, "reason": "Reviews the appeals from January on."}
    me = admin_in(api2, migration_url)
    r = api2.post(url, json=body)
    assert (r.status_code, _code(r)) == (403, "ROLE_NOT_ALLOWED")
    r = api2.post(f"{BASE}/admin/users/{me.user_id}/senior", json=body)
    assert r.status_code == 403  # nor for themselves
    make_senior(migration_url, me)
    assert api2.post(url, json={**body, "reason": "x" * 19}).status_code == 422
    r = api2.post(url, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["senior"] is True
    assert api2.post(url, json=body).status_code == 409  # nothing would change
    assert api2.post(f"{BASE}/admin/users/{developer.user_id}/senior",
                     json=body).status_code == 409  # fmt: skip
    assert api2.post(url, json={**body, "senior": False}).status_code == 200
    logged = _sql(migration_url, "SELECT action FROM audit_log WHERE entity_id = :u AND action "
                                 "LIKE 'admin.senior%' ORDER BY seq", u=other.user_id)  # fmt: skip
    assert [a[0] for a in logged] == ["admin.senior_granted", "admin.senior_revoked"]
