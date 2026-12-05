"""Platform settings through the admin API (spec §6.2, §13.5 screen 54, §14.13 row 12; D277).
Each save here writes the active values back unchanged, so the shared database's settings stay
as they were.

Covered: 404 for everyone else; the ETag is the version; saving needs a step-up, then If-Match
(428 without it, 422 when it isn't a version), a reason of 20–2000 and valid values (per-field
422 INVALID_SETTINGS, nothing stored); a stale If-Match is 409 VERSION_CONFLICT; two concurrent
saves from the same version leave exactly one new version; history lists it newest first with
its reason; the diff names changed keys only (none between identical versions) and 404s an
unknown version; one audit entry per save.

Modules driven: `app/api/v1/admin_settings.py`, `app/services/admin_settings.py`,
`app/services/platform_settings.py`.
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any

import pytest

from app.core.errors import DomainError
from app.db.context import DbContext
from app.db.session import open_session
from app.services import platform_settings
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.test_disputes_api import _step_up

pytestmark = [pytest.mark.security, pytest.mark.api]
REASON = "Written back unchanged by the settings API test."


def test_saving_settings_needs_step_up_if_match_a_reason_and_valid_values(
    api: Api, api2: Api, migration_url: str
) -> None:
    api.sign_in_as("CLIENT")
    assert api.get(f"{BASE}/admin/settings").status_code == 404
    assert api.put(f"{BASE}/admin/settings", json={"values": {}, "reason": REASON}).status_code \
        == 404  # fmt: skip

    admin = api2.sign_in_as("ADMIN")
    got = api2.get(f"{BASE}/admin/settings")
    assert got.status_code == 200
    version, values = got.json()["version"], got.json()["values"]
    assert got.headers["ETag"] == f'"{version}"'
    url = f"{BASE}/admin/settings"
    body = {"values": values, "reason": REASON}
    r = api2.put(url, json=body, headers={"If-Match": f'"{version}"'})
    assert (r.status_code, _code(r)) == (403, "STEP_UP_REQUIRED")
    _step_up(api2, admin)
    r = api2.put(url, json=body)
    assert (r.status_code, _code(r)) == (428, "PRECONDITION_REQUIRED")
    assert api2.put(url, json=body, headers={"If-Match": "seven"}).status_code == 422
    for bad in ({**body, "reason": "x" * 19}, {**body, "reason": "x" * 2001}, {"values": values},
                {**body, "extra": 1}):  # fmt: skip
        assert api2.put(url, json=bad, headers={"If-Match": str(version)}).status_code == 422
    broken = copy.deepcopy(values)
    broken["alerts"]["auto_approval_spike"] = 0
    r = api2.put(url, json={**body, "values": broken}, headers={"If-Match": str(version)})
    assert (r.status_code, _code(r)) == (422, "INVALID_SETTINGS")
    assert "alerts.auto_approval_spike" in r.json()["error"]["fields"]
    assert api2.get(url).json()["version"] == version  # nothing stored

    saved = api2.put(url, json=body, headers={"If-Match": f'W/"{version}"'})
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == version + 1
    assert saved.headers["ETag"] == f'"{version + 1}"'
    stale = api2.put(url, json=body, headers={"If-Match": str(version)})
    assert (stale.status_code, _code(stale)) == (409, "VERSION_CONFLICT")

    hist = api2.get(f"{BASE}/admin/settings/history").json()
    assert (hist["items"][0]["version"], hist["items"][0]["reason"]) == (version + 1, REASON)
    same = api2.get(f"{BASE}/admin/settings/diff", params={"a": version, "b": version + 1})
    assert same.json()["changes"] == []
    assert api2.get(f"{BASE}/admin/settings/diff",
                    params={"a": version, "b": 999_999}).status_code == 404  # fmt: skip
    assert api2.get(f"{BASE}/admin/settings/diff", params={"a": 0, "b": 1}).status_code == 422
    audit = _sql(migration_url, "SELECT count(*) FROM audit_log WHERE action = 'settings.update' "
                                "AND entity_id = :v", v=str(version + 1))[0][0]  # fmt: skip
    assert audit == 1


async def _save(values: dict[str, Any], expected: int) -> str:
    async with open_session(DbContext.system(), job=True) as db:
        try:
            await platform_settings.create_version(
                db, values, reason=REASON, changed_by=None, expected_version=expected
            )
            await db.commit()
        except DomainError as exc:
            return str(exc.code)
    return "OK"


async def _both(values: dict[str, Any], expected: int) -> list[str]:
    return list(await asyncio.gather(_save(values, expected), _save(values, expected)))


async def _active() -> tuple[int, dict[str, Any]]:
    async with open_session(DbContext.system(), job=True) as db:
        version, values = await platform_settings.get_active(db)
        return version, values.model_dump(mode="json")


def test_two_concurrent_saves_from_one_version_leave_one() -> None:
    version, values = _job(_active())
    assert sorted(_job(_both(values, version))) == ["OK", "VERSION_CONFLICT"]
    assert _job(_active())[0] == version + 1
