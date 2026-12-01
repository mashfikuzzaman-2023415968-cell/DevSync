"""Integrity flags on a real completed project (spec §9.14 rule 6, §9.15; D229, D230, D235,
D251; FR-REV-5).

Covered: an OPEN flag on the client makes their reviews weigh 0 and drops their milestone slots
on the next update, and participants read only "counted at reduced weight while it is being
checked", never a rule or the word flag; a second scan of the same finding refreshes, never
duplicates; `flag_effect` reports before and after without writing anything; dismissing restores
the weights; confirming marks the client a colluder (trust 0) and lists the affected project; a
decided flag can't be decided again and a short reason is refused.

Modules driven: `app/services/integrity.py`.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.db.context import DbContext
from app.db.session import open_session
from app.models.reviews import FlagRule
from app.services import integrity
from tests.helpers import Api
from tests.security.formation_world import BASE, _job, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_reputation_update_api import completed, run_update  # noqa: F401
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.test_team_api import confirmed  # noqa: F401 - fixture

pytestmark = [pytest.mark.security, pytest.mark.api]
REASON = "The repeat pattern is explained by a long-standing contract."


async def _flag(user: str) -> tuple[uuid.UUID, bool]:
    async with open_session(DbContext.system(), job=True) as db:
        out = await integrity.upsert_flag(db, FlagRule.R1, "USER", [uuid.UUID(user)],
                                          {"projects": 3}, now=datetime.now(UTC))  # fmt: skip
        await db.commit()
    return out


def client_weights(url: str, pid: str, client: str) -> list[Decimal]:
    rows = _sql(url, "SELECT weight FROM reviews WHERE project_id = :p AND reviewer_id = :c",
                p=pid, c=client)  # fmt: skip
    return [Decimal(r[0]) for r in rows]


def test_FR_REV_5_an_open_flag_holds_weight_back_neutrally_and_decisions_restore_it(  # noqa: N802
    api: Api,
    api2: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid, client = completed["pid"], completed["client"].user_id
    lead = completed["lead"].user_id
    run_update(api, pid)
    assert all(w > 0 for w in client_weights(migration_url, pid, client))
    flag_id, created = _job(_flag(client))
    assert created
    assert _job(_flag(client)) == (flag_id, False)  # refreshed, not duplicated (D251)
    run_update(api, pid)
    assert client_weights(migration_url, pid, client) == [Decimal(0), Decimal(0)]
    slots = _sql(
        migration_url,
        "SELECT internal_slots FROM reputation_history WHERE project_id = :p "
        "AND developer_id = :d",
        p=pid,
        d=lead,
    )[0][0]
    assert slots == []  # milestone ratings and the review of a flagged client don't count
    seen = api2.get(f"{BASE}/projects/{pid}/reviews").json()["items"]
    from_client = [i for i in seen if i["reviewer"]["id"] == client]
    # The neutral reason, first (a rule-3 reason may follow; never a rule's name).
    assert all(i["weight_reasons"][0] == "Counted at reduced weight while it is being checked."
               for i in from_client)  # fmt: skip
    text = json.dumps(seen).lower()
    for word in ("r1", "flag", "collu", "ring", "self-dealing", "repeat pair"):
        assert word not in text, word
    # The admin's preview: before and after, nothing written.
    effect = _job(integrity.flag_effect(flag_id, datetime.now(UTC)))
    assert {str(e.developer_id) for e in effect} == {lead, completed["other"].user_id}
    status = _sql(migration_url, "SELECT status::text FROM integrity_flags WHERE id = :f",
                  f=flag_id)[0][0]  # fmt: skip
    assert status == "OPEN"
    # Dismissed: the weights come back on the re-run.
    with pytest.raises(Exception, match="20 characters"):
        _job(integrity.dismiss_flag(flag_id, "no", uuid.UUID(client), datetime.now(UTC)))
    projects = _job(integrity.dismiss_flag(flag_id, REASON, uuid.UUID(client), datetime.now(UTC)))
    assert [str(p) for p in projects] == [pid]
    run_update(api, pid)
    assert all(w > 0 for w in client_weights(migration_url, pid, client))
    with pytest.raises(Exception, match="already decided"):
        _job(integrity.confirm_flag(flag_id, REASON, uuid.UUID(client), datetime.now(UTC)))


def test_confirming_a_collusion_flag_makes_the_trust_zero(
    api: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    pid, client = completed["pid"], completed["client"].user_id
    flag_id, _new = _job(_flag(client))
    projects = _job(integrity.confirm_flag(flag_id, REASON, uuid.UUID(client), datetime.now(UTC),
                                           sanction=True))  # fmt: skip
    assert [str(p) for p in projects] == [pid]
    run_update(api, pid)
    trust = _sql(migration_url, "SELECT value, components FROM reviewer_trust WHERE user_id = :u",
                 u=client)[0]  # fmt: skip
    assert Decimal(trust[0]) == 0
    assert trust[1]["confirmed_colluder"] is True
    audit = _sql(migration_url, "SELECT count(*) FROM audit_log WHERE entity_id = :f AND "
                                "action = 'integrity.confirm'", f=str(flag_id))[0][0]  # fmt: skip
    assert audit == 1
