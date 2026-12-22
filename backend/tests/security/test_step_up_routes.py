"""Every route §25.10 protects asks for a fresh step-up before it looks at anything (§14.4, §25.11).

A signed-in admin with two-step sign-in but no fresh code gets STEP_UP_REQUIRED for a valid body and
an id that doesn't exist: the answer comes before the lookup, so it says nothing about the id. The
senior check comes later too, so an ordinary admin gets the same answer."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.policy_gate import FREE
from tests.helpers import Api
from tests.security.formation_world import BASE, _code
from tests.security.money_world import key
from tests.security.sanction_world import GROUNDS, REASON, sanction, suspension
from tests.security.test_authz_matrix import MATRIX
from tests.security.test_dispute_cases_api import record

pytestmark = [pytest.mark.security, pytest.mark.api]
HIDE = {"report_id": str(uuid.uuid4()), "reason_category": "ABUSE", "reason": REASON}
DECISION = record(str(uuid.uuid4()), outcome={"kind": "REFUND"}, preview_hash="0" * 64)

PROTECTED: list[tuple[str, dict[str, Any]]] = [
    ("/admin/policies/{document_id}/publish",
     {"material": True, "effective_at": "2036-01-01T00:00:00Z"}),
    ("/admin/policies/{document_id}/legal-review", {"note": "Read by a qualified lawyer in May."}),
    ("/admin/disputes/{dispute_id}/decision", DECISION),
    ("/admin/appeals/{appeal_id}/decision", {**DECISION, "result": "MODIFIED"}),
    ("/admin/users/{user_id}/sanctions", sanction("FORMAL_WARNING")),
    ("/admin/users/{user_id}/suspend", suspension()),
    ("/admin/users/{user_id}/restore", {"reason": REASON}),
    ("/admin/sanctions/{sanction_id}/lift", {"reason": REASON}),
    ("/admin/sanction-appeals/{appeal_id}/decision", {"result": "REVERSED", "reason": GROUNDS}),
    ("/admin/users/{user_id}/senior", {"senior": True, "reason": REASON}),
    ("/admin/reports/{report_id}/action",
     {"action": "SANCTION", "note": REASON, "sanction": sanction("FORMAL_WARNING")}),
    ("/admin/reports/{report_id}/action",
     {"action": "HIDE_CONTENT", "note": REASON, "hide_rule": "ABUSE"}),
    ("/admin/reviews/{review_id}/hide-comment", HIDE),
    ("/admin/disputes/{dispute_id}/export",
     {"reason": "Request from the investigating authority, reference 2026/114, received today."}),
    ("/admin/review-responses/{response_id}/hide", HIDE),
]  # fmt: skip


def test_each_protected_route_asks_first(api: Api) -> None:
    api.sign_in_as("ADMIN")
    wrong = []
    for path, body in PROTECTED:
        url = f"{BASE}{path.partition('{')[0]}{uuid.uuid4()}{path.partition('}')[2]}"
        r = api.post(url, json=body, headers=key())
        if (r.status_code, _code(r)) != (403, "STEP_UP_REQUIRED"):
            wrong.append(f"{path} -> {r.status_code} {r.text[:200]}")
    assert not wrong, wrong


@pytest.mark.parametrize("path", sorted({p for p, _ in PROTECTED}))
def test_the_list_names_real_admin_routes_that_need_the_policies(path: str) -> None:
    route = ("POST", f"{BASE}{path}")
    assert route in MATRIX
    assert route not in FREE
