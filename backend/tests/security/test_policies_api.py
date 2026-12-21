"""Reading and accepting policies (spec §25.4.1–25.4.4, §14.13 row 14; D368, D369, D399).

Covered: the documents, older versions and the download are public, a draft and an unknown
version are 404; registration needs both boxes and the current versions, and stores three
acceptances with the hash of the words shown, the role items, and the address and browser in the
audit entry only; an outdated version is 409 for a free and a taken email alike; accepting twice
changes nothing; nobody reads another person's acceptances; a material version needs a new
acceptance only once it is in force and can be accepted before; a minor one never does; `/me`
says whether everything is accepted.

Modules driven: `app/services/policies.py`, `app/api/v1/policies.py`, `app/core/policy_texts.py`,
`app/services/auth/registration.py`.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.policy_texts import ACCEPT_POLICY, ROLE_ITEMS, checkbox_sha256
from tests.helpers import POLICY_VERSIONS, STRONG_PASSWORD, Api, unique_email, unique_phone
from tests.security.formation_world import BASE, _code, _sql
from tests.security.policy_world import (
    ACCEPT,
    FAR,
    KINDS,
    draft,
    later_versions,
    publish,
    set_time,
    versions,
)
from tests.security.test_disputes_api import _step_up

__all__ = ["later_versions"]
pytestmark = [pytest.mark.security, pytest.mark.api]


def _register(api: Api, email: str, role: str = "DEVELOPER", **changed: object) -> object:
    return api.post(f"{BASE}/auth/register", json={
        "display_name": "Nadia Rahman", "email": email, "phone": unique_phone(),
        "password": STRONG_PASSWORD, "role": role, "captcha": "test-bypass", **ACCEPT,
        "policy_versions": POLICY_VERSIONS, **changed,
    }, headers={"User-Agent": "Policy test browser"})  # fmt: skip


def test_anyone_reads_and_downloads_the_policies(api: Api) -> None:
    listed = api.get(f"{BASE}/policies").json()
    assert [i["kind"] for i in listed["items"]] == list(KINDS)
    assert all(i["current"] and i["legal_review"] == "PENDING" for i in listed["items"])
    words = {a["role"]: a for a in listed["acceptance"]}
    assert set(words) == {"CLIENT", "DEVELOPER", "ADMIN"}
    assert words["CLIENT"]["policy"] == ACCEPT_POLICY
    assert [i["key"] for i in words["CLIENT"]["items"]] == [k for k, _ in ROLE_ITEMS["CLIENT"]]
    for kind in KINDS:
        doc = api.get(f"{BASE}/policies/{kind}").json()
        assert (doc["version"], doc["current"]) == (1, True)
        assert doc == api.get(f"{BASE}/policies/{kind}/versions/1").json()
        r = api.get(f"{BASE}/policies/{kind}/versions/1/download")
        assert r.status_code == 200
        assert r.headers["content-type"] == "text/plain; charset=utf-8"
        name = f"devsync-{kind.lower().replace('_', '-')}-v1.txt"
        assert r.headers["content-disposition"] == f'attachment; filename="{name}"'
        assert r.text.startswith(f"{doc['title']}\nVersion: 1\nPublished: ")
        assert doc["sha256"] in r.text
        assert "not yet reviewed by a lawyer" in r.text
        for section in doc["sections"]:
            assert f"{section['id']}  {section['heading']}" in r.text
    assert api.get(f"{BASE}/policies/RIGHTS_POLICY/versions/9").status_code == 404
    assert api.get(f"{BASE}/policies/RIGHTS_POLICY/versions/0").status_code == 422
    assert api.get(f"{BASE}/policies/COOKIES").status_code == 422


@pytest.mark.parametrize("role", ["CLIENT", "DEVELOPER"])
def test_registration_stores_what_was_accepted(api: Api, migration_url: str, role: str) -> None:
    email = unique_email()
    assert _register(api, email, role).status_code == 202
    rows = _sql(
        migration_url,
        "SELECT a.kind, a.version, a.role, a.checkbox_text_sha256, a.role_ack_keys, a.user_id "
        "FROM policy_acceptances a JOIN users u ON u.id = a.user_id WHERE u.email = :e "
        "ORDER BY a.kind",
        e=email,
    )
    assert [(r.kind, r.version, r.role) for r in rows] == [(k, 1, role) for k in KINDS]
    assert {r.checkbox_text_sha256 for r in rows} == {checkbox_sha256(role)}
    assert rows[0].role_ack_keys == [k for k, _ in ROLE_ITEMS[role]]
    (audit,) = _sql(
        migration_url,
        "SELECT after, ip FROM audit_log WHERE action = 'policy.accepted' AND entity_id = :u",
        u=str(rows[0].user_id),
    )
    assert audit.after["user_agent"] == "Policy test browser"
    assert audit.after["versions"] == POLICY_VERSIONS


def test_an_outdated_form_is_refused_the_same_for_every_email(api: Api) -> None:
    taken = api.seed("CLIENT").email
    for email in (unique_email(), taken):
        r = _register(api, email, policy_versions=versions(TERMS_OF_USE=2))
        assert (r.status_code, _code(r)) == (409, "POLICY_VERSION_OUTDATED")
        assert r.json()["error"]["versions"] == POLICY_VERSIONS


def test_accepting_after_sign_in(api: Api, api2: Api, migration_url: str) -> None:
    api.sign_in_as("CLIENT", accept_policies=False)
    assert api.get(f"{BASE}/me").json()["policies_accepted"] is False
    status = api.get(f"{BASE}/me/policy-status").json()
    assert (status["satisfied"], status["acceptances"], status["upcoming"]) == (False, [], [])
    assert [(d["kind"], d["version"]) for d in status["required"]] == [(k, 1) for k in KINDS]

    url = f"{BASE}/me/policy-acceptances"
    good = {"versions": POLICY_VERSIONS, **ACCEPT}
    for bad in ({**good, "accept_policy": False}, {**good, "accept_role": False},
                {"versions": POLICY_VERSIONS, "accept_policy": True}, {**good, "user_id": "x"},
                {**good, "versions": {"RIGHTS_POLICY": 1}}):  # fmt: skip
        assert api.post(url, json=bad).status_code == 422
    r = api.post(url, json={**good, "versions": versions(RIGHTS_POLICY=7)})
    assert (r.status_code, _code(r)) == (409, "POLICY_VERSION_OUTDATED")
    assert api.get(f"{BASE}/me/policy-status").json()["satisfied"] is False  # nothing stored

    first = api.post(url, json=good)
    assert first.status_code == 200, first.text
    assert (first.json()["satisfied"], first.json()["required"]) == (True, [])
    assert {(a["kind"], a["version"], a["role"]) for a in first.json()["acceptances"]} == {
        (k, 1, "CLIENT") for k in KINDS
    }
    assert api.post(url, json=good).json() == first.json()  # once, with its first time
    assert api.get(f"{BASE}/me").json()["policies_accepted"] is True
    api2.sign_in_as("CLIENT", accept_policies=False)
    assert api2.get(f"{BASE}/me/policy-status").json()["acceptances"] == []


def test_a_pending_account_can_accept(api: Api) -> None:
    api.sign_in_as("DEVELOPER", verified=False, accept_policies=False)
    r = api.post(f"{BASE}/me/policy-acceptances", json={"versions": POLICY_VERSIONS, **ACCEPT})
    assert (r.status_code, r.json()["satisfied"]) == (200, True)


def test_a_material_version_needs_a_new_acceptance_from_its_effective_date(
    api: Api, api2: Api, api3: Api, later_versions: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = api3.sign_in_as("ADMIN")
    _step_up(api3, admin)
    early, late = api.sign_in_as("CLIENT"), api2.sign_in_as("CLIENT")
    doc = draft(api3)
    assert api.get(f"{BASE}/policies/RIGHTS_POLICY/versions/2").status_code == 404  # a draft
    r = api.post(f"{BASE}/me/policy-acceptances", json={
        "versions": versions(RIGHTS_POLICY=2), **ACCEPT})  # fmt: skip
    assert (r.status_code, _code(r)) == (409, "POLICY_VERSION_OUTDATED")
    assert publish(api3, doc).status_code == 200

    # Published, not in force: readable, listed as upcoming, and version 1 still counts.
    current = api.get(f"{BASE}/policies/RIGHTS_POLICY").json()
    assert (current["version"], current["versions"]) == (1, [2, 1])
    assert api.get(f"{BASE}/policies/RIGHTS_POLICY/versions/2").json()["current"] is False
    status = api.get(f"{BASE}/me/policy-status").json()
    assert status["satisfied"] is True
    assert [(d["kind"], d["version"]) for d in status["upcoming"]] == [("RIGHTS_POLICY", 2)]
    # A new account still accepts the current version.
    assert _register(api3, unique_email()).status_code == 202
    r = _register(api3, unique_email(), policy_versions=versions(RIGHTS_POLICY=2))
    assert _code(r) == "POLICY_VERSION_OUTDATED"

    # One person accepts early.
    r = api.post(f"{BASE}/me/policy-acceptances", json={
        "versions": versions(RIGHTS_POLICY=2), **ACCEPT})  # fmt: skip
    assert (r.status_code, r.json()["upcoming"]) == (200, [])
    assert len(r.json()["acceptances"]) == 4  # the earlier ones are kept

    # From the effective date the other one has to (sessions are long over: sign in again).
    set_time(monkeypatch, FAR - timedelta(seconds=1))
    assert api2.login(late).status_code == 200
    assert api2.get(f"{BASE}/me/policy-status").json()["satisfied"] is True
    set_time(monkeypatch, FAR)
    status = api2.get(f"{BASE}/me/policy-status").json()
    assert [(d["kind"], d["version"]) for d in status["required"]] == [("RIGHTS_POLICY", 2)]
    r = api2.post(f"{BASE}/projects", json={})
    assert (r.status_code, _code(r)) == (403, "POLICY_ACCEPTANCE_REQUIRED")
    assert r.json()["error"]["documents"] == ["RIGHTS_POLICY"]
    assert api2.post(f"{BASE}/projects/{late.user_id}/cancel", json={}).status_code == 403
    assert api.login(early).status_code == 200
    assert api.post(f"{BASE}/projects", json={}).status_code == 422  # past the gate


def test_a_minor_version_needs_no_new_acceptance(
    api: Api, api3: Api, later_versions: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = api3.sign_in_as("ADMIN")
    _step_up(api3, admin)
    user = api.sign_in_as("DEVELOPER")
    assert publish(api3, draft(api3, "PRIVACY_NOTICE"), material=False).status_code == 200
    assert api.get(f"{BASE}/me/policy-status").json()["upcoming"] == []
    set_time(monkeypatch, FAR + timedelta(days=1))
    assert api.login(user).status_code == 200
    assert api.get(f"{BASE}/policies/PRIVACY_NOTICE").json()["version"] == 2
    assert api.get(f"{BASE}/me/policy-status").json()["satisfied"] is True
