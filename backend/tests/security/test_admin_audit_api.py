"""The audit log through the admin API (spec §7.1, §13.5 screen 55, §14.11, §14.13 row 12; D278).

Covered: 404 for everyone else; Phase 12 entries read back intact (ids in `entity_id`, short
values in `after`, nothing masked that shouldn't be); filters by action prefix, actor, entity and
whole Asia/Dhaka days (bad values 422); newest first with a `seq` cursor; secret-looking values
stay masked on the way out; the CSV has the same rows with formula-looking cells neutralised;
the chain check reports intact with the row count.

Modules driven: `app/api/v1/admin_audit.py`, `app/services/admin_audit.py`.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timedelta

import pytest

from app.core.audit import write_audit
from app.core.clock import DISPLAY_TZ
from app.db.context import DbContext
from app.db.session import open_session
from tests.helpers import Api
from tests.security.formation_world import BASE, _job
from tests.security.sanction_world import suspension
from tests.security.test_disputes_api import _step_up

pytestmark = [pytest.mark.security, pytest.mark.api]
REASON = "Repeated abusive messages to teammates after two warnings."


async def _write(entity: str, after: dict[str, object]) -> None:
    async with open_session(DbContext.system(), job=True) as db:
        await write_audit(db, action="test.audit", entity_type="test", entity_id=entity,
                          after=after)  # fmt: skip
        await db.commit()


async def _write_many(count: int) -> None:
    async with open_session(DbContext.system(), job=True) as db:
        for n in range(count):
            await write_audit(db, action="test.audit", entity_type="test", entity_id=f"page-{n}",
                              after={"n": n})  # fmt: skip
        await db.commit()


def test_phase_12_entries_read_back_intact_and_filter(api: Api, api2: Api) -> None:
    target = api.sign_in_as("DEVELOPER")
    assert api.get(f"{BASE}/admin/audit").status_code == 404
    assert api.get(f"{BASE}/admin/audit/verify").status_code == 404

    admin = api2.sign_in_as("ADMIN")
    _step_up(api2, admin)
    r = api2.post(f"{BASE}/admin/users/{target.user_id}/suspend", json=suspension())
    assert r.status_code == 200, r.text
    page = api2.get(f"{BASE}/admin/audit", params={"entity_id": target.user_id,
                                                    "action": "user."}).json()  # fmt: skip
    [entry] = [e for e in page["items"] if e["action"] == "user.sanction"]
    assert (entry["entity_type"], entry["entity_id"], entry["actor_id"], entry["actor_role"]) == (
        "user", target.user_id, admin.user_id, "ADMIN")  # fmt: skip
    assert entry["after"]["status"] == "SUSPENDED"  # short values are kept as they are
    by_actor = api2.get(f"{BASE}/admin/audit", params={"actor_id": admin.user_id}).json()
    assert entry["seq"] in {e["seq"] for e in by_actor["items"]}

    today = datetime.now(DISPLAY_TZ).date()
    day = {"entity_id": target.user_id, "from": today.isoformat(), "to": today.isoformat()}
    one_day = api2.get(f"{BASE}/admin/audit", params=day).json()
    assert entry["seq"] in {e["seq"] for e in one_day["items"]}
    tomorrow = (today + timedelta(days=1)).isoformat()
    later = api2.get(f"{BASE}/admin/audit", params={"entity_id": target.user_id, "from": tomorrow})
    assert later.json()["items"] == []
    for bad in ({"action": "DROP TABLE"}, {"actor_id": "nobody"}, {"from": "2026-02-30"},
                {"cursor": "0"}, {"entity_type": "Users"}):  # fmt: skip
        assert api2.get(f"{BASE}/admin/audit", params=bad).status_code == 422, bad
    assert api2.get(f"{BASE}/admin/audit", params={"page": "2"}).status_code == 400

    # Newest first; the cursor continues strictly older (51 own rows: a second page whatever
    # ran before).
    _job(_write_many(51))
    first = api2.get(f"{BASE}/admin/audit").json()
    seqs = [e["seq"] for e in first["items"]]
    assert seqs == sorted(seqs, reverse=True)
    assert len(seqs) == 50
    older = api2.get(f"{BASE}/admin/audit", params={"cursor": first["next_cursor"]}).json()
    assert max(e["seq"] for e in older["items"]) < min(seqs)

    check = api2.get(f"{BASE}/admin/audit/verify").json()
    assert (check["intact"], check["first_broken_seq"]) == (True, None)
    assert check["rows"] >= len(seqs)


def test_masked_values_stay_masked_and_the_csv_is_spreadsheet_safe(api2: Api) -> None:
    entity = str(uuid.uuid4())
    _job(_write(entity, {"note": "=HYPERLINK(\"http://x\")", "password": "hunter2",
                         "token": "a" * 40}))  # fmt: skip
    api2.sign_in_as("ADMIN")
    [entry] = api2.get(f"{BASE}/admin/audit", params={"entity_id": entity}).json()["items"]
    assert entry["after"]["password"] != "hunter2"
    assert entry["after"]["token"] != "a" * 40
    r = api2.get(f"{BASE}/admin/audit.csv", params={"entity_id": entity})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][:3] == ["seq", "at", "action"]
    assert len(rows) == 2
    after_cell = rows[1][8]
    assert "hunter2" not in after_cell
    # Inside JSON text the cell starts with "{", so it stays inert (the prefixing itself is
    # tested in test_money_text.py).
    assert "=HYPERLINK" in after_cell
    assert not after_cell.startswith(("=", "+", "-", "@"))
