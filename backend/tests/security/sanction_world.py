"""Bodies and shortcuts for the sanction tests (spec §25.7)."""

from __future__ import annotations

from typing import Any

from app.core.fair_work_types import SANCTION_FACTORS
from tests.helpers import Api, SeededUser
from tests.security.formation_world import BASE, _sql
from tests.security.test_disputes_api import _step_up

REASON = "Repeated insulting messages to two teammates after a formal warning."
GROUNDS = "Both messages were quotes from the client's own text, and I removed them the same day."
FACTORS = dict.fromkeys(SANCTION_FACTORS, "Weighed for this test")


def suspension(**changes: Any) -> dict[str, Any]:
    return {"days": 14, "reason": REASON, "policy_sections": ["10.4"], "factors": FACTORS,
            **changes}  # fmt: skip


def sanction(kind: str, **changes: Any) -> dict[str, Any]:
    """A valid body for its kind."""
    body = suspension(kind=kind, **changes)
    if kind not in ("RESTRICTION", "SUSPENSION"):
        body.pop("days")
    if kind == "RESTRICTION":
        body.setdefault("scopes", ["MESSAGING"])
    return body


def make_senior(url: str, admin: SeededUser) -> None:
    _sql(url, "UPDATE users SET admin_senior = true WHERE id = :u RETURNING id", u=admin.user_id)


def admin_in(api: Api, url: str, *, senior: bool = False) -> SeededUser:
    """An admin signed in with a fresh step-up."""
    api.client.cookies.clear()
    admin = api.sign_in_as("ADMIN")
    if senior:
        make_senior(url, admin)
    _step_up(api, admin)
    return admin


def issue(api: Api, user_id: str, kind: str, **changes: Any) -> dict[str, Any]:
    """Issued by the signed-in admin; returns the newest sanction."""
    r = api.post(f"{BASE}/admin/users/{user_id}/sanctions", json=sanction(kind, **changes))
    assert r.status_code == 201, r.text
    return r.json()["items"][0]  # type: ignore[no-any-return]


def mine(api: Api) -> dict[str, Any]:
    r = api.get(f"{BASE}/me/sanctions")
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def status_of(url: str, user_id: str) -> str:
    return str(_sql(url, "SELECT status::text FROM users WHERE id = :u", u=user_id)[0][0])
