"""A case's evidence (spec §25.9, policy 11.3; D389, D439–D442): the manifest and its hashes, a
tampered record found by "Verify", the lawful-request export, reading logged once a day, and the
texts removed after the retention period while the hashes stay.

api is the client, api2 the lead, api3 an admin. Modules driven: `app/services/case_records.py`,
`app/services/case_manifest.py`, `app/services/case_export.py`, `app/services/retention.py`,
`app/services/dispute_evidence.py`, `app/jobs/evidence_jobs.py`, `app/api/v1/admin_evidence.py`."""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core import task_queue
from app.core.config import get_settings
from app.jobs import evidence_jobs
from app.services import retention
from app.uploads.storage import Storage
from tests.api.test_fair_work_scenarios import Case, opened
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.money_world import key
from tests.security.sanction_world import admin_in
from tests.security.test_dispute_cases_api import case_form, said, view
from tests.security.test_disputes_api import _step_up
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live, submit  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]

REASON = "Request from the investigating authority, reference 2026/114, received today."
VIEWED = (
    "SELECT count(*) FROM audit_log WHERE action = 'dispute.evidence_viewed' AND entity_id = :d"
)


def _case(api: Api, api2: Api, api3: Api, live: dict[str, Any]) -> Case:  # noqa: F811
    mid = live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    case = Case(api, api2, api3, opened(api, case_form(live["pid"], mid)))
    _step_up(api3, case.investigate())
    return case


def test_the_manifest_hashes_every_record_and_verify_finds_a_change(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    case = _case(api, api2, api3, live)
    shown = api3.get(f"{case.at}/manifest")
    assert shown.status_code == 200, shown.text
    items = shown.json()["items"]
    kinds = {i["kind"] for i in items}
    assert {"OPENING", "SNAPSHOT", "STATEMENT", "AGREEMENT"} <= kinds
    assert all(i["sha256"] and len(i["sha256"]) == 64 for i in items)
    snapshots = {i["detail"] for i in items if i["kind"] == "SNAPSHOT"}
    assert {"AGREEMENT", "PAYMENTS"} <= snapshots  # §25.9: both are in every new snapshot

    # Reading the case and its manifest is logged once per admin and day.
    assert api3.get(case.at).status_code == 200
    assert api3.get(f"{case.at}/manifest").status_code == 200
    assert _sql(migration_url, VIEWED, d=case.did)[0][0] == 1

    ok = api3.post(f"{case.at}/verify")
    assert ok.status_code == 200, ok.text
    assert ok.json()["ok"] is True
    assert ok.json()["checked"] == len(items)

    # Someone with database access changes a statement behind the triggers' back.
    statement = next(i for i in items if i["kind"] == "STATEMENT")
    _sql(migration_url, "ALTER TABLE dispute_statements DISABLE TRIGGER USER")
    try:
        _sql(migration_url, "UPDATE dispute_statements SET body = 'I never said that.' "
             "WHERE id = :s", s=statement["id"])  # fmt: skip
    finally:
        _sql(migration_url, "ALTER TABLE dispute_statements ENABLE TRIGGER USER")
    found = api3.post(f"{case.at}/verify").json()
    assert found["ok"] is False
    assert found["mismatches"] == [{"id": statement["id"], "kind": "STATEMENT"}]
    alerts = _sql(migration_url, "SELECT severity::text FROM platform_alerts "
                                 "WHERE type = 'evidence.mismatch' AND entity_id = :d",
                  d=case.did)  # fmt: skip
    assert [a[0] for a in alerts] == ["CRITICAL"]
    # The parties never see the manifest.
    assert api.get(f"{case.at}/manifest").status_code == 404


def test_only_a_senior_admin_exports_a_case_and_the_link_lasts_an_hour(  # noqa: PLR0917
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    case = _case(api, api2, api3, live)
    url = f"{case.at}/export"
    short = api3.post(url, json={"reason": "Too short."}, headers=key())
    assert short.status_code == 422
    refused = api3.post(url, json={"reason": REASON}, headers=key())
    assert (refused.status_code, _code(refused)) == (403, "ROLE_NOT_ALLOWED")
    assert api3.get(url).status_code == 404  # nothing was queued

    queued: list[tuple[str, tuple[str, ...]]] = []
    monkeypatch.setattr(task_queue, "enqueue", lambda n, *a: queued.append((n, a)) or "j")
    admin = admin_in(api3, migration_url, senior=True)
    k = key()
    started = api3.post(url, json={"reason": REASON}, headers=k)
    assert started.status_code == 202, started.text
    assert started.json()["status"] == "QUEUED"
    again = api3.post(url, json={"reason": REASON}, headers=k)  # the same key: the same export
    assert again.json()["id"] == started.json()["id"]
    [(name, (job_id, export_id))] = queued
    assert name == "case.export"
    out = evidence_jobs.export_job(job_id, export_id)
    assert out["skipped"] == 0

    ready_ = api3.get(url).json()
    assert ready_["status"] == "READY"
    assert ready_["download_url"]
    storage_key, owner = _sql(migration_url,
                              "SELECT f.storage_key, f.owner_id FROM case_exports c "
                              "JOIN files f ON f.id = c.file_id WHERE c.id = :e",
                              e=export_id)[0]  # fmt: skip
    assert str(owner) == admin.user_id
    with zipfile.ZipFile(Storage(get_settings().UPLOAD_DIR).path_for(storage_key)) as z:
        names = set(z.namelist())
        data: dict[str, Any] = json.loads(z.read("case.json"))
        manifest = json.loads(z.read("manifest.json"))
    assert {"case.json", "manifest.json", "README.txt"} <= names
    assert data["dispute"]["id"] == case.did
    assert len(data["statements"]) == 2
    assert {m["kind"] for m in manifest} >= {"OPENING", "STATEMENT"}
    audit = _sql(migration_url, "SELECT after->>'reason' FROM audit_log WHERE "
                                "action = 'dispute.exported' AND entity_id = :d",
                 d=case.did)  # fmt: skip
    assert [a[0] for a in audit] == [REASON]

    # After the hour the link is gone, and nobody else ever had one.
    _sql(migration_url, "UPDATE case_exports SET expires_at = now() - interval '1 second' "
                        "WHERE id = :e RETURNING id", e=export_id)  # fmt: skip
    expired = api3.get(url).json()
    assert (expired["status"], expired["download_url"]) == ("EXPIRED", None)
    assert api.get(url).status_code == 404


def test_the_retention_period_removes_texts_but_keeps_the_hashes(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    pid, mid = live["pid"], live["design"]["milestone_id"]
    form = case_form(pid, mid, category="SCOPE", requested_outcome="REVISED_SCOPE")
    did = opened(api, form)
    assert view(api, did)["status"] == "NEGOTIATION"
    assert said(api, did, kind="NEGOTIATION").status_code == 201
    assert api.post(f"{BASE}/disputes/{did}/withdraw", headers=key()).status_code == 200
    admin_in(api3, migration_url, senior=True)
    at = f"{BASE}/admin/disputes/{did}"
    closed = api3.post(f"{at}/close", json={"note": "Withdrawn by the opener; nothing pending."})
    assert closed.status_code == 200, closed.text
    before = {i["id"]: i for i in api3.get(f"{at}/manifest").json()["items"]}

    # Not yet: a case closed today keeps its texts.
    assert api3.get(f"{BASE}/admin/retention/upcoming").json()["years"] == 5
    upcoming = api3.get(f"{BASE}/admin/retention/upcoming").json()["items"]
    assert did not in {i["dispute_id"] for i in upcoming}
    assert said(api, did).status_code == 409

    later = datetime.now(UTC) + timedelta(days=365 * 5 + 2)
    done = _job(retention.purge(later))
    assert done["cases"] >= 1
    assert _job(retention.purge(later))["cases"] == 0  # a rerun finds nothing left to remove
    bodies = _sql(migration_url, "SELECT body, purged_at IS NOT NULL FROM dispute_statements "
                                 "WHERE dispute_id = :d", d=did)  # fmt: skip
    assert bodies
    assert all(tuple(b) == (retention.REMOVED, True) for b in bodies)
    snaps = _sql(migration_url, "SELECT snapshot->>'removed' FROM dispute_evidence "
                                "WHERE dispute_id = :d", d=did)  # fmt: skip
    assert snaps
    assert all(s[0] == retention.REMOVED for s in snaps)
    after = {i["id"]: i for i in api3.get(f"{at}/manifest").json()["items"]}
    assert set(after) == set(before)
    assert all(after[i]["sha256"] == before[i]["sha256"] for i in before)  # the proof stays
    assert any(i["removed"] for i in after.values())
    checked = api3.post(f"{at}/verify").json()
    assert checked["ok"] is True
    assert checked["skipped"] >= len(bodies)
    # The removal is audited, once.
    audited = _sql(migration_url, "SELECT count(*) FROM audit_log WHERE "
                                  "action = 'dispute.retention_purged' AND entity_id = :d",
                   d=did)  # fmt: skip
    assert audited[0][0] == 1


def _closed_case(api: Api, api3: Api, pid: str, mid: str, file_id: str) -> str:
    """A case whose opener attached `file_id`, withdrawn and closed by an admin."""
    form = case_form(pid, mid, category="SCOPE", requested_outcome="REVISED_SCOPE")
    did = opened(api, form)
    r = said(api, did, kind="NEGOTIATION", file_ids=[file_id])
    assert r.status_code == 201, r.text
    assert api.post(f"{BASE}/disputes/{did}/withdraw", headers=key()).status_code == 200
    closed = api3.post(f"{BASE}/admin/disputes/{did}/close",
                       json={"note": "Withdrawn by the opener; nothing pending."})  # fmt: skip
    assert closed.status_code == 200, closed.text
    return did


def test_a_file_another_case_still_uses_survives_the_retention_period(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str,  # noqa: F811
) -> None:  # fmt: skip
    """D465: a case may attach any live file of its project, so two cases can share one. The
    first case's purge keeps the file while the second still needs it; the last purge deletes it."""
    pid, mid = live["pid"], live["design"]["milestone_id"]
    files = {"file": ("proof.txt", b"The five screens and their dates.", "text/plain")}
    up = api.post(f"{BASE}/projects/{pid}/files", files=files)
    assert up.status_code == 201, up.text
    fid = up.json()["id"]
    admin_in(api3, migration_url, senior=True)
    first = _closed_case(api, api3, pid, mid, fid)
    state = "SELECT deleted_at IS NULL, storage_key FROM files WHERE id = :f"

    # The second case uses the same file and is still open when the first one's time is up.
    form = case_form(pid, mid, category="SCOPE", requested_outcome="REVISED_SCOPE")
    second = opened(api, form)
    assert said(api, second, kind="NEGOTIATION", file_ids=[fid]).status_code == 201
    later = datetime.now(UTC) + timedelta(days=365 * 5 + 2)
    done = _job(retention.purge(later))
    assert done["cases"] >= 1
    purged = _sql(migration_url, "SELECT bool_and(purged_at IS NOT NULL) FROM dispute_statements "
                                 "WHERE dispute_id = :d", d=first)  # fmt: skip
    assert purged[0][0] is True  # the first case's texts went
    alive, storage_key = _sql(migration_url, state, f=fid)[0]
    assert alive is True  # ... but not the file the open case still uses
    assert Storage(get_settings().UPLOAD_DIR).path_for(storage_key).exists()

    # Once the second case is closed and its time is up too, the file goes.
    assert api.post(f"{BASE}/disputes/{second}/withdraw", headers=key()).status_code == 200
    closed = api3.post(f"{BASE}/admin/disputes/{second}/close",
                       json={"note": "Withdrawn by the opener; nothing pending."})  # fmt: skip
    assert closed.status_code == 200, closed.text
    assert _job(retention.purge(later))["cases"] >= 1
    alive, storage_key = _sql(migration_url, state, f=fid)[0]
    assert alive is False
    assert not Storage(get_settings().UPLOAD_DIR).path_for(storage_key).exists()


def test_retention_dates_count_whole_years() -> None:
    leap = datetime(2024, 2, 29, 9, 0, tzinfo=UTC)
    assert retention.purge_on(leap, 5) == datetime(2029, 2, 28, 9, 0, tzinfo=UTC)
    assert retention.years_before(datetime(2028, 2, 29, tzinfo=UTC), 1) == datetime(
        2027, 2, 28, tzinfo=UTC
    )
    assert retention.purge_on(datetime(2026, 12, 22, tzinfo=UTC), 5) == datetime(
        2031, 12, 22, tzinfo=UTC
    )
