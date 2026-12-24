"""Questions with a deadline (§25.5.5; D373, D423).

Covered: a question is due after the agreement's response time and is for the other side; the
client's own post doesn't answer the client's question and any member's post does, once, stamped by
the database; the addressee is told with the deadline; open questions come most urgent first and
leave the list when answered; an ordinary thread has no deadline; nobody sets the times by hand.

Modules driven: `app/services/discussion.py`, `app/api/v1/discussion.py`, migration 0021's
`thread_last_post()`.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from tests.helpers import Api
from tests.security.formation_world import BASE
from tests.security.test_agreements_api import notes
from tests.security.workspace_world import act_as, events, started_project

pytestmark = [pytest.mark.security, pytest.mark.api]


def _ask(api: Api, pid: str, title: str, **extra: Any) -> Any:
    body = {"title": title, "body": "Which one do you prefer?", "kind": "QUESTION", **extra}
    return api.post(f"{BASE}/projects/{pid}/threads", json=body)


def _open(api: Api, pid: str) -> list[str]:
    r = api.get(f"{BASE}/projects/{pid}/questions")
    assert r.status_code == 200, r.text
    return [t["title"] for t in r.json()]


def _post(api: Api, thread_id: str, body: str) -> None:
    r = api.post(f"{BASE}/threads/{thread_id}/posts", json={"body": body})
    assert r.status_code == 201, r.text


def _find(api: Api, pid: str, thread_id: str) -> dict[str, Any]:
    items = api.get(f"{BASE}/projects/{pid}/threads").json()["items"]
    return next(t for t in items if t["id"] == thread_id)


def test_questions_are_due_and_answered_by_the_other_side(api: Api, migration_url: str) -> None:
    w = started_project(api, migration_url)  # signed in as the client
    pid = w["pid"]
    asked = _ask(api, pid, "Payment provider")
    assert asked.status_code == 201, asked.text
    mine = asked.json()
    due, made = (datetime.fromisoformat(mine[k]) for k in ("due_at", "created_at"))
    assert abs(due - made - timedelta(hours=48)) < timedelta(seconds=5)
    assert not mine["for_client"]
    assert notes(migration_url, w["lead"].user_id, "QUESTION_ASKED", pid) == 1
    assert notes(migration_url, w["member"].user_id, "QUESTION_ASKED", pid) == 0
    for extra in ({"due_at": "2030-01-01T00:00:00Z"}, {"answered_at": None}, {"kind": "URGENT"}):
        assert _ask(api, pid, "Another one", **extra).status_code == 422
    plain = _ask(api, pid, "Just a note", kind="GENERAL").json()
    assert (plain["due_at"], plain["answered_at"]) == (None, None)
    _post(api, mine["id"], "To add: cards matter most.")  # the client's own words: no answer
    assert _open(api, pid) == ["Payment provider"]

    act_as(api, w["member"])
    theirs = _ask(api, pid, "Menu photos").json()
    assert theirs["for_client"]
    assert notes(migration_url, w["client"].user_id, "QUESTION_ASKED", pid) == 1
    assert _open(api, pid) == ["Payment provider", "Menu photos"]
    _post(api, mine["id"], "Cards first, then wallets.")
    answered = _find(api, pid, mine["id"])["answered_at"]
    assert answered is not None
    _post(api, mine["id"], "And cash later.")
    assert _find(api, pid, mine["id"])["answered_at"] == answered  # the first answer counts
    assert _open(api, pid) == ["Menu photos"]
    done = events(migration_url, pid, "question.answered")
    assert [e["actor_id"] for e in done] == [w["member"].user_id]
    assert len(events(migration_url, pid, "question.asked")) == 2

    act_as(api, w["outsider"])
    assert api.get(f"{BASE}/projects/{pid}/questions").status_code == 404
