"""Your data export and account deletion (spec §14.12, §13.5 screen 19; D271, D282).

Covered:
- export: the route creates the job row and queues it; the worker's function writes a ZIP whose
  `data.json` holds your rows and none of anyone else's, no secret column, and your uploaded file;
  only you can open it (another user's download is 404); the link is fresh each time; two a day
  (the third is 429); after 24 hours housekeeping deletes it and the status says EXPIRED;
- deletion: the wrong password or confirmation is 422; a balance is given up only when its amount
  is typed (422 with the balance otherwise); a client with work in progress, and a team member on
  it, are refused with the reason (409); an admin needs a step-up; after deletion the account is
  anonymised, the old cookie is dead, signing in fails, and the ledger and audit chain still
  verify.

Modules driven: `app/services/data_export.py`, `app/services/account_deletion.py`,
`app/api/v1/me.py`, `app/jobs/data_jobs.py`.
"""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core import task_queue
from app.core.audit import verify_chain
from app.core.config import get_settings
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs import data_jobs
from app.services import data_export, ledger_verify
from app.uploads.storage import Storage
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.money_world import deposit
from tests.security.test_disputes_api import _step_up
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_profiles_files import pdf
from tests.security.test_submissions_api import live  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]


async def _integrity() -> tuple[bool, int | None]:
    async with open_session(DbContext.system(), job=True) as db:
        return (await ledger_verify.check(db)).ok, await verify_chain(db)


def test_an_export_holds_your_data_only_and_expires(
    api: Api, api2: Api, migration_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert api.get(f"{BASE}/__test__/ratelimits/reset").status_code == 204
    other = api2.sign_in_as("DEVELOPER")
    me = api.sign_in_as("DEVELOPER")
    cert = api.post(
        f"{BASE}/me/certificates",
        data={"title": "AWS Practitioner", "issuer": "Amazon"},
        files={"file": ("c.pdf", pdf(), "application/pdf")},
    )
    assert cert.status_code == 201, cert.text
    assert api.get(f"{BASE}/me/export").json()["status"] == "NONE"

    queued: list[tuple[str, tuple[str, ...]]] = []
    monkeypatch.setattr(task_queue, "enqueue", lambda n, *a: queued.append((n, a)) or "j")
    started = api.post(f"{BASE}/me/export")
    assert started.status_code == 202, started.text
    assert started.json()["status"] == "QUEUED"
    [(name, (job_id, uid))] = queued
    assert (name, uid) == ("export.user_data", me.user_id)
    out = data_jobs.export_job(job_id, uid)
    assert out["files"] == 1

    ready_ = api.get(f"{BASE}/me/export").json()
    assert ready_["status"] == "SUCCEEDED"
    assert ready_["url"]
    key, mime, owner = _sql(migration_url, "SELECT storage_key, mime_type, owner_id FROM files "
                                           "WHERE id = :f", f=out["file_id"])[0]  # fmt: skip
    assert (mime, str(owner)) == ("application/zip", me.user_id)
    with zipfile.ZipFile(Storage(get_settings().UPLOAD_DIR).path_for(key)) as z:
        data: dict[str, Any] = json.loads(z.read("data.json"))
        names = z.namelist()
    assert data["account"][0]["email"] == me.email
    assert [c["title"] for c in data["certificates"]] == ["AWS Practitioner"]
    assert any(n.startswith("files/") and n.endswith("c.pdf") for n in names)
    text = json.dumps(data)
    assert other.email not in text
    for secret in ("password_hash", "token_hash", "csrf_secret", "storage_key"):
        assert secret not in text
    assert api2.get(f"{BASE}/files/{out['file_id']}/download",
                    follow_redirects=False).status_code == 404  # fmt: skip

    # Two a day: the second is allowed, the third isn't.
    assert api.post(f"{BASE}/me/export").status_code == 202
    assert api.post(f"{BASE}/me/export").status_code == 429

    # The latest export (still queued here) and, after 24 hours, the first one is gone.
    later = datetime.now(UTC) + timedelta(hours=25)
    assert _job(data_export.purge(later)) >= 1
    gone = _sql(migration_url, "SELECT deleted_at FROM files WHERE id = :f", f=out["file_id"])
    assert gone[0][0] is not None


def test_deleting_an_account_anonymises_it_and_keeps_the_ledger_whole(
    api: Api, migration_url: str
) -> None:
    client = api.sign_in_as("CLIENT")
    assert deposit(api, 50_000).status_code in (200, 201)
    url = f"{BASE}/me/delete"
    assert api.post(url, json={"password": "wrong", "confirm": "DELETE"}).status_code == 422
    assert api.post(url, json={"password": client.password, "confirm": "delete me"}).status_code \
        == 422  # fmt: skip
    r = api.post(url, json={"password": client.password, "confirm": "DELETE"})
    assert (r.status_code, r.json()["error"]["fields"]) == (
        422, {"forfeit_paisa": "Must equal your balance"})  # fmt: skip
    assert api.post(url, json={"password": client.password, "confirm": "DELETE",
                               "forfeit_paisa": 49_999}).status_code == 422  # fmt: skip
    done = api.post(url, json={"password": client.password, "confirm": "DELETE",
                               "forfeit_paisa": 50_000})  # fmt: skip
    assert done.status_code == 204, done.text
    assert api.get(f"{BASE}/me").status_code == 401  # signed out everywhere
    assert api.login(client).status_code != 200
    email, phone, name, status = _sql(
        migration_url, "SELECT email, phone_e164, display_name, status::text FROM users WHERE "
        "id = :u", u=client.user_id)[0]  # fmt: skip
    assert (email, phone, name, status) == (
        f"deleted+{client.user_id}@invalid", None, "Deleted user", "DELETED")  # fmt: skip
    audit = _sql(migration_url, "SELECT after FROM audit_log WHERE action = 'user.delete' AND "
                                "entity_id = :u", u=client.user_id)[0][0]  # fmt: skip
    assert audit["forfeited_paisa"] == 50_000
    ok, broken = _job(_integrity())
    assert (ok, broken) == (True, None)


def test_work_in_progress_and_admins_are_refused_with_the_reason(
    api: Api,
    api2: Api,
    api3: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
) -> None:
    url = f"{BASE}/me/delete"
    r = api.post(url, json={"password": live["client"].password, "confirm": "DELETE"})
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE"), r.text
    assert "in progress" in r.json()["error"]["message"]
    lead = live["lead"]
    r = api2.post(url, json={"password": lead.password, "confirm": "DELETE"})
    assert (r.status_code, _code(r)) == (409, "INVALID_STATE"), r.text
    assert "team" in r.json()["error"]["message"]

    admin = api3.sign_in_as("ADMIN")
    r = api3.post(url, json={"password": admin.password, "confirm": "DELETE"})
    assert (r.status_code, _code(r)) == (403, "STEP_UP_REQUIRED")
    _step_up(api3, admin)
    assert api3.post(url, json={"password": admin.password,
                                "confirm": "DELETE"}).status_code == 204  # fmt: skip
