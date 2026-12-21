"""The test-only routes Phase 12's E2E and demo walkthrough call (D286, D288; D264 item 1: every
test route has an API test that calls it the way the E2E does):

- `POST /__test__/projects/{id}/review-window` skips milestones a dispute decision settled and
  refuses (409) while one is still in dispute; `milestones` caps how many one call moves (1–20);
- `GET /__test__/totp?offset=` gives the step before or after now (a code is single use, so a
  step-up right after a sign-in takes the next step's code), and refuses offsets outside ±1;
- `POST /__test__/step-up/expire` ends a step-up window at once: the next sensitive action is
  403 STEP_UP_REQUIRED again.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pyotp

from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _sql
from tests.security.money_world import key
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live, submit  # noqa: F401

CLAIM = "The delivered screens don't match the agreed designs at all."


def test_the_review_window_route_skips_settled_and_refuses_disputed_milestones(
    api: Api,
    api2: Api,
    api3: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    assert submit(api2, mid).status_code == 201
    opened = api.post(f"{BASE}/__test__/disputes/old", json={
        "category": "MILESTONE_QUALITY", "milestone_id": mid, "claim": CLAIM,
        "requested_outcome": "A refund"})  # fmt: skip
    assert opened.status_code == 201, opened.text
    # Still in dispute: only an admin's decision may move it.
    held = api.post(f"{BASE}/__test__/projects/{live['pid']}/review-window", json={"rating": 5})
    assert (held.status_code, _code(held)) == (409, "INVALID_STATE")
    # Both parties speak, an admin refunds (REFUNDED); the route then finishes the rest.
    did = opened.json()["id"]
    for who in (api, api2):
        said = who.post(f"{BASE}/disputes/{did}/statements", json={"body": "My side of it."})
        assert said.status_code == 201, said.text
    admin = api3
    user = admin.sign_in_as("ADMIN")
    code = pyotp.TOTP(user.totp_secret or "").at(datetime.now(UTC), counter_offset=1)
    assert admin.post(f"{BASE}/auth/step-up", json={"code": code}).status_code == 204
    body = {"outcome": "REFUND", "reason": "The work wasn't delivered as agreed."}
    preview = admin.post(f"{BASE}/admin/disputes/{did}/preview", json=body).json()
    signed = {**body, "preview_hash": preview["preview_hash"]}
    done = admin.post(f"{BASE}/admin/disputes/{did}/resolve", json=signed, headers=key())
    assert done.status_code == 200, done.text
    r = admin.post(f"{BASE}/__test__/projects/{live['pid']}/review-window", json={"rating": 5})
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "REVIEW_WINDOW"}
    rows = _sql(migration_url, "SELECT status::text FROM milestones WHERE project_id = :p",
                p=live["pid"])  # fmt: skip
    assert sorted(r[0] for r in rows) == ["PAID", "REFUNDED"]


def test_the_review_window_route_moves_at_most_the_milestones_asked(
    api: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    """The demo walkthrough finishes a long project one milestone per call (each call stays
    inside the route timeout); 0 and 21 are refused."""
    url = f"{BASE}/__test__/projects/{live['pid']}/review-window"
    for bad in (0, 21, "1", 1.5):
        r = api.post(url, json={"rating": 5, "milestones": bad})
        assert r.status_code == 422, (bad, r.text)
    first = api.post(url, json={"rating": 5, "milestones": 1})
    assert first.status_code == 200, first.text
    assert first.json() == {"status": "IN_PROGRESS"}
    rows = _sql(migration_url, "SELECT status::text FROM milestones WHERE project_id = :p",
                p=live["pid"])  # fmt: skip
    assert sorted(r[0] for r in rows).count("PAID") == 1
    rest = api.post(url, json={"rating": 5, "milestones": 20})
    assert rest.status_code == 200, rest.text
    assert rest.json() == {"status": "REVIEW_WINDOW"}


def test_the_totp_helper_gives_the_step_before_or_after(api: Api) -> None:
    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    now = datetime.now(UTC)
    for offset in (-1, 0, 1):
        r = api.get(f"{BASE}/__test__/totp", params={"secret": secret, "offset": offset})
        assert r.status_code == 200
        allowed = {totp.at(now, counter_offset=offset + d) for d in (-1, 0, 1)}  # step edges
        assert r.json()["code"] in allowed
    for bad in (2, -2, "x"):
        r = api.get(f"{BASE}/__test__/totp", params={"secret": secret, "offset": bad})
        assert r.status_code == 422


def test_the_step_up_expiry_route_ends_the_window_at_once(api: Api) -> None:
    user = api.sign_in_as("ADMIN")
    code = pyotp.TOTP(user.totp_secret or "").at(datetime.now(UTC), counter_offset=1)
    assert api.post(f"{BASE}/auth/step-up", json={"code": code}).status_code == 204
    body = {"outcome": "NO_ACTION", "reason": "A reason of more than twenty characters."}
    unknown = f"{BASE}/admin/disputes/{uuid.uuid4()}/resolve"
    # With the step-up the request reaches the case (404: no such dispute).
    assert (
        api.post(unknown, json={**body, "preview_hash": "0" * 64}, headers=key()).status_code == 404
    )
    r = api.post(f"{BASE}/__test__/step-up/expire", json={"user_id": user.user_id})
    assert r.status_code == 204
    again = api.post(unknown, json={**body, "preview_hash": "0" * 64}, headers=key())
    assert (again.status_code, _code(again)) == (403, "STEP_UP_REQUIRED")
    assert api.post(f"{BASE}/__test__/step-up/expire", json={"user_id": "x"}).status_code == 422
