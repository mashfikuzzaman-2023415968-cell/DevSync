"""Admin route edges schemathesis found in gate attempt p12c (D307 item 5).
Covered: a control character in the audit `entity_id` filter is 422 on the page and the CSV
(it was a 500 from Postgres); Phase 12's fixed paths are not shadowed by an older `{id}` route,
so an unlisted method is 405 (not a CSRF 403) and `Allow` lists only the real methods.
Modules driven: `app/api/v1/admin_audit.py`, `app/api/v1/admin_assessments.py`,
`app/api/v1/admin_money.py`.
"""

from __future__ import annotations

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE

pytestmark = [pytest.mark.security, pytest.mark.api]


def test_a_control_character_in_the_audit_filter_is_422(api: Api) -> None:
    api.sign_in_as("ADMIN")
    for path in ("/admin/audit", "/admin/audit.csv"):
        for bad in ("a\x00b", "line\nbreak", "\x7f"):
            r = api.get(f"{BASE}{path}", params={"entity_id": bad})
            assert r.status_code == 422, (path, repr(bad), r.text)
        assert api.get(f"{BASE}{path}", params={"entity_id": "page-1"}).status_code == 200


def test_fixed_admin_paths_are_not_taken_for_ids(api: Api) -> None:
    api.sign_in_as("ADMIN")
    r = api.patch(f"{BASE}/admin/question-bank/import", json={})
    assert r.status_code == 405, r.text
    r = api.client.options(f"{BASE}/admin/reputation/recalculate")
    assert r.status_code == 405
    assert "GET" not in r.headers.get("allow", "")
    # A real id still reaches the id routes (unknown here, so 404 from the service).
    zero = "00000000-0000-0000-0000-000000000000"
    assert api.get(f"{BASE}/admin/reputation/{zero}").status_code == 404
