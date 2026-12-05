"""Content through the admin API (spec §7.2, §13.2, §13.5 screen 53; D281).

Covered: 404 for everyone else; a skill is created, renamed and deactivated through the
definers (a duplicate name is 409; there is no delete); the question CSV preview lists every
row's problems and writes nothing; an import with any bad row imports nothing (422 with the
report); a clean import adds drafts that stay inactive; a repeat is refused as a duplicate; a
file over 1 MB or without the columns is refused; the export is spreadsheet-safe; coding
challenges are created inactive and edited, never deleted, with their limits checked.

Modules driven: `app/services/admin_content.py`, `app/api/v1/admin_content.py`,
`app/core/question_rules.py`.
"""

from __future__ import annotations

import csv
import io
import uuid

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE, _sql

pytestmark = [pytest.mark.security, pytest.mark.api]
HEADER = (
    "skill,competency,difficulty,text,option_a,option_b,option_c,option_d,correct,explanation\n"
)


def _csv(*rows: str) -> dict[str, tuple[str, bytes, str]]:
    return {"file": ("q.csv", (HEADER + "".join(rows)).encode(), "text/csv")}


def test_skills_are_managed_through_the_definers(api: Api, api2: Api) -> None:
    api.sign_in_as("DEVELOPER")
    assert api.get(f"{BASE}/admin/skills").status_code == 404
    api2.sign_in_as("ADMIN")
    name = f"Skill {uuid.uuid4().hex[:8]}"
    made = api2.post(f"{BASE}/admin/skills", json={"name": name, "domain": "BACKEND"})
    assert made.status_code == 201, made.text
    sid = made.json()["id"]
    assert (made.json()["active"], made.json()["questions"]) == (True, 0)
    dup = api2.post(f"{BASE}/admin/skills", json={"name": name, "domain": "DATA"})
    assert dup.status_code == 409
    for bad in ({"name": "x", "domain": "BACKEND"}, {"name": name, "domain": "COOKING"}):
        assert api2.post(f"{BASE}/admin/skills", json=bad).status_code == 422
    renamed = api2.patch(f"{BASE}/admin/skills/{sid}", json={"name": name + " 2"})
    assert renamed.json()["name"] == name + " 2"
    off = api2.patch(f"{BASE}/admin/skills/{sid}", json={"active": False})
    assert off.json()["active"] is False
    assert api2.patch(f"{BASE}/admin/skills/{uuid.uuid4()}", json={"active": False}).status_code \
        == 404  # fmt: skip
    assert api2.delete(f"{BASE}/admin/skills/{sid}").status_code in (404, 405)


def test_the_question_csv_is_all_or_nothing_and_drafts_stay_inactive(
    api2: Api, migration_url: str
) -> None:
    api2.sign_in_as("ADMIN")
    tag = uuid.uuid4().hex[:8]
    good = (f"React,,2,What does useMemo cache ({tag})?,The value,The component,The props,"
            "The state,A,It keeps a computed value between renders.\n")  # fmt: skip
    bad = f"React,,4,Bad {tag},Same,Same,Other,All of the above,E,\n"
    preview = api2.post(f"{BASE}/admin/question-bank/import/preview", files=_csv(good, bad))
    assert preview.status_code == 200, preview.text
    report = preview.json()
    assert (report["rows"], report["ok"], [p["row"] for p in report["problems"]]) == (2, False, [3])
    errors = " ".join(report["problems"][0]["errors"])
    for expected in ("difficulty", "distinct", "banned", "correct_index"):
        assert expected in errors, errors
    refused = api2.post(f"{BASE}/admin/question-bank/import", files=_csv(good, bad))
    assert refused.status_code == 422
    assert _sql(migration_url, "SELECT count(*) FROM question_bank WHERE text LIKE :t",
                t=f"%({tag})%")[0][0] == 0  # nothing written  # fmt: skip
    done = api2.post(f"{BASE}/admin/question-bank/import", files=_csv(good))
    assert done.status_code == 201, done.text
    assert done.json()["imported"] == 1
    sql = "SELECT status::text, active FROM question_bank WHERE text LIKE :t"
    status, active = _sql(migration_url, sql, t=f"%({tag})%")[0]
    assert (status, active) == ("DRAFT", False)
    again = api2.post(f"{BASE}/admin/question-bank/import/preview", files=_csv(good)).json()
    assert "already has this question" in again["problems"][0]["errors"][0]
    for files in ({"file": ("q.csv", b"x" * (1024 * 1024 + 1), "text/csv")},
                  {"file": ("q.csv", b"skill,text\nReact,hi\n", "text/csv")},
                  {"file": ("q.csv", HEADER.encode(), "text/csv")}):  # fmt: skip
        assert api2.post(f"{BASE}/admin/question-bank/import/preview",
                         files=files).status_code == 422  # fmt: skip

    export = api2.get(f"{BASE}/admin/question-bank.csv")
    assert export.status_code == 200
    rows = list(csv.reader(io.StringIO(export.text)))
    assert rows[0][-2:] == ["status", "active"]
    assert all(not cell.startswith(("=", "+", "-", "@")) for row in rows for cell in row)


def test_coding_challenges_are_metadata_and_stay_inactive(api2: Api) -> None:
    api2.sign_in_as("ADMIN")
    skill = api2.get(f"{BASE}/admin/skills").json()[0]["id"]
    body = {"skill_id": skill, "title": "Debounce an input",
            "statement_md": "Write a hook that debounces a value by a given delay.",
            "language_id": 63}  # fmt: skip
    for bad in ({**body, "time_limit_ms": 50}, {**body, "statement_md": "short"},
                {**body, "active": True}, {**body, "skill_id": str(uuid.uuid4())}):  # fmt: skip
        assert api2.post(f"{BASE}/admin/coding-challenges", json=bad).status_code == 422, bad
    made = api2.post(f"{BASE}/admin/coding-challenges", json=body)
    assert made.status_code == 201, made.text
    cid = made.json()["id"]
    assert made.json()["active"] is False
    edited = api2.patch(f"{BASE}/admin/coding-challenges/{cid}", json={"time_limit_ms": 3000})
    assert (edited.json()["time_limit_ms"], edited.json()["active"]) == (3000, False)
    assert cid in {c["id"] for c in api2.get(f"{BASE}/admin/coding-challenges").json()}
    # No delete: the table has no DELETE grant (0019), so the route doesn't exist.
    assert api2.delete(f"{BASE}/admin/coding-challenges/{cid}").status_code in (404, 405)
