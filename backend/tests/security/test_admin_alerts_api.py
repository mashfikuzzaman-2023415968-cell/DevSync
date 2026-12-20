"""Platform alerts through the API and the housekeeping job (spec §7.7, §13.5 screen 48; D190,
D274).

Covered: the admin area is 404 for everyone else; one open alert per (type, entity), a repeat
refreshes it; the queue puts open ones first, critical before medium, and filters by status,
severity, type and dates (unknown values 422, a broken cursor 400); the detail links to what it
is about; resolving needs a reason of 20–2000 (19 and 2001 refused) and happens once (409), and
is audited; `admin.housekeeping` raises `dispute.unresolved` for a dispute open more than 7 days,
once, however often it runs, and is scheduled hourly.

Modules driven: `app/services/admin_alerts.py`, `app/api/v1/admin_alerts.py`,
`app/jobs/money_jobs.py`, `app/jobs/scheduler.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.clock import DISPLAY_TZ
from app.core.money_types import OPEN_DISPUTES, AlertSeverity
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs import scheduler
from app.models.money import Dispute, PlatformAlert
from app.services import admin_alerts
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql

pytestmark = [pytest.mark.security, pytest.mark.api]
REASON = "Checked the ledger by hand; the entry was posted twice by a retry."


async def _raise(type_: str, severity: AlertSeverity, entity: uuid.UUID) -> tuple[str, bool]:
    async with open_session(DbContext.system(), job=True) as db:
        alert, created = await admin_alerts.raise_alert(
            db, type_=type_, severity=severity, entity_type="dispute", entity_id=entity,
            message="Test alert.", details={"n": 1}, now=datetime.now(UTC),
        )  # fmt: skip
        await db.commit()
        return str(alert.id), created


def _ids(api: Api, params: dict[str, str]) -> list[str]:
    out: list[str] = []
    cursor = None
    for _page in range(400):
        r = api.get(f"{BASE}/admin/alerts", params={**params, **({"cursor": cursor} if cursor
                                                                  else {})})  # fmt: skip
        assert r.status_code == 200, r.text
        out += [i["id"] for i in r.json()["items"]]
        cursor = r.json()["next_cursor"]
        if cursor is None:
            break
    return out


def test_alerts_are_listed_open_first_by_severity_and_resolved_once(
    api: Api, api2: Api, migration_url: str
) -> None:
    entity = uuid.uuid4()
    medium, new = _job(_raise("test.medium", AlertSeverity.MEDIUM, entity))
    assert new
    assert _job(_raise("test.medium", AlertSeverity.MEDIUM, entity)) == (medium, False)
    critical, _n = _job(_raise("test.critical", AlertSeverity.CRITICAL, entity))

    api.sign_in_as("DEVELOPER")
    assert api.get(f"{BASE}/admin/alerts").status_code == 404
    assert api.get(f"{BASE}/admin/alerts/{medium}").status_code == 404

    api2.sign_in_as("ADMIN")
    order = _ids(api2, {"status": "OPEN"})
    assert order.index(critical) < order.index(medium)  # critical before medium
    assert _ids(api2, {"type": "test.medium", "severity": "MEDIUM", "status": "OPEN"})[:1] == [
        medium]  # fmt: skip
    for bad in ({"severity": "URGENT"}, {"status": "GONE"}, {"type": "Bad Type"},
                {"from": "yesterday"}):  # fmt: skip
        assert api2.get(f"{BASE}/admin/alerts", params=bad).status_code == 422, bad
    assert api2.get(f"{BASE}/admin/alerts", params={"cursor": "%%%"}).status_code == 400
    today_in_dhaka = datetime.now(DISPLAY_TZ).date()
    tomorrow = (today_in_dhaka + timedelta(days=1)).isoformat()
    assert medium not in _ids(api2, {"from": tomorrow})
    today = today_in_dhaka.isoformat()
    assert medium in _ids(api2, {"from": today, "to": today, "type": "test.medium"})
    assert api2.get(f"{BASE}/admin/alerts", params={"from": "2026-13-01"}).status_code == 422

    detail = api2.get(f"{BASE}/admin/alerts/{medium}").json()
    assert detail["link"] == f"/admin/disputes/{entity}"
    assert detail["alert"]["status"] == "OPEN"
    url = f"{BASE}/admin/alerts/{medium}/resolve"
    for bad in ({"reason": "x" * 19}, {"reason": "x" * 2001}, {}):
        assert api2.post(url, json=bad).status_code == 422, bad
    done = api2.post(url, json={"reason": REASON})
    assert done.status_code == 200, done.text
    assert (done.json()["alert"]["status"], done.json()["resolution_reason"]) == (
        "RESOLVED", REASON)  # fmt: skip
    again = api2.post(url, json={"reason": REASON})
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    assert medium in _ids(api2, {"status": "RESOLVED", "type": "test.medium"})
    audit = _sql(migration_url, "SELECT count(*) FROM audit_log WHERE action = 'alert.resolve' "
                                "AND entity_id = :a", a=medium)[0][0]  # fmt: skip
    assert audit == 1
    # A later problem of the same kind opens a fresh alert.
    fresh, created = _job(_raise("test.medium", AlertSeverity.MEDIUM, entity))
    assert created
    assert fresh != medium
    assert api2.get(f"{BASE}/admin/alerts/{uuid.uuid4()}").status_code == 404


async def _open_disputes() -> int:
    q = select(func.count()).select_from(Dispute).where(Dispute.status.in_(list(OPEN_DISPUTES)))
    async with open_session(DbContext.system(), job=True) as db:
        return int(await db.scalar(q) or 0)


async def _unresolved_alerts() -> int:
    async with open_session(DbContext.system(), job=True) as db:
        return int(await db.scalar(select(func.count()).select_from(PlatformAlert).where(
            PlatformAlert.type == "dispute.unresolved",
            PlatformAlert.status == "OPEN"))  or 0)  # fmt: skip


def test_housekeeping_raises_one_alert_per_long_open_dispute_however_often_it_runs() -> None:
    if _job(_open_disputes()) == 0:
        pytest.skip("no open dispute on this database")
    later = datetime.now(UTC) + timedelta(days=8)  # every open dispute is now 8+ days old
    first = _job(admin_alerts.housekeeping(later))
    assert first["unresolved_disputes"] >= 1
    count = _job(_unresolved_alerts())
    assert count >= min(first["unresolved_disputes"], 500)
    second = _job(admin_alerts.housekeeping(later))
    assert second["new_alerts"] == 0
    assert _job(_unresolved_alerts()) == count


def test_housekeeping_is_scheduled_hourly() -> None:
    jobs = {j.id: j for j in scheduler.build_scheduler().get_jobs()}
    assert "admin.housekeeping" in jobs
    assert "minute='17'" in str(jobs["admin.housekeeping"].trigger)
