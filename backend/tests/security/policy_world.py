"""Helpers for the policy tests. A version these tests publish takes effect ten years ahead
(§25.16: none may become current on the real clock) and is removed afterwards, because every
test shares one database."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core import clock
from tests.helpers import Api
from tests.security.formation_world import BASE, _sql

FAR = datetime.now(UTC).replace(microsecond=0) + timedelta(days=3650)
KINDS = ("RIGHTS_POLICY", "TERMS_OF_USE", "PRIVACY_NOTICE")
ACCEPT = {"accept_policy": True, "accept_role": True}


def remove_later_versions(url: str) -> None:
    _sql(url, "ALTER TABLE policy_acceptances DISABLE TRIGGER USER")
    _sql(url, "ALTER TABLE policy_documents DISABLE TRIGGER USER")
    _sql(url, "DELETE FROM policy_acceptances WHERE version > 1")
    _sql(url, "DELETE FROM policy_documents WHERE version > 1")
    _sql(url, "ALTER TABLE policy_acceptances ENABLE TRIGGER USER")
    _sql(url, "ALTER TABLE policy_documents ENABLE TRIGGER USER")


@pytest.fixture
def later_versions(migration_url: str) -> Iterator[str]:
    remove_later_versions(migration_url)
    yield migration_url
    remove_later_versions(migration_url)


def set_time(monkeypatch: pytest.MonkeyPatch, at: datetime) -> None:
    monkeypatch.setattr(clock, "_clock", clock.FrozenClock(at))


def versions(**changed: int) -> dict[str, int]:
    return {**dict.fromkeys(KINDS, 1), **changed}


def draft(admin: Api, kind: str = "RIGHTS_POLICY", *, note: str = "Clearer wording.") -> Any:
    """A saved draft whose text differs from the version before it."""
    r = admin.post(f"{BASE}/admin/policies", json={"kind": kind})
    assert r.status_code == 201, r.text
    doc = r.json()
    extra = {"id": "99", "heading": "Added", "blocks": [{"type": "p", "text": note}]}
    kept = [s for s in doc["sections"] if s["id"] != "99"]
    r = admin.patch(f"{BASE}/admin/policies/{doc['id']}", json={
        "title": doc["title"], "sections": [*kept, extra], "summary_of_changes": note,
        "updated_at": doc["updated_at"],
    })  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json()


def publish(admin: Api, doc: Any, *, material: bool = True, at: datetime = FAR) -> Any:
    return admin.post(
        f"{BASE}/admin/policies/{doc['id']}/publish",
        json={"material": material, "effective_at": at.isoformat()},
    )
