"""A client's public record (spec §25.3; D374–D377, D408, D424): `app/api/v1/clients.py`,
`app/services/client_trust.py`, `app/services/client_reputation.py`,
`app/services/review_responses.py`, `app/schemas/client_trust.py`, `app/jobs/client_trust_jobs.py`.

One project runs through the real services to COMPLETED with two reviews about its client.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.money_types import DisputeCategory, DisputeStatus
from app.jobs import client_trust_jobs
from app.services import client_reputation, client_trust
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.review_world import post_review, review_body, to_review_window
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_reputation_update_api import completed, run_update  # noqa: F401
from tests.security.test_submissions_api import live, submit  # noqa: F401 - fixture
from tests.security.test_team_api import confirmed  # noqa: F401 - fixture
from tests.security.workspace_world import reset_limits

pytestmark = [pytest.mark.security, pytest.mark.api]

ANSWER = "Thank you. The late answers in week two were our fault."


def _refresh(api: Api, client: str, as_of: datetime | None = None) -> None:
    body = {"as_of": as_of.isoformat()} if as_of else {}
    r = api.post(f"{BASE}/__test__/client-trust/{client}/refresh", json=body)
    assert r.status_code == 204, r.text


def _get(api: Api, client: str, what: str = "profile", **params: Any) -> dict[str, Any]:
    r = api.get(f"{BASE}/clients/{client}/{what}", params=params)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _review_of(url: str, pid: str, dev: str) -> str:
    return str(_sql(url, "SELECT id FROM reviews WHERE project_id = :p AND reviewer_id = :d "
                         "AND kind = 'DEV_TO_CLIENT'", p=pid, d=dev)[0][0])  # fmt: skip


def test_the_record_of_a_completed_project(
    api: Api, api2: Api, completed: dict[str, Any], migration_url: str  # noqa: F811
) -> None:  # fmt: skip
    pid, client = completed["pid"], completed["client"].user_id
    before = _get(api2, client)
    assert (before["new_client"], before["stars"]) == (True, None)
    run_update(api, pid)

    p = _get(api2, client)
    assert (p["new_client"], p["completed_projects"], p["review_count"]) == (False, 1, 2)
    assert 1 <= float(p["stars"]) <= 5
    assert set(p["categories"]) == {
        "payment_reliability", "communication", "requirement_clarity", "fairness",
    }  # fmt: skip
    assert all(c["n"] == 2 for c in p["categories"].values())
    assert p["payments"]["late"] == 0
    assert p["payments"]["on_time"] >= 2
    # Two answers would tell each developer what the other said (§25.3.4).
    assert (p["would_work_again_percent"], p["would_work_again_answers"]) == (None, 2)
    assert p["is_you"] is False
    assert _get(api, client)["is_you"] is True
    # The short form and the project page read the same stored stars (D408).
    short = api2.get(f"{BASE}/clients/{client}/reputation").json()
    page = api2.get(f"{BASE}/public/projects/{pid}").json()["client"]
    assert short["rating_display"] == p["stars"] == page["trust"]["stars"]

    records = _get(api2, client, "payment-records")
    [project] = records["items"]
    assert project["project_id"] == pid
    counted = [r for r in project["records"] if r["status"] == "ON_TIME"]
    assert len(counted) == p["payments"]["on_time"]
    assert {r["kind"] for r in counted} <= {"FUNDING", "RELEASE"}

    history = _get(api2, client, "reputation/history")
    assert "Project completed" in [c["reason"] for c in history["changes"]]
    assert history["points"][-1]["completed_projects"] == 1

    # Nothing public holds an amount, or one person's "would work again".
    pages = [p, records, history, _get(api2, client, "reviews")]
    text = json.dumps(pages)
    assert "paisa" not in text
    assert "would_work_again" not in json.dumps(pages[3])
    # The numbers don't move when the job runs again, and no history row is added.
    _refresh(api, client)
    assert _get(api2, client, "reputation/history")["changes"] == history["changes"]
    assert _get(api2, client)["stars"] == p["stars"]

    # A developer has no such page, and neither does an unknown id.
    for target in (completed["lead"].user_id, str(uuid.uuid4())):
        for what in ("profile", "reviews", "payment-records", "reputation/history"):
            assert api2.get(f"{BASE}/clients/{target}/{what}").status_code == 404


def test_reviews_page_and_the_clients_one_response(
    api: Api, api2: Api, api3: Api, completed: dict[str, Any], migration_url: str  # noqa: F811
) -> None:  # fmt: skip
    pid, client = completed["pid"], completed["client"].user_id
    lead = completed["lead"].user_id
    first = _get(api, client, "reviews", limit=1)
    second = _get(api, client, "reviews", limit=1, cursor=first["next_cursor"])
    items = first["items"] + second["items"]
    assert second["next_cursor"] is None
    assert {i["reviewer"]["id"] for i in items} == {lead, completed["other"].user_id}
    assert all(i["can_respond"] and i["response"] is None for i in items)
    assert not any(i["can_respond"] for i in _get(api2, client, "reviews")["items"])
    assert api.get(f"{BASE}/clients/{client}/reviews", params={"cursor": "x"}).status_code == 422

    rid = _review_of(migration_url, pid, lead)
    url = f"{BASE}/reviews/{rid}/response"
    assert api2.post(url, json={"body": ANSWER}).status_code == 403  # its author can't
    for bad in ("Too short.", "x" * 1001):
        assert api.post(url, json={"body": bad}).status_code == 422
    leak = api.post(url, json={"body": "Write to me at owner@example.com about this."})
    assert (leak.status_code, _code(leak)) == (422, "CONTENT_REJECTED")
    assert "owner@example.com" not in leak.text
    assert api.post(url, json={"body": ANSWER, "status": "HIDDEN_BY_ADMIN"}).status_code == 422
    sent = api.post(url, json={"body": ANSWER})
    assert sent.status_code == 201, sent.text
    again = api.post(url, json={"body": ANSWER + " Again."})
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    [shown] = [i for i in _get(api3, client, "reviews")["items"] if i["id"] == rid]
    assert shown["response"]["body"] == ANSWER
    told = _sql(migration_url, "SELECT count(*) FROM notifications WHERE user_id = :u "
                               "AND type = 'REVIEW_RESPONSE'", u=lead)  # fmt: skip
    assert told[0][0] == 1

    # A review about a developer, someone else's review, and one revealed too long ago.
    about_dev = str(_sql(migration_url, "SELECT id FROM reviews WHERE project_id = :p "
                         "AND kind = 'CLIENT_TO_DEV' LIMIT 1", p=pid)[0][0])  # fmt: skip
    assert api.post(f"{BASE}/reviews/{about_dev}/response",
                    json={"body": ANSWER}).status_code == 404  # fmt: skip
    other = _review_of(migration_url, pid, completed["other"].user_id)
    _sql(migration_url, "UPDATE projects SET reviews_revealed_at = now() - interval '31 days' "
                        "WHERE id = :p", p=pid)  # fmt: skip
    late = api.post(f"{BASE}/reviews/{other}/response", json={"body": ANSWER})
    assert (late.status_code, _code(late)) == (409, "INVALID_STATE")
    api3.client.cookies.clear()
    reset_limits(api3)
    api3.sign_in_as("CLIENT")
    assert api3.post(f"{BASE}/reviews/{other}/response", json={"body": ANSWER}).status_code == 404


def test_a_review_with_private_information_is_refused(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], migration_url: str  # noqa: F811
) -> None:  # fmt: skip
    w = to_review_window(api, api2, api3, live, migration_url, ratings=(5, 4))
    client = w["client"].user_id
    body = review_body("DEV_TO_CLIENT", client, 2, comment="Call me on 01712345678 instead.")
    refused = post_review(api2, w["pid"], body)
    assert (refused.status_code, _code(refused)) == (422, "CONTENT_REJECTED")
    assert "01712345678" not in refused.text
    missing = review_body("DEV_TO_CLIENT", client, 2)
    del missing["would_work_again"]
    assert post_review(api2, w["pid"], missing).status_code == 422
    fine = review_body("DEV_TO_CLIENT", client, 2, comment="Answers came late in v2.10.3.",
                       would_work_again=False)  # fmt: skip
    sent = post_review(api2, w["pid"], fine)
    assert sent.status_code == 201, sent.text
    assert "would_work_again" not in sent.text
    stored = _sql(migration_url, "SELECT scores_version, would_work_again FROM reviews "
                                 "WHERE id = :r", r=sent.json()["id"])  # fmt: skip
    assert tuple(stored[0]) == (2, False)


def test_a_waiting_release_turns_late_by_itself(
    api: Api, api2: Api, live: dict[str, Any]  # noqa: F811
) -> None:  # fmt: skip
    """Nobody acts: only the nightly run (here with a later clock) makes the record late."""
    client = live["client"].user_id
    assert submit(api2, live["design"]["milestone_id"]).status_code == 201
    _refresh(api, client)
    waiting = _get(api2, client)["payments"]
    assert (waiting["pending"], waiting["late"]) == (1, 0)
    _refresh(api, client, datetime.now(UTC) + timedelta(days=30))
    late = _get(api2, client)["payments"]
    assert (late["pending"], late["late"]) == (0, 1)
    history = _get(api2, client, "reputation/history")
    assert history["changes"][0]["reason"] == "Payment released late"
    # A running project's milestone names stay with its team.
    assert _get(api2, client, "payment-records")["items"] == []


def test_the_jobs_repeat_safely(completed: dict[str, Any], migration_url: str) -> None:  # noqa: F811
    pid, client = completed["pid"], completed["client"].user_id
    count = "SELECT count(*) FROM client_reputation_history WHERE client_id = :c"
    assert _job(client_trust_jobs.refresh(pid)) == {"clients": 1}
    rows = _sql(migration_url, count, c=client)[0][0]
    assert rows >= 1
    assert _job(client_trust_jobs.refresh(pid)) == {"clients": 1}
    assert _sql(migration_url, count, c=client)[0][0] == rows
    assert _job(client_trust_jobs.refresh(str(uuid.uuid4()))) == {"clients": 0}

    async def twice() -> None:  # two workers at once: the lock keeps one row
        now = datetime.now(UTC)
        await asyncio.gather(*(client_trust.refresh_project(uuid.UUID(pid), now)
                               for _ in range(2)))  # fmt: skip

    _job(twice())
    assert _sql(migration_url, count, c=client)[0][0] == rows


# --------------------------------------------------------------------------- pure parts


def _case(client: uuid.UUID, **kw: Any) -> Any:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    base = {"id": uuid.uuid4(), "opened_by": uuid.uuid4(), "respondent_id": client,
            "resolved_at": now, "withdrawn_at": None, "category": DisputeCategory.PAYMENT,
            "status": DisputeStatus.RESOLVED}  # fmt: skip
    return SimpleNamespace(**{**base, **kw})


def _decided(case: Any, against: str, kind: str) -> dict[Any, Any]:
    return {case.id: SimpleNamespace(finding_against=against, outcome={"kind": kind})}


@pytest.mark.parametrize(
    ("against", "kind", "fault"),
    [("CLIENT", "RELEASE_FULL", True), ("BOTH", "PARTIAL", True), ("CLIENT", "REVISION", False),
     ("DEVELOPER", "RELEASE_FULL", False), ("NONE", "RELEASE_FULL", False)],
)  # fmt: skip
def test_only_a_release_decided_against_the_client_counts_as_late(
    against: str, kind: str, fault: bool
) -> None:
    client = uuid.uuid4()
    case = _case(client)
    out = client_trust._outcome([case], _decided(case, against, kind), client)
    assert out is not None
    assert out.client_at_fault is fault


def test_opening_and_withdrawing_a_case_hides_nothing() -> None:
    client, at = uuid.uuid4(), datetime(2026, 12, 2, tzinfo=UTC)
    own = _case(client, opened_by=client, respondent_id=uuid.uuid4(), resolved_at=None,
                withdrawn_at=at)  # fmt: skip
    between_developers = _case(client, respondent_id=uuid.uuid4())
    still_open = _case(client, resolved_at=None)
    assert client_trust._outcome([own, between_developers, still_open], {}, client) is None


def test_would_work_again_needs_three_answers() -> None:
    assert client_trust.wwa_percent(2, 2, 3) is None
    assert client_trust.wwa_percent(2, 3, 3) == 67
    assert client_trust.wwa_percent(0, 3, 3) == 0


def test_history_months_end_at_dhaka_midnight() -> None:
    months = client_reputation.last_months(date(2026, 2, 3))
    assert (months[0], months[-1], len(months)) == (date(2025, 3, 1), date(2026, 2, 1), 12)

    def row(at: datetime) -> Any:
        return SimpleNamespace(id=uuid.uuid4(), at=at)

    jan = row(datetime(2026, 1, 31, 17, 59, tzinfo=UTC))  # 23:59 on 31 January in Dhaka
    feb = row(datetime(2026, 1, 31, 18, 0, tzinfo=UTC))  # 00:00 on 1 February
    got = client_reputation.monthly([feb, jan], months)
    assert got[-3:] == [None, jan, feb]


@pytest.mark.parametrize(
    ("change", "reason"),
    [({"completed_projects": 1}, "PROJECT_COMPLETED"), ({"open_payment_disputes": 1},
     "DISPUTE_OPENED"), ({"review_count": 1}, "REVIEW_PUBLISHED"),
     ({"pay_on_time": 1}, "PAID_ON_TIME"), ({}, "PLATFORM_AVERAGE")],
)  # fmt: skip
def test_the_reason_comes_from_the_difference(change: dict[str, int], reason: str) -> None:
    zero = dict.fromkeys(("completed_projects", "open_payment_disputes", "review_count",
                          "pay_late", "pay_on_time"), 0)  # fmt: skip
    assert client_trust.why(zero, {**zero, **change}, []) == reason
    assert reason in client_trust.REASONS
    down = client_trust.why({**zero, "open_payment_disputes": 1}, zero, [])
    assert down == "DISPUTE_RESOLVED"
