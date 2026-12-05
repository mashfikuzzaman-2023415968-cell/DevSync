"""Self-dealing excluded in Algorithm 1 (spec §9.14, decision 9; D273).

Covered: a bidder an OPEN `SELF_DEALING` flag names with the client still passes `no_conflict`
(nothing is decided yet); once an admin confirms the flag the same bid fails it, in the
developer's preview and in the client's view of the bids; the same flag doesn't touch another
client's project.

Modules driven: `app/services/bids.py`, `app/services/integrity.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from app.db.context import DbContext
from app.db.session import open_session
from app.models.reviews import FlagRule
from app.services import integrity
from tests.helpers import Api
from tests.security.formation_world import _job
from tests.security.test_bids import _bid_body, _bidder, _publish_project

pytestmark = [pytest.mark.security, pytest.mark.api]
REASON = "The client and the bidder share a device and a phone."


async def _raise(client: str, dev: str) -> uuid.UUID:
    async with open_session(DbContext.system(), job=True) as db:
        fid, _new = await integrity.upsert_flag(
            db, FlagRule.SELF_DEALING, "USER", [uuid.UUID(client), uuid.UUID(dev)],
            {"device": True}, now=datetime.now(UTC), tell_admins=False,
        )  # fmt: skip
        await db.commit()
    return fid


def _conflict_ok(api: Api, pid: str, slot_id: str) -> tuple[bool, Any]:
    r = api.post(f"/api/v1/projects/{pid}/bids/eligibility", json=_bid_body(slot_id))
    assert r.status_code == 200, r.text
    check = next(c for c in r.json()["checks"] if c["name"] == "no_conflict")
    return bool(check["ok"]), r.json()


def test_a_confirmed_self_dealing_flag_makes_the_bid_ineligible(api: Api) -> None:
    client = api.sign_in_as("CLIENT")
    pid, slot_id = _publish_project(api)
    other_client = api.sign_in_as("CLIENT")
    other_pid, other_slot = _publish_project(api)
    dev = _bidder(api, pid, slot_id)
    api.qualify_for_slot(dev, other_pid, other_slot, api.get("/api/v1/skills").json()[0]["name"])
    assert _conflict_ok(api, pid, slot_id)[0]

    flag = _job(_raise(client.user_id, dev.user_id))
    assert _conflict_ok(api, pid, slot_id)[0], "an open flag decides nothing"

    admin = uuid.UUID(api.seed("ADMIN").user_id)
    _job(integrity.confirm_flag(flag, REASON, admin, datetime.now(UTC), sanction=False))
    ok, body = _conflict_ok(api, pid, slot_id)
    assert not ok
    assert body["eligible"] is False
    assert api.post(f"/api/v1/projects/{pid}/bids", json=_bid_body(slot_id)).status_code == 201
    # Another client's project: the flag doesn't name them.
    assert _conflict_ok(api, other_pid, other_slot)[0]

    api.login(client)
    bids = api.get(f"/api/v1/projects/{pid}/bids").json()["bids"]
    mine = next(b for b in bids if b["developer_id"] == dev.user_id)
    assert mine["eligible"] is False
    assert other_client.user_id != client.user_id
