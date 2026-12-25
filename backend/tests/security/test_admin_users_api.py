"""Users for admins through the API (spec §10.2 Admin, §13.5 screen 44, §14.4, §14.13 row 12;
D136, D270, D275, D294).

Covered: the admin area is 404 for everyone else; search by email and phone, role and status
filters (unknown values 422, a broken cursor 400); a user's detail lists their live sessions and
never a token, hash or TOTP secret; suspending needs a step-up and a full basis (days, a reason of
50–2000, policy sections, the six factors), ends every session at once (the next request is 401),
emails the person and can't be repeated (409); the person then signs in to restricted mode (D386);
an admin can't suspend or restore themselves (403); restoring lifts the suspension; inviting an
admin needs a step-up and answers the same for a new and a registered address; a certificate is
verified without a step-up, a rejection needs a reason, a decided one can't be decided again.

Modules driven: `app/api/v1/admin_users.py`, `app/services/admin_users.py`.
"""

from __future__ import annotations

import json
import uuid

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.sanction_world import suspension
from tests.security.test_disputes_api import _step_up
from tests.security.test_profiles_files import pdf

pytestmark = [pytest.mark.security, pytest.mark.api]
REASON = "Repeated abusive messages to teammates after two warnings."


def test_search_and_a_users_detail_without_secrets(api: Api, api2: Api) -> None:
    target = api.sign_in_as("DEVELOPER")
    assert api.get(f"{BASE}/admin/users").status_code == 404
    assert api.get(f"{BASE}/admin/users/{target.user_id}").status_code == 404

    api2.sign_in_as("ADMIN")
    found = api2.get(f"{BASE}/admin/users", params={"q": target.email}).json()
    assert [u["id"] for u in found["items"]] == [target.user_id]
    assert found["items"][0]["phone"]  # admins see the phone number
    by_phone = api2.get(f"{BASE}/admin/users", params={"q": found["items"][0]["phone"]}).json()
    assert target.user_id in {u["id"] for u in by_phone["items"]}
    clients = api2.get(f"{BASE}/admin/users", params={"q": target.email, "role": "CLIENT"})
    assert clients.json()["items"] == []
    assert api2.get(f"{BASE}/admin/users", params={"role": "OWNER"}).status_code == 422
    assert api2.get(f"{BASE}/admin/users", params={"status": "GONE"}).status_code == 422
    assert api2.get(f"{BASE}/admin/users", params={"cursor": "%%%"}).status_code == 400
    assert api2.get(f"{BASE}/admin/users", params={"q": "x" * 101}).status_code == 422
    # Search text is inert: wildcards match themselves, not everything.
    assert api2.get(f"{BASE}/admin/users", params={"q": "%_%"}).json()["total"] == 0

    detail = api2.get(f"{BASE}/admin/users/{target.user_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["user"]["email"] == target.email
    assert len(body["sessions"]) >= 1
    assert (body["can_suspend"], body["can_restore"]) == (True, False)
    text = json.dumps(body).lower()
    for secret in ("password", "token", "totp", "hash", "secret"):
        assert secret not in text, secret
    assert api2.get(f"{BASE}/admin/users/{uuid.uuid4()}").status_code == 404


def test_suspend_needs_a_step_up_ends_every_session_and_restore_undoes_it(
    api: Api, api2: Api, migration_url: str
) -> None:
    target = api.sign_in_as("DEVELOPER")
    admin = api2.sign_in_as("ADMIN")
    url = f"{BASE}/admin/users/{target.user_id}/suspend"
    basis = suspension()
    r = api2.post(url, json=basis)
    assert (r.status_code, _code(r)) == (403, "STEP_UP_REQUIRED")
    _step_up(api2, admin)
    for bad in ({"reason": "x" * 49}, {"reason": "x" * 2001}, {"days": 0}, {"days": 91},
                {"policy_sections": []}, {"policy_sections": ["99.9"]}, {"factors": {}},
                {"x": 1}):  # fmt: skip
        assert api2.post(url, json={**basis, **bad}).status_code == 422, bad
    assert api2.post(url, json={}).status_code == 422
    # Never yourself.
    own = api2.post(f"{BASE}/admin/users/{admin.user_id}/suspend", json=basis)
    assert own.status_code == 403

    r = api2.post(url, json={**basis, "reason": "x" * 50})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SUSPENDED"
    assert r.json()["sessions_revoked"] >= 1
    assert api.get(f"{BASE}/me").status_code == 401  # the old cookie is dead at once
    again = api2.post(url, json=basis)
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    sent = _sql(migration_url, "SELECT count(*) FROM email_outbox WHERE to_email = :e AND "
                               "template = 'sanction_notice'", e=target.email)[0][0]  # fmt: skip
    assert sent == 1
    entered = api.login(target)  # D386: a suspended person signs in to restricted mode
    assert (entered.status_code, entered.json()["restricted"]) == (200, True)
    closed = api.get(f"{BASE}/me/projects")
    assert (closed.status_code, _code(closed)) == (403, "ACCOUNT_SUSPENDED")

    restore = f"{BASE}/admin/users/{target.user_id}/restore"
    assert api2.post(f"{BASE}/admin/users/{admin.user_id}/restore",
                     json={"reason": REASON}).status_code == 403  # fmt: skip
    r = api2.post(restore, json={"reason": REASON})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ACTIVE"
    assert api2.post(restore, json={"reason": REASON}).status_code == 409
    assert api.login(target).json()["restricted"] is False
    assert api.get(f"{BASE}/me/projects").status_code == 200
    audit = _sql(migration_url, "SELECT action FROM audit_log WHERE entity_id = :u AND action "
                                "LIKE 'user.%' ORDER BY seq", u=target.user_id)  # fmt: skip
    assert [a[0] for a in audit][-3:] == ["user.sanction", "user.sanction_lifted", "user.restore"]


def test_inviting_an_admin_answers_the_same_for_a_known_address(
    api: Api, api2: Api, migration_url: str
) -> None:
    known = api.seed("CLIENT")
    admin = api2.sign_in_as("ADMIN")
    new = f"admin-{uuid.uuid4().hex[:10]}@example.com"
    body = {"email": new, "display_name": "Tahmid Rahman"}
    r = api2.post(f"{BASE}/admin/admins", json=body)
    assert (r.status_code, _code(r)) == (403, "STEP_UP_REQUIRED")
    _step_up(api2, admin)
    for bad in ({**body, "email": "not-an-email"}, {**body, "display_name": ""},
                {**body, "role": "ADMIN"}):  # fmt: skip
        assert api2.post(f"{BASE}/admin/admins", json=bad).status_code == 422, bad
    first = api2.post(f"{BASE}/admin/admins", json=body)
    assert first.status_code == 202, first.text
    same = api2.post(f"{BASE}/admin/admins", json={**body, "email": known.email})
    assert (same.status_code, same.json()) == (202, first.json())
    role = _sql(migration_url, "SELECT role::text FROM users WHERE email = :e", e=new)[0][0]
    assert role == "ADMIN"
    known_role = _sql(migration_url, "SELECT role::text FROM users WHERE email = :e",
                      e=known.email)[0][0]  # fmt: skip
    assert known_role == "CLIENT"  # an existing account is never turned into an admin
    invites = _sql(migration_url, "SELECT count(*) FROM email_outbox WHERE to_email = :e AND "
                                  "template = 'admin_invite'", e=new)[0][0]  # fmt: skip
    assert invites == 1


def test_a_certificate_is_verified_once_and_a_rejection_needs_a_reason(api: Api, api2: Api) -> None:
    api.sign_in_as("DEVELOPER")
    r = api.post(
        f"{BASE}/me/certificates",
        data={"title": "AWS Cloud Practitioner", "issuer": "Amazon"},
        files={"file": ("cert.pdf", pdf(), "application/pdf")},
    )
    assert r.status_code == 201, r.text
    cert = r.json()["id"]
    assert api.post(f"{BASE}/admin/certificates/{cert}/verify", json={}).status_code == 404

    api2.sign_in_as("ADMIN")  # no step-up: verification isn't on §14.4's list
    queue = api2.get(f"{BASE}/admin/verifications", params={"kind": "CERTIFICATE"}).json()
    assert cert in {i["id"] for i in queue["items"]}
    assert queue["pending"] >= 1
    assert api2.get(f"{BASE}/admin/verifications", params={"kind": "DIPLOMA"}).status_code == 422
    no_reason = api2.post(f"{BASE}/admin/certificates/{cert}/reject", json={})
    assert no_reason.status_code == 422
    short = api2.post(f"{BASE}/admin/certificates/{cert}/reject", json={"reason": "x" * 19})
    assert short.status_code == 422
    ok = api2.post(f"{BASE}/admin/certificates/{cert}/verify", json={})
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "VERIFIED"
    again = api2.post(f"{BASE}/admin/certificates/{cert}/reject", json={"reason": REASON})
    assert again.status_code == 409
    assert api.get(f"{BASE}/me/certificates").json()[0]["status"] == "VERIFIED"
    unknown = api2.post(f"{BASE}/admin/external-reviews/{uuid.uuid4()}/verify", json={})
    assert unknown.status_code == 404


@pytest.mark.parametrize("path", ["/admin/users", "/admin/projects", "/admin/disputes"])
@pytest.mark.parametrize("q", ["\x00", "a\x00b", "line\nbreak", "\x7f"])
def test_admin_search_text_with_a_control_character_is_refused_not_a_500(
    api: Api, path: str, q: str
) -> None:
    """Fuzzing found `GET /admin/users?q=%00` and `/admin/projects?q=%00` ending in a 500:
    Postgres rejects a NUL in the ILIKE pattern. A control character can never match a name,
    email, phone or title, so the search text refuses it with a 422 like the audit filter."""
    api.sign_in_as("ADMIN")
    r = api.get(f"{BASE}{path}", params={"q": q})
    assert r.status_code == 422, r.text
    assert api.get(f"{BASE}{path}", params={"q": "plain text"}).status_code == 200
