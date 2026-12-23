"""Scored coding sessions (FR-SKILL; D312–D314, D331, D351): the server picks the problem, owns the
clock and ends the session; one window writes at a time; one final submission; leaves warn twice and
then end it; the score becomes evidence exactly once; a problem is shown only inside its session.

Modules driven: `app/services/coding_sessions.py`, `app/services/coding.py`, `app/api/v1/coding.py`,
`app/jobs/profile_jobs.py`.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core import clock
from app.core.clock import FrozenClock, get_clock
from app.core.coding_rules import CODING_LEAVE_LIMIT, SNAPSHOT_CAP
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs import profile_jobs
from app.repositories.bids import best_evidence_by_developer
from app.services import coding, coding_sessions, data_export
from tests.helpers import Api, SeededUser
from tests.security.coding_world import ADMIN, live_challenge, new_skill, queued, skills_turned_off
from tests.security.formation_world import BASE, UNKNOWN, _code, _job, _sql

pytestmark = [pytest.mark.security, pytest.mark.api]
__all__ = ["queued", "skills_turned_off"]

LIST = f"{BASE}/coding-challenges"
ATTEMPTS = f"{BASE}/coding-attempts"
START = f"{BASE}/coding-assessments"


@pytest.fixture(scope="module")
def pool(migrated: str) -> dict[str, Any]:
    """One skill with two live scored problems for the module: sessions never change them."""
    return {}


@pytest.fixture
def admin(api2: Api) -> Api:
    api2.sign_in_as("ADMIN")
    return api2


@pytest.fixture
def skill(admin: Api, pool: dict[str, Any]) -> str:
    if not pool:
        sid = new_skill(admin)
        pool["skill"] = sid
        pool["ids"] = [
            live_challenge(admin, sid, "ASSESSMENT", tag=f"tag{n}", title=f"Secret title {n}",
                           statement_md=f"Secret statement {n} with enough words.",
                           duration_minutes=30)
            for n in range(2)
        ]  # fmt: skip
    return str(pool["skill"])


@pytest.fixture
def dev(api: Api) -> SeededUser:
    return api.sign_in_as("DEVELOPER")


@pytest.fixture
def frozen(dev: SeededUser, monkeypatch: pytest.MonkeyPatch) -> FrozenClock:
    """The clock, stopped after the developer signed in."""
    at = FrozenClock(get_clock().now())
    monkeypatch.setattr(clock, "_clock", at)
    return at


def _start(api: Api, skill: str, **over: Any) -> Any:
    return api.post(START, json={"skill_id": skill, "accept_rules": True, "rules_version": 1,
                                 **over})  # fmt: skip


class Session:
    """An open session as its window sees it."""

    def __init__(self, api: Api, skill: str) -> None:
        r = _start(api, skill)
        assert r.status_code == 201, r.text
        self.api, self.id, self.token = api, r.json()["attempt_id"], r.json()["token"]
        self.content = self.get()["content"]
        self.cid = self.content["challenge_id"]

    def get(self) -> dict[str, Any]:
        r = self.api.get(f"{ATTEMPTS}/{self.id}")
        assert r.status_code == 200, r.text
        return dict(r.json())

    def call(self, method: str, tail: str, body: Any = None, token: str | None = None) -> Any:
        kw = {} if body is None else {"json": body}
        return self.api.request(method, f"{ATTEMPTS}/{self.id}/{tail}",
                                headers={"X-Attempt-Token": token or self.token}, **kw)  # fmt: skip

    def save(self, source: str, **body: Any) -> Any:
        return self.call("PUT", "autosave", {"source": source, **body})

    def leave(self, seq: int, kind: str = "WINDOW_BLUR") -> Any:
        return self.call("POST", "focus-events", {"seq": seq, "type": kind})

    def beat(self) -> Any:
        return self.call("POST", "heartbeat", {"visible": True, "fullscreen": True})

    def submit(self, source: str = "print(input())", cid: str | None = None) -> Any:
        return self.api.post(f"{LIST}/{cid or self.cid}/submissions",
                             json={"attempt_id": self.id, "source": source},
                             headers={"X-Attempt-Token": self.token})  # fmt: skip

    def judge(self) -> dict[str, Any]:
        _job(coding.judge_attempt(uuid.UUID(self.id), get_clock().now()))
        return self.get()


def _row(url: str, sid: str, *cols: str) -> Any:
    row = _sql(url, "SELECT to_jsonb(a) FROM coding_attempts a WHERE id = :i", i=sid)[0][0]
    return tuple(row[c] for c in cols)


def _evidence(url: str, sid: str) -> list[Any]:
    return _sql(url, "SELECT source, score::text, voided_at FROM skill_evidence "
                     "WHERE coding_attempt_id = :i", i=sid)  # fmt: skip


# ------------------------------------------------------------------------------- starting


def test_the_rules_are_accepted_before_anything_is_shown(
    api: Api, skill: str, dev: SeededUser
) -> None:
    for over in ({"accept_rules": False}, {"rules_version": 2}):
        refused = _start(api, skill, **over)
        assert (refused.status_code, _code(refused)) == (422, "CONSENT_REQUIRED")
        assert "Secret" not in refused.text
    for key in ("challenge_id", "deadline_at", "score", "focus_leaves", "user_id"):
        assert _start(api, skill, **{key: UNKNOWN}).status_code == 422
    assert _start(api, UNKNOWN).status_code == 404
    s = Session(api, skill)
    assert s.content["title"].startswith("Secret title")
    assert s.content["tests_total"] == 6
    assert s.content["source"] == s.content["starter_code"]
    assert len(s.content["samples"]) == 2
    assert "hidden-" not in api.get(f"{ATTEMPTS}/{s.id}").text
    opened = api.get(LIST).json()["open_session"]
    assert opened["attempt_id"] == s.id


def test_a_skill_with_a_small_pool_offers_no_session(api: Api, admin: Api, dev: SeededUser) -> None:
    sid = new_skill(admin)
    live_challenge(admin, sid, "ASSESSMENT")
    live_challenge(admin, sid, "PRACTICE")
    off = live_challenge(admin, sid, "ASSESSMENT")
    admin.post(f"{ADMIN}/{off}/deactivate")
    refused = _start(api, sid)
    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == "No scored coding assessment for this skill yet."


@pytest.mark.usefixtures("dev")
def test_the_pick_prefers_a_problem_not_shown_before(
    api: Api, skill: str, pool: dict[str, Any], migration_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    sizes: list[int] = []
    real = secrets.randbelow

    def spy(n: int) -> int:
        sizes.append(n)
        return real(n)

    monkeypatch.setattr(coding_sessions.secrets, "randbelow", spy)
    seen = []
    for _ in range(3):
        s = Session(api, skill)
        seen.append(s.cid)
        s.submit()
        s.judge()
        _sql(migration_url, "UPDATE coding_attempts SET started_at = started_at - "
                            "interval '31 days' WHERE id = :i", i=s.id)  # fmt: skip
    assert sizes == [2, 1, 2]  # all, the one left, then everything again
    assert set(seen[:2]) == set(pool["ids"])


def test_one_open_assessment_of_any_kind(api: Api, skill: str, dev: SeededUser) -> None:
    s = Session(api, skill)
    again = _start(api, skill)
    assert (again.status_code, _code(again)) == (409, "ATTEMPT_OPEN")
    assert again.json()["error"]["attempt_id"] == s.id
    timed = api.get(f"{BASE}/skill-tests").json()[0]["id"]
    blocked = api.post(f"{BASE}/skill-tests/{timed}/attempts")
    assert (blocked.status_code, _code(blocked)) == (409, "ATTEMPT_OPEN")
    assert blocked.json()["error"]["kind"] == "CODING"
    s.submit()
    started = api.post(f"{BASE}/skill-tests/{timed}/attempts")
    assert started.status_code == 201
    other = _start(api, skill)  # and the reverse
    assert (other.status_code, _code(other)) == (409, "ATTEMPT_OPEN")
    assert other.json()["error"]["attempt_id"] == started.json()["id"]


def test_one_session_per_skill_every_30_days(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    s = Session(api, skill)
    s.submit("# devsync-fake: compile-error\n")
    out = s.judge()
    assert (out["status"], out["session"]["score"]) == ("COMPILE_ERROR", "0.000")
    early = _start(api, skill)
    assert (early.status_code, _code(early)) == (409, "RETAKE_LOCKED")
    assert early.json()["error"]["next_allowed_at"]
    offered = next(k for k in api.get(LIST).json()["skills"] if k["skill_id"] == skill)
    assert offered["next_allowed_at"] is not None
    assert offered["last_score"] == "0.000"
    _sql(migration_url, "UPDATE coding_attempts SET started_at = started_at - interval '30 days 1 "
                        "minute' WHERE id = :i", i=s.id)  # fmt: skip
    assert _start(api, skill).status_code == 201


def test_our_errors_free_the_slot_twice_and_then_count(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    for _ in range(3):
        s = Session(api, skill)
        s.submit("# devsync-fake: unavailable\n")
        out = s.judge()
        assert (out["status"], out["session"]["score"]) == ("ERROR", None)
        assert _evidence(migration_url, s.id) == []
    assert _code(_start(api, skill)) == "RETAKE_LOCKED"


def test_a_confirmed_similarity_flag_blocks_starting_for_180_days(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    flag = """INSERT INTO integrity_flags (rule, subject_type, subject_ids, subject_key, details,
              status, last_seen_at, decided_at, reason) VALUES ('CODE_SIMILARITY', 'USER',
              ARRAY[CAST(:u AS uuid)], :k, '{}', 'CONFIRMED', now(),
              now() - make_interval(days => :d), 'the two solutions are the same')"""
    _sql(migration_url, flag, u=dev.user_id, k=uuid.uuid4().hex, d=179)
    refused = _start(api, skill)
    assert refused.status_code == 403
    assert refused.json()["error"]["blocked_until"]
    other = api.sign_in_as("DEVELOPER")
    _sql(migration_url, flag, u=other.user_id, k=uuid.uuid4().hex, d=181)
    assert _start(api, skill).status_code == 201


def test_starting_needs_both_contacts_verified(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    _sql(migration_url, "UPDATE users SET phone_verified_at = NULL WHERE id = :u", u=dev.user_id)
    refused = _start(api, skill)
    assert refused.status_code == 403
    assert "Verify your email and phone" in refused.json()["error"]["message"]


def test_voided_evidence_counts_nowhere(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    s = Session(api, skill)
    s.submit()
    s.judge()

    async def newcomer_score() -> dict[uuid.UUID, float]:
        async with open_session(DbContext.system(), job=True) as db:
            found = await best_evidence_by_developer(db, [uuid.UUID(dev.user_id)])
            return dict(found.get(uuid.UUID(dev.user_id), {}))

    public = f"{BASE}/developers/{dev.user_id}"
    assert _job(newcomer_score()) == {uuid.UUID(skill): 1.0}
    assert [v["score"] for v in api.get(public).json()["verified_scores"]] == ["1.000"]
    _sql(migration_url, "UPDATE skill_evidence SET voided_at = now(), void_reason = 'a test void "
                        "of twenty letters' WHERE coding_attempt_id = :i", i=s.id)  # fmt: skip
    assert _job(newcomer_score()) == {}
    assert api.get(public).json()["verified_scores"] == []


# ------------------------------------------------------------------------------- the window


def test_only_the_current_window_may_write(api: Api, skill: str, dev: SeededUser) -> None:
    s = Session(api, skill)
    old = s.token
    none = api.put(f"{ATTEMPTS}/{s.id}/autosave", json={"source": "x"})
    assert (none.status_code, _code(none)) == (403, "ATTEMPT_TOKEN_REQUIRED")
    wrong = s.call("POST", "heartbeat", {"visible": True, "fullscreen": True}, token="nope")
    assert (wrong.status_code, _code(wrong)) == (403, "ATTEMPT_TOKEN_INVALID")
    assert s.save("saved = 1\n").status_code == 200
    moved = api.post(f"{ATTEMPTS}/{s.id}/resume")
    assert moved.status_code == 200
    assert moved.json()["token"] != old
    for call in (s.beat, lambda: s.save("y"), lambda: s.leave(1), s.submit):
        late = call()
        assert (late.status_code, _code(late)) == (403, "ATTEMPT_MOVED")
    s.token = moved.json()["token"]
    assert s.beat().status_code == 200
    assert s.get()["content"]["source"] == "saved = 1\n"  # the work continues


def test_a_session_is_its_developers_alone(
    api: Api, admin: Api, skill: str, dev: SeededUser
) -> None:
    s = Session(api, skill)
    seen = admin.get(f"{ATTEMPTS}/{s.id}")
    assert seen.status_code == 200
    assert "Secret" not in seen.text
    assert admin.post(f"{ATTEMPTS}/{s.id}/resume").status_code == 403
    api.sign_in_as("DEVELOPER")
    assert api.get(f"{ATTEMPTS}/{s.id}").status_code == 404
    for call in (s.beat, lambda: s.save("y"), lambda: s.leave(1), s.submit):
        assert call().status_code == 404
    assert api.post(f"{ATTEMPTS}/{s.id}/resume").status_code == 404


def test_a_run_inside_a_session_needs_its_token_and_its_problem(
    api: Api, skill: str, pool: dict[str, Any], dev: SeededUser
) -> None:
    s = Session(api, skill)
    other = next(i for i in pool["ids"] if i != s.cid)
    head = {"X-Attempt-Token": s.token}

    def run(cid: str, **kw: Any) -> Any:
        return api.post(f"{LIST}/{cid}/runs", json={"source": "print(1)", "session_id": s.id}, **kw)

    assert run(s.cid).status_code == 403
    assert run(other, headers=head).status_code == 404
    assert s.submit(cid=other).status_code == 404
    assert api.post(f"{LIST}/{s.cid}/runs", json={"source": "x"}).status_code == 404
    ok = run(s.cid, headers=head)
    assert ok.status_code == 202, ok.text
    _job(coding.judge_attempt(uuid.UUID(ok.json()["attempt_id"]), get_clock().now()))
    result = api.get(f"{ATTEMPTS}/{ok.json()['attempt_id']}")
    assert result.json()["total"] == 2
    assert not any(word in result.text for word in ("hidden-", "Secret"))
    assert api.post(f"{ATTEMPTS}/{ok.json()['attempt_id']}/resume").status_code == 404
    assert s.get()["content"]["source"] == "print(1)"  # a run saves the code


# ------------------------------------------------------------------------------- the end


def test_the_one_submission_is_scored_and_becomes_evidence_once(
    api: Api, skill: str, dev: SeededUser, migration_url: str, queued: list[tuple[str, ...]]
) -> None:
    s = Session(api, skill)
    sent = s.submit("# devsync-fake: fail 1\nprint(input())")
    assert sent.status_code == 202
    assert queued == [("coding.judge", sent.json()["job_id"], s.id)]
    assert _code(s.submit()) == "ATTEMPT_CLOSED"
    for late in (s.beat(), s.save("x"), s.leave(1), api.post(f"{ATTEMPTS}/{s.id}/resume")):
        assert late.status_code == 409
    out = s.judge()
    assert (out["status"], out["passed"], out["total"]) == ("FAILED", 5, 6)
    assert out["session"] == {
        "score": "0.833", "hidden_passed": 3, "hidden_total": 4, "ended_by": "SUBMITTED",
        "voided": False, "next_allowed_at": out["session"]["next_allowed_at"],
    }  # fmt: skip
    assert out["content"] is None
    assert len(out["results"]) == 2
    s.judge()
    assert _evidence(migration_url, s.id) == [("CODING", "0.833", None)]
    everything = api.get(f"{ATTEMPTS}/{s.id}").text + api.get(LIST).text
    assert not any(word in everything for word in ("hidden-", "Secret", "reference"))
    stored = _row(migration_url, s.id, "hidden_results", "sample_results")
    assert "hidden-" not in str(stored)


def test_unchanged_starter_code_scores_nothing(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    s = Session(api, skill)
    s.submit(s.content["starter_code"] + "\n")
    out = s.judge()
    assert (out["status"], out["passed"], out["total"]) == ("FAILED", 0, 6)
    assert out["session"]["score"] == "0.000"
    assert out["session"]["hidden_total"] is None
    assert _evidence(migration_url, s.id) == [("CODING", "0.000", None)]


def _work(s: Session, frozen: FrozenClock, *, minutes: int) -> None:
    """Time passes with the window open: the login would end after a long silence."""
    for _ in range(minutes // 10):
        frozen.set(frozen.now() + timedelta(minutes=10))
        assert s.beat().status_code == 200


def test_the_clock_is_the_servers(
    api: Api, skill: str, dev: SeededUser, frozen: FrozenClock, migration_url: str
) -> None:
    s = Session(api, skill)
    _work(s, frozen, minutes=30)
    frozen.set(frozen.now() + timedelta(seconds=5))
    assert s.submit().status_code == 202  # the grace

    _sql(migration_url, "UPDATE coding_attempts SET started_at = started_at - interval '40 days' "
                        "WHERE id = :i", i=s.id)  # fmt: skip
    s.judge()
    late = Session(api, skill)
    late.save("print('mine')")
    _work(late, frozen, minutes=30)
    frozen.set(frozen.now() + timedelta(seconds=6))
    refused = late.submit("print('too late')")
    assert (refused.status_code, _code(refused)) == (409, "DEADLINE_PASSED")
    assert _row(migration_url, late.id, "source", "terminated_reason", "status") == (
        "print('mine')", "EXPIRED", "QUEUED",
    )  # fmt: skip
    assert late.judge()["session"]["ended_by"] == "EXPIRED"


def test_the_scheduled_job_and_a_read_end_an_abandoned_session(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    over = ("UPDATE coding_attempts SET started_at = now() - interval '1 hour', "
            "deadline_at = now() - interval '6 seconds' WHERE id = :i")  # fmt: skip
    s = Session(api, skill)
    _job(profile_jobs.score_expired())
    assert s.get()["status"] == "IN_PROGRESS"
    _sql(migration_url, over, i=s.id)
    _job(profile_jobs.score_expired())
    _job(profile_jobs.score_expired())  # twice is the same as once
    assert s.judge()["session"]["ended_by"] == "EXPIRED"
    _sql(migration_url, "UPDATE coding_attempts SET started_at = now() - interval '40 days' "
                        "WHERE id = :i", i=s.id)  # fmt: skip
    second = Session(api, skill)
    _sql(migration_url, over, i=second.id)
    assert second.get()["status"] == "QUEUED"


def test_starting_again_first_ends_a_session_whose_time_ran_out(
    api: Api, admin: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    s = Session(api, skill)
    _sql(migration_url, "UPDATE coding_attempts SET started_at = now() - interval '40 days', "
                        "deadline_at = now() - interval '39 days' WHERE id = :i",
         i=s.id)  # fmt: skip
    assert _start(api, skill).status_code == 201
    assert s.get()["status"] == "QUEUED"


def test_extra_time_extends_the_deadline(
    api: Api, skill: str, dev: SeededUser, frozen: FrozenClock, migration_url: str
) -> None:
    _sql(migration_url, "INSERT INTO user_accommodations (user_id, extra_time_pct, note, "
                        "granted_by, granted_at) SELECT :u, 50, 'doctor', id, now() FROM users "
                        "WHERE role = 'ADMIN' LIMIT 1", u=dev.user_id)  # fmt: skip
    r = _start(api, skill)
    deadline = _row(migration_url, r.json()["attempt_id"], "deadline_at", "extra_time_seconds")
    assert (datetime.fromisoformat(deadline[0]), deadline[1]) == (
        frozen.now() + timedelta(minutes=45), 900,
    )  # fmt: skip


# ------------------------------------------------------------------------------- integrity signals


def test_two_leaves_warn_and_the_third_ends_the_session(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    s = Session(api, skill)
    s.save("print('last saved')")
    assert s.leave(1).json()["status"] == "WARNING"
    again = s.leave(1).json()
    assert (again["status"], again["focus_leaves"]) == ("OPEN", 1)
    assert s.leave(2, "FULLSCREEN_EXIT").json()["focus_leaves"] == 2
    assert s.leave(1).json()["focus_leaves"] == 2  # an old one, late
    ended = s.leave(7).json()
    assert (ended["status"], ended["focus_leaves"]) == ("ENDED", CODING_LEAVE_LIMIT)
    out = s.judge()
    assert out["session"]["ended_by"] == "FOCUS_LIMIT"
    source, flagged, events = _row(migration_url, s.id, "source", "flagged", "focus_events")
    assert (source, flagged) == ("print('last saved')", True)
    assert [e["seq"] for e in events] == [1, 2, 7]
    assert "flag" not in api.get(f"{ATTEMPTS}/{s.id}").text


def test_being_offline_for_more_than_two_minutes_flags_the_session(
    api: Api, skill: str, dev: SeededUser, frozen: FrozenClock, migration_url: str
) -> None:
    s = Session(api, skill)

    def after(seconds: int) -> None:
        frozen.set(frozen.now() + timedelta(seconds=seconds))
        assert s.beat().status_code == 200

    after(60)
    assert _row(migration_url, s.id, "connection_gaps", "offline_seconds") == (0, 0)
    after(75)
    after(75)
    assert _row(migration_url, s.id, "connection_gaps", "offline_seconds") == (2, 120)
    s.submit()
    assert _row(migration_url, s.id, "flagged") == (False,)  # two minutes exactly isn't more
    _sql(migration_url, "UPDATE coding_attempts SET status = 'IN_PROGRESS', submitted_at = NULL "
                        "WHERE id = :i", i=s.id)  # fmt: skip
    after(76)
    s.submit()
    assert _row(migration_url, s.id, "flagged") == (True,)


@pytest.mark.parametrize(("inserts", "flagged"), [(4, False), (5, True)])
@pytest.mark.usefixtures("dev")
def test_five_large_insertions_flag_the_session(
    api: Api, skill: str, migration_url: str, inserts: int, flagged: bool
) -> None:
    s = Session(api, skill)
    assert s.save("a", paste_blocked=3, large_inserts=inserts).status_code == 200
    s.save("b", paste_blocked=0, large_inserts=0)  # a reloaded window counts from zero
    s.submit()
    assert _row(migration_url, s.id, "paste_blocked", "large_inserts", "flagged") == (
        3, inserts, flagged,
    )  # fmt: skip


def test_snapshots_keep_every_change_up_to_an_even_cap(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    s = Session(api, skill)
    s.save("one")
    s.save("one")  # unchanged: nothing new
    s.save("two")
    count = "SELECT seq, source FROM coding_attempt_snapshots WHERE attempt_id = :i ORDER BY seq"
    assert _sql(migration_url, count, i=s.id) == [(1, "one"), (2, "two")]
    _sql(migration_url, "INSERT INTO coding_attempt_snapshots (attempt_id, seq, at, source) "
                        "SELECT :i, g, now(), 'v' || g FROM generate_series(3, :cap) g",
         i=s.id, cap=SNAPSHOT_CAP)  # fmt: skip
    assert s.save("last").status_code == 200
    rows = _sql(migration_url, count, i=s.id)
    assert [r[0] for r in rows] == [*range(1, SNAPSHOT_CAP, 2), SNAPSHOT_CAP + 1]
    assert rows[-1][1] == "last"


def test_autosave_is_limited_in_rate_and_size(api: Api, skill: str, dev: SeededUser) -> None:
    s = Session(api, skill)
    assert s.save("é" * 33_000).status_code == 422
    assert s.save("x", focus_leaves=0).status_code == 422
    assert s.save("x", paste_blocked=-1).status_code == 422
    assert [s.save(f"v{n}").status_code for n in range(7)] == [200] * 6 + [429]


def test_sessions_are_audited_without_code(
    api: Api, skill: str, dev: SeededUser, migration_url: str
) -> None:
    s = Session(api, skill)
    s.leave(1)
    api.post(f"{ATTEMPTS}/{s.id}/resume")
    s.token = api.post(f"{ATTEMPTS}/{s.id}/resume").json()["token"]
    s.submit("marker_in_source = 1")
    rows = _sql(migration_url, "SELECT action, row_to_json(a)::text FROM audit_log a "
                               "WHERE entity_id = :i ORDER BY seq", i=s.id)  # fmt: skip
    assert [r[0].split(".")[1] for r in rows] == [
        "start", "focus_leave", "resume", "resume", "submit",
    ]  # fmt: skip
    assert not any("marker" in r[1] or s.token in r[1] for r in rows)


# ------------------------------------------------------------------------------- the data export


async def _export(uid: str) -> dict[str, Any]:
    async with open_session(DbContext.system(), job=True) as db:
        return await data_export.collect(db, uuid.UUID(uid))


def test_the_export_has_your_code_and_score_and_no_hidden_test_or_signal(
    api: Api, skill: str, dev: SeededUser, frozen: FrozenClock
) -> None:
    """D325: source, autosaves, status, score, sample results and the hidden tests' counts."""
    s = Session(api, skill)
    s.save("# my first try\n", large_inserts=3, paste_blocked=2)
    s.leave(1)
    s.submit("# my answer\nprint(input())")
    s.judge()
    data = _job(_export(dev.user_id))
    [row] = data["coding"]
    assert (row["id"], row["status"], row["scored"]) == (s.id, "PASSED", True)
    assert row["source"] == "# my answer\nprint(input())"
    assert row["total"] == row["passed"] == 6  # two samples and four hidden tests
    assert "# my first try\n" in [a["source"] for a in data["coding_autosaves"]]
    text = json.dumps(data)
    for private in ("hidden-", "hidden_results", "Secret", "reference-", "focus", "paste", "insert",
                    "flag", "terminated", "WINDOW_BLUR", s.token):  # fmt: skip
        assert private not in text, private
    other = api.sign_in_as("DEVELOPER")
    theirs = _job(_export(other.user_id))
    assert theirs["coding"] == theirs["coding_autosaves"] == []
