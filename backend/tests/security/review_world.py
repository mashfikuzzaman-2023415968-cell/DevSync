"""A project taken to REVIEW_WINDOW through the real Phase 10 services over HTTP (D239's
"never by writing states directly"): started with funding, both milestones submitted by the
lead and approved by the client. `api` is the client, `api2` the lead, `api3` the other member."""

from __future__ import annotations

from typing import Any

from tests.helpers import Api, SeededUser
from tests.security.formation_world import BASE, _sql
from tests.security.money_world import deposit
from tests.security.test_funding_api import fund
from tests.security.test_submissions_api import approve, other_member, submit
from tests.security.test_team_api import as_dev


def to_review_window(
    api: Api, api2: Api, api3: Api, live: dict[str, Any], url: str, *, ratings: tuple[int, int]
) -> dict[str, Any]:
    design, build = live["design"], live["build"]
    deposit(api, build["gross_paisa"])
    assert fund(api, build["milestone_id"], build["gross_paisa"]).status_code == 200
    first = approve(api, submit(api2, design["milestone_id"]).json()["id"], ratings[0])
    assert first.status_code == 200, first.text
    last = approve(api, submit(api2, build["milestone_id"]).json()["id"], ratings[1])
    assert last.status_code == 200, last.text
    assert last.json()["project_status"] == "REVIEW_WINDOW"
    other: SeededUser = other_member(live, url)
    as_dev(api3, other)
    live["other"] = other
    return live


def review_body(kind: str, reviewee: str, overall: int = 4, **extra: Any) -> dict[str, Any]:
    scores = {
        "CLIENT_TO_DEV": {"communication": overall, "quality": overall, "timeliness": overall},
        "DEV_TO_DEV": {"collaboration": overall, "reliability": overall, "help": overall},
        "DEV_TO_CLIENT": {"payment_reliability": overall, "communication": overall,
                          "requirement_clarity": overall, "fairness": overall},
    }[kind]  # fmt: skip
    if kind == "DEV_TO_CLIENT":
        extra.setdefault("would_work_again", True)
    return {"kind": kind, "reviewee_id": reviewee, "scores": scores, "overall": overall, **extra}


def post_review(api: Api, pid: str, body: dict[str, Any]) -> Any:
    return api.post(f"{BASE}/projects/{pid}/reviews", json=body)


def project_status(url: str, pid: str) -> str:
    return str(_sql(url, "SELECT status::text FROM projects WHERE id = :p", p=pid)[0][0])
