"""Policies for admins (screen 57; spec §25.4.1, §25.4.4, §25.10).

Covered: 404 for everyone else; one draft per document, copied from the latest version; the
structured editor's rules (block kinds, unique section numbers, lengths, unknown fields); two
admins editing one draft; publishing needs a step-up, a changed text, a summary, the notice for a
material change, a future date and an order of dates; a published text never changes; the legal
review is recorded once, with a step-up and a note; every step is audited; `policy.notify` tells
each active user once, by email only for a material change, whatever their switches say.

Modules driven: `app/services/admin_policies.py`, `app/api/v1/admin_policies.py`,
`app/jobs/policy_jobs.py`, `app/services/notification_prefs.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.canonical import sha256_hex
from app.services import admin_policies
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.policy_world import FAR, draft, later_versions, publish
from tests.security.test_disputes_api import _step_up

__all__ = ["later_versions"]
pytestmark = [pytest.mark.security, pytest.mark.api]
URL = f"{BASE}/admin/policies"
REVIEW = {"note": "Reviewed by an advocate of the Dhaka bar on 4 January 2027."}


def test_the_area_is_hidden_from_everyone_else(api: Api) -> None:
    some = str(uuid.uuid4())
    for role in (None, "CLIENT", "DEVELOPER"):
        if role:
            api.client.cookies.clear()
            api.sign_in_as(role, accept_policies=False)  # and the gate doesn't give it away
        for method, url in (("GET", URL), ("POST", URL), ("GET", f"{URL}/{some}"),
                            ("PATCH", f"{URL}/{some}"), ("POST", f"{URL}/{some}/publish"),
                            ("POST", f"{URL}/{some}/legal-review")):  # fmt: skip
            assert api.request(method, url, json={}).status_code == 404, (role, method, url)


def test_drafting_and_editing(api: Api, api2: Api, later_versions: str) -> None:
    api.sign_in_as("ADMIN")
    listed = api.get(URL).json()
    assert listed["min_notice_days"] == 14
    first = next(i for i in listed["items"] if i["kind"] == "TERMS_OF_USE")
    assert (first["version"], first["status"], first["current"]) == (1, "PUBLISHED", True)
    assert first["accepted_count"] >= 1

    r = api.post(URL, json={"kind": "TERMS_OF_USE"})
    assert r.status_code == 201, r.text
    doc = r.json()
    source = api.get(f"{BASE}/policies/TERMS_OF_USE").json()
    assert (doc["version"], doc["status"], doc["sections"]) == (2, "DRAFT", source["sections"])
    assert doc == api.get(f"{URL}/{doc['id']}").json()
    r = api.post(URL, json={"kind": "TERMS_OF_USE"})
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")

    para = {"type": "p", "text": "One."}
    body = {"title": doc["title"], "summary_of_changes": "New section.",
            "sections": [{"id": "1", "heading": "One", "blocks": [para]}],
            "updated_at": doc["updated_at"]}  # fmt: skip

    def section(**changed: object) -> dict[str, object]:
        return {**body, "sections": [{"id": "1", "heading": "One", "blocks": [para], **changed}]}

    wrong = [
        section(id="1.a"), section(heading=""), section(heading="x" * 201), section(html="<b>"),
        section(blocks=[{"type": "html", "text": "<b>x</b>"}]),
        section(blocks=[{"type": "p", "text": "x" * 4001}]),
        section(blocks=[{"type": "p", "text": " "}]),
        section(blocks=[{"type": "ul", "items": []}]),
        section(blocks=[{"type": "table", "head": ["A"], "rows": [["1"], ["1", "2"]]}]),
        {**body, "sections": []}, {**body, "sections": body["sections"] * 2},
        {**body, "title": "No"}, {**body, "summary_of_changes": "x" * 1001},
        {**body, "status": "PUBLISHED"}, {**body, "sha256": "0" * 64}, {**body, "version": 9},
    ]  # fmt: skip
    for bad in wrong:
        assert api.patch(f"{URL}/{doc['id']}", json=bad).status_code == 422, str(bad)[:200]
    r = api.patch(f"{URL}/{doc['id']}", json=body)
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["sha256"] == sha256_hex({"title": body["title"], "sections": body["sections"]})
    api2.sign_in_as("ADMIN")
    r = api2.patch(f"{URL}/{doc['id']}", json=body)  # it still has the old `updated_at`
    assert (r.status_code, _code(r)) == (409, "VERSION_CONFLICT")
    assert api.patch(f"{URL}/{uuid.uuid4()}", json=body).status_code == 404


def test_publishing(api: Api, later_versions: str) -> None:
    admin = api.sign_in_as("ADMIN")
    doc = draft(api)
    r = publish(api, doc)
    assert (r.status_code, _code(r)) == (403, "STEP_UP_REQUIRED")
    _step_up(api, admin)
    now = datetime.now(UTC)
    for material, at in ((True, now + timedelta(days=13, hours=23)),
                         (False, now - timedelta(minutes=1))):  # fmt: skip
        r = publish(api, doc, material=material, at=at)
        assert r.status_code == 422
        assert list(r.json()["error"]["fields"]) == ["effective_at"]
    r = publish(api, doc)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["status"], out["material"], out["current"]) == ("PUBLISHED", True, False)
    assert datetime.fromisoformat(out["effective_at"]) == FAR

    # Published: nothing about it changes any more, and the next version can't overtake it.
    r = publish(api, doc)
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")
    r = api.patch(f"{URL}/{doc['id']}", json={
        "title": "Another title", "sections": out["sections"], "updated_at": out["updated_at"],
    })  # fmt: skip
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")
    same = api.post(URL, json={"kind": "RIGHTS_POLICY"}).json()
    assert same["version"] == 3
    r = publish(api, same, at=FAR + timedelta(days=1))
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE")  # nothing changed
    edit = {"title": "A shorter title", "sections": same["sections"],
            "updated_at": same["updated_at"]}  # fmt: skip
    assert api.patch(f"{URL}/{same['id']}", json=edit).status_code == 200
    r = publish(api, same, at=FAR + timedelta(days=1))
    assert list(r.json()["error"]["fields"]) == ["summary_of_changes"]
    latest = api.get(f"{URL}/{same['id']}").json()
    edit |= {"summary_of_changes": "A shorter title.", "updated_at": latest["updated_at"]}
    assert api.patch(f"{URL}/{same['id']}", json=edit).status_code == 200
    r = publish(api, same, material=False, at=FAR - timedelta(days=1))
    assert list(r.json()["error"]["fields"]) == ["effective_at"]

    actions = _sql(
        later_versions,
        "SELECT action, actor_id::text AS actor FROM audit_log WHERE entity_type = "
        "'policy_document' AND entity_id = :d ORDER BY seq",
        d=doc["id"],
    )
    assert [a.action for a in actions] == ["policy.drafted", "policy.edited", "policy.published"]
    assert {a.actor for a in actions} == {admin.user_id}


def test_the_legal_review_is_recorded_once(api: Api, later_versions: str) -> None:
    admin = api.sign_in_as("ADMIN")
    doc = draft(api, "TERMS_OF_USE")
    url = f"{URL}/{doc['id']}/legal-review"
    assert _code(api.post(url, json=REVIEW)) == "STEP_UP_REQUIRED"
    _step_up(api, admin)
    assert _code(api.post(url, json=REVIEW)) == "INVALID_STATE"  # still a draft
    assert publish(api, doc).status_code == 200
    assert api.post(url, json={"note": "By a lawyer."}).status_code == 422
    r = api.post(url, json=REVIEW)
    assert (r.status_code, r.json()["legal_review"]) == (200, "REVIEWED")
    assert _code(api.post(url, json=REVIEW)) == "INVALID_STATE"
    public = api.get(f"{BASE}/policies/TERMS_OF_USE/versions/2").json()
    assert public["legal_review"] == "REVIEWED"
    assert "legal_review_note" not in public  # the note is for admins


def test_everyone_is_told_once(api: Api, api2: Api, later_versions: str) -> None:
    admin = api.sign_in_as("ADMIN")
    _step_up(api, admin)
    user, pending = api2.sign_in_as("CLIENT"), api2.seed("CLIENT", verified=False)
    prefs = f"{BASE}/notification-preferences"
    row = next(i for i in api2.get(prefs).json()["items"] if i["category"] == "policies")
    assert row["always_on"] is True
    off = {"items": [{"category": "policies", "in_app": True, "email": False}]}
    assert api2.put(prefs, json=off).status_code == 422
    # Even a stored switch wouldn't stop it (D416).
    _sql(later_versions, "INSERT INTO notification_preferences (user_id, type, in_app, email) "
         "VALUES (:u, 'policies', false, false)", u=user.user_id)  # fmt: skip
    people = [uuid.UUID(user.user_id), uuid.UUID(pending.user_id)]

    material, minor = draft(api), draft(api, "PRIVACY_NOTICE")
    assert _job(admin_policies.notify_everyone(uuid.UUID(material["id"]))) == {"told": 0}  # draft
    assert publish(api, material).status_code == 200
    assert publish(api, minor, material=False).status_code == 200
    for doc in (material, minor):
        told = _job(admin_policies.notify_everyone(uuid.UUID(doc["id"]), only=people))
        assert told == {"told": 1}
        again = _job(admin_policies.notify_everyone(uuid.UUID(doc["id"]), only=people))
        assert again == {"told": 0}
    items = api2.get(f"{BASE}/notifications").json()["items"]
    found = {i["link_path"]: i["title"] for i in items if i["type"] == "POLICY_UPDATED"}
    day = f"{FAR:%d %B %Y}".lstrip("0")
    assert found == {
        "/policies/rights?version=2": f"Updated policy: review and accept by {day}",
        "/privacy?version=2": "Privacy notice updated",
    }
    mails = _sql(later_versions, "SELECT payload FROM email_outbox WHERE to_email = :e AND "
                 "template = 'policy_updated'", e=user.email)  # fmt: skip
    assert [m.payload["policy"] for m in mails] == ["Rights and dispute policy"]
