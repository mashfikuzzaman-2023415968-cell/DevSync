"""Coding challenges through the admin API (FR-SKILL; §13.5 screen 53; D313, D327, D345).

A challenge goes live only after its reference solution passed the tests as they are now; nothing
that decides a score changes while it is live or a session on it isn't finished; the tests are
checked as a set; nobody but an admin sees any of it, and the audit log never holds its content.

Modules driven: `app/services/admin_challenges.py`, `app/services/judging.py`,
`app/services/job_records.py`, `app/api/v1/admin_challenges.py`, `app/jobs/coding_jobs.py`.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.coding_rules import TESTS_MAX
from app.jobs import coding_jobs
from tests.helpers import Api
from tests.security.coding_world import (
    ADMIN,
    case_list,
    live_challenge,
    new_challenge,
    new_skill,
    queued,
    skills_turned_off,
    verify,
)
from tests.security.formation_world import BASE, _code, _sql

pytestmark = [pytest.mark.security, pytest.mark.api]
__all__ = ["queued", "skills_turned_off"]


@pytest.fixture
def admin(api: Api) -> Api:
    """`api`, not `api2`: only that fixture clears the sign-in limit between tests."""
    api.sign_in_as("ADMIN")
    return api


def _get(admin: Api, cid: str) -> dict[str, Any]:
    return next(c for c in admin.get(ADMIN).json() if c["id"] == cid)


def test_a_challenge_is_created_inactive_and_checked(admin: Api) -> None:
    skill = new_skill(admin)
    body = {"skill_id": skill, "title": "Sum of a list",
            "statement_md": "Read numbers and print their sum.", "language_id": 63}  # fmt: skip
    bad: list[dict[str, Any]] = [
        {"time_limit_ms": 50}, {"statement_md": "short"}, {"active": True},
        {"skill_id": str(uuid.uuid4())}, {"language_id": 46}, {"purpose": "EXAM"},
        {"duration_minutes": 14}, {"duration_minutes": 91}, {"verified_tests_hash": "x"},
    ]  # fmt: skip
    for over in bad:
        assert admin.post(ADMIN, json={**body, **over}).status_code == 422, over
    made = admin.post(ADMIN, json=body).json()
    assert (made["active"], made["purpose"], made["duration_minutes"]) == (False, "PRACTICE", 45)
    assert (made["samples"], made["hidden"], made["has_solution"], made["verified"]) == (
        0, 0, False, False,
    )  # fmt: skip
    edited = admin.patch(f"{ADMIN}/{made['id']}", json={"purpose": "ASSESSMENT"}).json()
    assert (edited["purpose"], edited["active"]) == ("ASSESSMENT", False)
    assert admin.delete(f"{ADMIN}/{made['id']}").status_code in (404, 405)
    assert admin.patch(f"{ADMIN}/{uuid.uuid4()}", json={"title": "Other"}).status_code == 404


def test_the_tests_are_saved_as_one_checked_list(admin: Api) -> None:
    cid = new_challenge(admin, new_skill(admin))
    url = f"{ADMIN}/{cid}/tests"
    assert admin.get(url).json() == []
    for samples, hidden in ((1, 2), (0, 4), (4, 5), (2, 2), (3, 3), (3, 8)):
        r = admin.put(url, json={"tests": case_list("x", samples, hidden)})
        assert r.status_code == 422, (samples, hidden)
    too_big = case_list("x")
    too_big[0]["stdin"] = "ক" * 6000  # 18 000 bytes, 6 000 characters
    assert admin.put(url, json={"tests": too_big}).status_code == 422
    extra = [{**t, "position": 1} for t in case_list("x")]
    assert admin.put(url, json={"tests": extra}).status_code == 422
    good = case_list("x", 3, TESTS_MAX - 3)
    good[0] = {"stdin": "  two  spaces \n", "expected_stdout": "\tkept\n\n", "hidden": False}
    saved = admin.put(url, json={"tests": good})
    assert saved.status_code == 200, saved.text
    assert [t["position"] for t in saved.json()] == list(range(1, 11))
    assert saved.json()[0]["stdin"] == "  two  spaces \n"  # whitespace is data here
    assert admin.get(url).json() == saved.json()
    assert len(admin.put(url, json={"tests": case_list("y")}).json()) == 6  # replaced, not added


def test_fr_skill_activation_needs_a_solution_proven_against_the_current_tests(
    admin: Api, queued: list[tuple[str, ...]]
) -> None:
    cid = new_challenge(admin, new_skill(admin))
    one = f"{ADMIN}/{cid}"
    assert _code(admin.post(f"{one}/activate")) == "INVALID_STATE"
    assert admin.post(f"{one}/verify").status_code == 409
    admin.put(f"{one}/tests", json={"tests": case_list("a")})
    assert admin.post(f"{one}/verify").status_code == 409
    assert admin.get(f"{one}/solution").json()["source"] == ""
    admin.put(f"{one}/solution", json={"source": "# devsync-fake: fail 2\n"})
    assert admin.post(f"{one}/activate").status_code == 409

    asked = admin.post(f"{one}/verify")
    assert asked.status_code == 202, asked.text
    assert queued == [("coding.verify", asked.json()["job_id"], cid)]
    assert coding_jobs.verify_job(*queued[0][1:]) is False
    assert admin.get(f"{BASE}/jobs/{asked.json()['job_id']}").json()["status"] == "SUCCEEDED"
    check = admin.get(f"{one}/solution").json()
    assert (check["verified"], check["last_check"]["status"]) == (False, "FAILED")
    verdicts = [t["verdict"] for t in check["last_check"]["tests"]]
    assert verdicts == ["PASSED"] * 4 + ["WRONG_ANSWER"] * 2
    assert admin.post(f"{one}/activate").status_code == 409

    admin.put(f"{one}/solution", json={"source": "print(input())"})
    assert verify(cid)
    assert _get(admin, cid)["verified"] is True
    admin.put(f"{one}/tests", json={"tests": case_list("b")})  # other tests: proof gone
    assert _get(admin, cid)["verified"] is False
    assert admin.post(f"{one}/activate").status_code == 409
    assert verify(cid)
    assert admin.post(f"{one}/activate").json()["active"] is True


@pytest.mark.parametrize(
    "change",
    [{"language_id": 63}, {"time_limit_ms": 1500}, {"memory_limit_kb": 64000},
     {"starter_code": "pass"}, {"statement_md": "A different task altogether."},
     {"purpose": "ASSESSMENT"}],
)  # fmt: skip
def test_what_a_score_means_is_locked_while_live_and_unproven_after_a_change(
    admin: Api, change: dict[str, Any]
) -> None:
    cid = live_challenge(admin, new_skill(admin))
    one = f"{ADMIN}/{cid}"
    assert _code(admin.patch(one, json=change)) == "INVALID_STATE"
    assert admin.post(f"{one}/deactivate").json()["active"] is False
    changed = admin.patch(one, json=change)
    assert changed.status_code == 200, changed.text
    assert changed.json()["verified"] is False


def test_a_live_challenges_tests_and_solution_are_read_only(admin: Api) -> None:
    cid = live_challenge(admin, new_skill(admin))
    one = f"{ADMIN}/{cid}"
    assert admin.put(f"{one}/tests", json={"tests": case_list("z")}).status_code == 409
    assert admin.put(f"{one}/solution", json={"source": "x"}).status_code == 409
    renamed = admin.patch(one, json={"title": "A clearer title", "duration_minutes": 30})
    assert (renamed.status_code, renamed.json()["verified"]) == (200, True)
    assert renamed.json()["locked"] is True
    same = admin.patch(one, json={"language_id": 71})  # unchanged values aren't a change
    assert same.status_code == 200


def test_an_unfinished_session_keeps_a_deactivated_challenge_locked(
    admin: Api, api: Api, migration_url: str
) -> None:
    skill = new_skill(admin)
    cid = live_challenge(admin, skill, "ASSESSMENT")
    dev = api.seed("DEVELOPER")
    admin.post(f"{ADMIN}/{cid}/deactivate")
    _sql(migration_url, """INSERT INTO coding_attempts (challenge_id, skill_id, user_id, scored,
         status, started_at, deadline_at, consent_at, rules_version, attempt_token_hash)
         VALUES (:c, :s, :u, true, 'IN_PROGRESS', now(), now() + interval '1 hour', now(), 1,
                 '\\x00')""", c=cid, s=skill, u=dev.user_id)  # fmt: skip
    assert _get(admin, cid)["locked"] is True
    assert admin.put(f"{ADMIN}/{cid}/tests", json={"tests": case_list("z")}).status_code == 409
    assert admin.patch(f"{ADMIN}/{cid}", json={"language_id": 63}).status_code == 409
    _sql(migration_url, "UPDATE coding_attempts SET status = 'ERROR', submitted_at = now(), "
                        "judged_at = now() WHERE challenge_id = :c", c=cid)  # fmt: skip
    assert admin.put(f"{ADMIN}/{cid}/tests", json={"tests": case_list("z")}).status_code == 200


@pytest.mark.parametrize(
    ("over", "why"),
    [({"time_limit_ms": 2001}, "limits"), ({"memory_limit_kb": 131_073}, "limits")],
)
def test_limits_the_runner_refuses_are_not_activated(
    admin: Api, over: dict[str, Any], why: str
) -> None:
    cid = new_challenge(admin, new_skill(admin), **over)
    admin.put(f"{ADMIN}/{cid}/tests", json={"tests": case_list("a")})
    admin.put(f"{ADMIN}/{cid}/solution", json={"source": "print(1)"})
    assert verify(cid)
    refused = admin.post(f"{ADMIN}/{cid}/activate")
    assert refused.status_code == 409
    assert why in refused.json()["error"]["message"]


def test_a_challenge_of_an_inactive_skill_is_not_activated(admin: Api) -> None:
    skill = new_skill(admin)
    cid = live_challenge(admin, skill)
    admin.post(f"{ADMIN}/{cid}/deactivate")
    admin.patch(f"{BASE}/admin/skills/{skill}", json={"active": False})
    assert "skill" in admin.post(f"{ADMIN}/{cid}/activate").json()["error"]["message"]


@pytest.mark.parametrize(
    ("directive", "status"), [("unavailable", "ERROR"), ("invalid", "ERROR"),
                              ("compile-error", "COMPILE_ERROR"), ("time-limit", "FAILED")],
)  # fmt: skip
def test_a_judge_failure_never_verifies(admin: Api, directive: str, status: str) -> None:
    cid = new_challenge(admin, new_skill(admin))
    admin.put(f"{ADMIN}/{cid}/tests", json={"tests": case_list("a")})
    admin.put(f"{ADMIN}/{cid}/solution", json={"source": f"# devsync-fake: {directive}"})
    assert verify(cid) is False
    assert admin.get(f"{ADMIN}/{cid}/solution").json()["last_check"]["status"] == status


def test_tests_changed_while_the_solution_ran_are_not_verified(
    admin: Api, monkeypatch: pytest.MonkeyPatch, migration_url: str
) -> None:
    from app.services import admin_challenges  # noqa: PLC0415

    cid = new_challenge(admin, new_skill(admin))
    admin.put(f"{ADMIN}/{cid}/tests", json={"tests": case_list("a")})
    admin.put(f"{ADMIN}/{cid}/solution", json={"source": "print(1)"})
    real = admin_challenges.judging.judge

    async def slow(**kw: Any) -> Any:
        _sql(migration_url, "UPDATE challenge_tests SET expected_stdout = 'changed' "
                            "WHERE challenge_id = :c AND position = 6", c=cid)  # fmt: skip
        return await real(**kw)

    monkeypatch.setattr(admin_challenges.judging, "judge", slow)
    assert verify(cid) is False
    assert _get(admin, cid)["verified"] is False


def test_verifying_an_unknown_challenge_does_nothing() -> None:
    assert verify(str(uuid.uuid4())) is False


def test_every_action_is_audited_without_the_content(admin: Api, migration_url: str) -> None:
    tag = uuid.uuid4().hex
    cid = live_challenge(admin, new_skill(admin), tag=tag)
    admin.post(f"{ADMIN}/{cid}/deactivate")
    rows = _sql(migration_url, "SELECT action, row_to_json(a)::text FROM audit_log a "
                               "WHERE entity_id = :c ORDER BY a.seq", c=cid)  # fmt: skip
    assert [r[0] for r in rows] == [
        "challenge.create", "challenge.tests", "challenge.solution", "challenge.activate",
        "challenge.deactivate",
    ]  # fmt: skip
    assert not any(tag in r[1] for r in rows)
