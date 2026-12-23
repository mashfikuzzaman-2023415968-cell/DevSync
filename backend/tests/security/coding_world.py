"""Shared helpers for the coding tests (not a test module): challenges made through the admin API,
and the jobs run here, because the test stack has no worker."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest

from app.core import task_queue
from app.core.clock import get_clock
from app.services import admin_challenges
from tests.helpers import Api
from tests.security.formation_world import BASE, _job, _sql

ADMIN = f"{BASE}/admin/coding-challenges"
PYTHON = 71


def case_list(tag: str, samples: int = 2, hidden: int = 4) -> list[dict[str, Any]]:
    """`tag` marks every hidden value, so a test can search any output for it."""
    return [
        {"stdin": f"{kind}-in-{tag}-{i}\n", "expected_stdout": f"{kind}-out-{tag}-{i}\n",
         "hidden": kind == "hidden"}
        for kind, n in (("sample", samples), ("hidden", hidden)) for i in range(n)
    ]  # fmt: skip


def new_skill(admin: Api) -> str:
    made = admin.post(
        f"{BASE}/admin/skills", json={"name": f"Code {uuid.uuid4().hex[:8]}", "domain": "BACKEND"}
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def new_challenge(admin: Api, skill: str, purpose: str = "PRACTICE", **over: Any) -> str:
    body = {"skill_id": skill, "title": f"Title-{uuid.uuid4().hex[:8]}",
            "statement_md": "Read a number and print it.", "language_id": PYTHON,
            "starter_code": "# start here\n", "purpose": purpose, **over}  # fmt: skip
    made = admin.post(ADMIN, json=body)
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def verify(cid: str, now: datetime | None = None) -> bool:
    """`coding.verify`, run here."""
    return _job(admin_challenges.verify(uuid.UUID(cid), now or get_clock().now()))


def live_challenge(admin: Api, skill: str, purpose: str = "PRACTICE", *, tag: str = "",
                   samples: int = 2, hidden: int = 4, **over: Any) -> str:  # fmt: skip
    """A verified, active challenge."""
    cid = new_challenge(admin, skill, purpose, **over)
    r = admin.put(
        f"{ADMIN}/{cid}/tests",
        json={"tests": case_list(tag or uuid.uuid4().hex[:8], samples, hidden)},
    )
    assert r.status_code == 200, r.text
    assert (
        admin.put(
            f"{ADMIN}/{cid}/solution", json={"source": f"# reference-{tag}\nprint(input())\n"}
        ).status_code
        == 200
    )
    assert verify(cid)
    on = admin.post(f"{ADMIN}/{cid}/activate")
    assert on.status_code == 200, on.text
    return cid


@pytest.fixture(scope="module", autouse=True)
def skills_turned_off(migrated: str) -> Iterator[None]:
    """Skills are never deleted (D281) and later tests count the active ones, so a module that
    imports this turns off what it added when it ends, as the fuzz tests do (D307)."""
    before = [str(r.id) for r in _sql(migrated, "SELECT id FROM skills WHERE active")]
    yield
    _sql(migrated, "UPDATE skills SET active = false WHERE active AND NOT (id::text = ANY(:ids))",
         ids=before)  # fmt: skip


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """What would have been sent to the worker."""
    sent: list[tuple[str, ...]] = []

    def record(name: str, *args: str) -> str:
        sent.append((name, *args))
        return "rq"

    monkeypatch.setattr(task_queue, "enqueue", record)
    return sent
