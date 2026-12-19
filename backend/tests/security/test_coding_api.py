"""Practising coding challenges (FR-SKILL; §10.2, §14.12; D312–D314, D339, D348).

A developer runs code against the sample tests or their own input; a job judges it once; nothing
of a hidden test or a scored problem is ever served; one run at a time; nobody else sees a run.

Modules driven: `app/services/coding.py`, `app/api/v1/coding.py`, `app/schemas/coding.py`,
`app/jobs/coding_jobs.py`, `app/services/testing/coding_jobs.py`.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest

from app.core.clock import get_clock
from app.core.coding_types import CodingStatus
from app.jobs import coding_jobs, profile_jobs
from app.jobs.email_jobs import expire_records
from app.services import coding
from tests.helpers import Api
from tests.security.coding_world import live_challenge, new_skill, queued, skills_turned_off
from tests.security.formation_world import BASE, UNKNOWN, _code, _job, _sql

pytestmark = [pytest.mark.security, pytest.mark.api]
__all__ = ["queued", "skills_turned_off"]

LIST = f"{BASE}/coding-challenges"
ATTEMPTS = f"{BASE}/coding-attempts"
PENDING = f"{BASE}/__test__/coding/judge-pending"


@pytest.fixture
def admin(api2: Api) -> Api:
    api2.sign_in_as("ADMIN")
    return api2


@pytest.fixture
def dev(api: Api) -> Api:
    api.sign_in_as("DEVELOPER")
    return api


@pytest.fixture
def challenge(admin: Api) -> str:
    return live_challenge(admin, new_skill(admin), tag="prac")


def _run(dev: Api, cid: str, source: str = "print(input())", **body: Any) -> str:
    r = dev.post(f"{LIST}/{cid}/runs", json={"source": source, **body})
    assert r.status_code == 202, r.text
    return str(r.json()["attempt_id"])


def _judge(attempt: str) -> bool:
    return _job(coding.judge_attempt(uuid.UUID(attempt), get_clock().now()))


def _result(dev: Api, attempt: str) -> dict[str, Any]:
    r = dev.get(f"{ATTEMPTS}/{attempt}")
    assert r.status_code == 200, r.text
    return dict(r.json())


def test_a_run_shows_the_samples_and_never_a_hidden_test(
    dev: Api, challenge: str, queued: list[tuple[str, ...]]
) -> None:
    page = dev.get(f"{LIST}/{challenge}")
    assert [s["stdin"] for s in page.json()["samples"]] == [
        "sample-in-prac-0\n", "sample-in-prac-1\n",
    ]  # fmt: skip
    r = dev.post(f"{LIST}/{challenge}/runs", json={"source": "# devsync-fake: fail 1\n"})
    attempt, job = r.json()["attempt_id"], r.json()["job_id"]
    assert queued == [("coding.judge", job, attempt)]
    assert _result(dev, attempt)["status"] == "QUEUED"
    assert coding_jobs.judge_job(job, attempt) is True
    assert dev.get(f"{BASE}/jobs/{job}").json()["status"] == "SUCCEEDED"
    out = _result(dev, attempt)
    assert (out["status"], out["passed"], out["total"]) == ("FAILED", 1, 2)
    assert [t["verdict"] for t in out["results"]] == ["PASSED", "WRONG_ANSWER"]
    assert out["results"][0]["stdout"] == "sample-out-prac-0\n"
    for text in (page.text, dev.get(f"{ATTEMPTS}/{attempt}").text, dev.get(LIST).text):
        assert "hidden-" not in text
        assert "reference" not in text
    assert coding_jobs.judge_job(job, attempt) is False  # a retry never judges twice


def test_own_input_is_run_as_given_and_compared_with_nothing(dev: Api, challenge: str) -> None:
    attempt = _run(dev, challenge, stdin="  mine \n")
    assert _judge(attempt)
    out = _result(dev, attempt)
    assert (out["custom_input"], out["passed"], out["total"]) == (True, None, None)
    assert out["results"][0]["ordinal"] == 0
    assert "  mine " in out["results"][0]["stdout"]


@pytest.mark.parametrize(
    ("directive", "status"),
    [("pass", "PASSED"), ("compile-error", "COMPILE_ERROR"), ("time-limit", "FAILED"),
     ("invalid", "ERROR"), ("unavailable", "ERROR")],
)  # fmt: skip
def test_every_way_a_run_can_end(dev: Api, challenge: str, directive: str, status: str) -> None:
    attempt = _run(dev, challenge, f"# devsync-fake: {directive}\n")
    _judge(attempt)
    out = _result(dev, attempt)
    assert out["status"] == status
    assert bool(out["compile_output"]) == (status == "COMPILE_ERROR")
    assert bool(out["message"]) == (status == "ERROR")
    if directive == "unavailable":
        assert out["message"] == "The code runner is busy. Try again in a minute."


def test_one_run_at_a_time(dev: Api, challenge: str) -> None:
    first = _run(dev, challenge)
    again = dev.post(f"{LIST}/{challenge}/runs", json={"source": "x"})
    assert (again.status_code, _code(again)) == (409, "INVALID_STATE")
    assert again.json()["error"]["message"] == "Your last run is still going."
    assert _judge(first)
    _run(dev, challenge)


def test_what_a_run_accepts(dev: Api, challenge: str) -> None:
    url = f"{LIST}/{challenge}/runs"
    bad: list[dict[str, Any]] = [
        {"source": ""}, {"source": "é" * 33_000}, {"source": "x", "stdin": "ক" * 6000}, {},
        {"source": "x", "scored": True}, {"source": "x", "status": "PASSED"},
        {"source": "x", "passed": 9}, {"source": "x", "user_id": UNKNOWN},
        {"source": "x", "score": "1.000"},
    ]  # fmt: skip
    for body in bad:
        assert dev.post(url, json=body).status_code == 422, str(body)[:60]
    assert dev.post(url, json={"source": "x" * 300_000}).status_code == 413
    assert dev.post(f"{LIST}/{UNKNOWN}/runs", json={"source": "x"}).status_code == 404


def test_only_active_practice_challenges_can_be_opened_or_run(dev: Api, admin: Api) -> None:
    skill = new_skill(admin)
    scored = live_challenge(admin, skill, "ASSESSMENT", title="Secret problem")
    off = live_challenge(admin, skill)
    admin.post(f"{BASE}/admin/coding-challenges/{off}/deactivate")
    for cid in (scored, off):
        assert dev.get(f"{LIST}/{cid}").status_code == 404
        assert dev.post(f"{LIST}/{cid}/runs", json={"source": "x"}).status_code == 404
    listed = dev.get(LIST)
    assert "Secret problem" not in listed.text
    assert not {scored, off} & {p["id"] for p in listed.json()["practice"]}


def test_the_list_says_which_skills_offer_a_scored_session(dev: Api, admin: Api) -> None:
    few, enough = new_skill(admin), new_skill(admin)
    live_challenge(admin, few, "ASSESSMENT")
    for _ in range(2):
        live_challenge(admin, enough, "ASSESSMENT")
    skills = {s["skill_id"]: s for s in dev.get(LIST).json()["skills"]}
    assert skills[few]["available"] is False
    assert skills[enough] == {
        "skill_id": enough, "skill": skills[enough]["skill"], "available": True,
        "next_allowed_at": None, "last_score": None, "last_at": None,
    }  # fmt: skip


def test_a_run_belongs_to_its_developer(dev: Api, admin: Api, challenge: str) -> None:
    attempt = _run(dev, challenge)
    assert admin.get(f"{ATTEMPTS}/{attempt}").status_code == 200
    for role in ("DEVELOPER", "CLIENT"):
        dev.sign_in_as(role)
        assert dev.get(f"{ATTEMPTS}/{attempt}").status_code in (403, 404)
    assert dev.get(LIST).status_code == 403


# ------------------------------------------------------------------------------- the job


def test_a_broken_job_gives_the_attempt_back_for_the_retry(
    dev: Api, challenge: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempt = _run(dev, challenge)
    real = coding.judging.judge

    async def broken(**_kw: Any) -> Any:
        raise RuntimeError("worker trouble")

    monkeypatch.setattr(coding.judging, "judge", broken)
    with pytest.raises(RuntimeError):
        _judge(attempt)
    assert _result(dev, attempt)["status"] == "QUEUED"
    monkeypatch.setattr(coding.judging, "judge", real)
    assert _judge(attempt) is True


def test_an_attempt_is_judged_by_one_worker_and_taken_over_from_a_dead_one(
    dev: Api, challenge: str, migration_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempt = _run(dev, challenge)
    claim = ("UPDATE coding_attempts SET status = 'RUNNING', "
             "claimed_at = now() - make_interval(secs => :s) WHERE id = :a")  # fmt: skip
    _sql(migration_url, claim, a=attempt, s=5)
    assert _judge(attempt) is False  # someone has it
    _sql(migration_url, claim, a=attempt, s=60)
    real = coding.judging.judge

    async def overtaken(**kw: Any) -> Any:
        _sql(migration_url, claim, a=attempt, s=0)  # another worker claimed it meanwhile
        return await real(**kw)

    monkeypatch.setattr(coding.judging, "judge", overtaken)
    assert _judge(attempt) is False  # the late answer is dropped
    assert _result(dev, attempt)["status"] == "RUNNING"
    _sql(migration_url, claim, a=attempt, s=60)
    monkeypatch.setattr(coding.judging, "judge", real)
    assert _judge(attempt) is True


def test_judging_an_unknown_attempt_does_nothing() -> None:
    assert _judge(str(uuid.uuid4())) is False


def test_an_attempt_nobody_will_finish_ends_and_frees_the_developer(
    dev: Api, challenge: str, migration_url: str
) -> None:
    attempt = _run(dev, challenge)
    _job(profile_jobs.score_expired())
    assert _result(dev, attempt)["status"] == "QUEUED"  # not yet
    _sql(migration_url, "UPDATE coding_attempts SET submitted_at = now() - interval '11 minutes' "
                        "WHERE id = :a", a=attempt)  # fmt: skip
    _job(profile_jobs.score_expired())
    assert _result(dev, attempt)["status"] == "ERROR"
    second = _run(dev, challenge)
    _sql(migration_url, "UPDATE coding_attempts SET status = 'RUNNING', "
                        "claimed_at = now() - interval '3 minutes' WHERE id = :a",
         a=second)  # fmt: skip
    _job(profile_jobs.score_expired())
    assert _result(dev, second)["status"] == CodingStatus.ERROR.value


def test_runs_are_deleted_after_30_days(dev: Api, challenge: str, migration_url: str) -> None:
    old, new = _run(dev, challenge), ""
    _judge(old)
    new = _run(dev, challenge)
    _sql(migration_url, "UPDATE coding_attempts SET started_at = now() - interval '31 days' "
                        "WHERE id = :a", a=old)  # fmt: skip
    assert _job(expire_records(get_clock().now() + timedelta(seconds=1)))["coding_runs"] >= 1
    assert dev.get(f"{ATTEMPTS}/{old}").status_code == 404
    assert dev.get(f"{ATTEMPTS}/{new}").status_code == 200


def test_the_test_route_runs_what_waits(dev: Api, admin: Api, challenge: str) -> None:
    attempt = _run(dev, challenge)
    one = f"{BASE}/admin/coding-challenges/{challenge}"
    assert admin.post(f"{one}/verify").status_code == 202
    done = dev.post(PENDING)
    assert done.status_code == 200, done.text
    assert attempt in done.json()["coding.judge"]
    assert challenge in done.json()["coding.verify"]
    assert _result(dev, attempt)["status"] == "PASSED"
