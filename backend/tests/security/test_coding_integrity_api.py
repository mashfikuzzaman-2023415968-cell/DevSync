"""Similar solutions, and reviewing and voiding scored sessions (D331, D333, D337): a match flags
the later session once and only asks an admin; a coding flag never touches reputation; voiding needs
a step-up, releases the slot and tells the developer; saved versions go after 180 days.

Modules driven: `app/services/coding_similarity.py`, `app/services/coding_void.py`,
`app/services/admin_coding.py`, `app/api/v1/admin_coding.py`, `app/schemas/admin_coding.py`,
`app/services/integrity.py`, `app/jobs/coding_jobs.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple

import pytest

from app.core.clock import get_clock
from app.core.task_queue import TASKS
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs import coding_jobs
from app.models.reviews import FlagRule
from app.services import coding, coding_similarity, coding_void, integrity
from app.services.coding_similarity import _Loaded, _Session
from tests.helpers import Api, SeededUser
from tests.security.coding_world import (
    live_challenge,
    new_skill,
    skills_turned_off,  # noqa: F401 - fixture
)
from tests.security.formation_world import BASE, UNKNOWN, _code, _job, _sql
from tests.security.test_coding_sessions_api import Session, _evidence, _row, _start
from tests.security.test_disputes_api import _step_up
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_reputation_update_api import _check, completed, run_update  # noqa: F401
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.test_team_api import confirmed  # noqa: F401 - fixture
from tests.unit.test_code_similarity import ORIGINAL, OTHER, RENAMED

pytestmark = [pytest.mark.security, pytest.mark.api]
ADMIN = f"{BASE}/admin/coding-attempts"
REASON = "The two solutions share their structure line by line."


@pytest.fixture
def boss(api2: Api) -> SeededUser:
    return api2.sign_in_as("ADMIN")


@pytest.fixture
def skill(api2: Api, boss: SeededUser, monkeypatch: pytest.MonkeyPatch) -> str:
    """Its own skill, so other tests' solutions aren't compared, and everybody gets the same one of
    its two problems. The shared database holds thousands of admins: telling them is only noted."""
    sid = new_skill(api2)
    for _ in range(2):
        live_challenge(api2, sid, "ASSESSMENT")
    monkeypatch.setattr("app.services.coding_sessions.secrets.randbelow", lambda _n: 0)
    monkeypatch.setattr(integrity, "_tell_admins", _noted)
    TOLD.clear()
    return sid


TOLD: list[int] = []


async def _noted(_db: object, new_flags: int, _now: datetime) -> None:
    TOLD.append(new_flags)


def _solved(api: Api, skill: str, source: str) -> tuple[SeededUser, Session]:
    """A new developer's judged session."""
    dev = api.sign_in_as("DEVELOPER")
    s = Session(api, skill)
    assert s.submit(source).status_code == 202
    s.judge()
    return dev, s


def _compare(s: Session) -> bool:
    return _job(coding_similarity.check(uuid.UUID(s.id), get_clock().now()))


def _flags(url: str, s: Session) -> list[Any]:
    return _sql(url, "SELECT id, status::text, subject_ids, details FROM integrity_flags WHERE "
                     "rule = 'CODE_SIMILARITY' AND details->>'attempt_id' = :i",
                i=s.id)  # fmt: skip


class Copied(NamedTuple):
    dev: SeededUser
    session: Session
    flag: str
    skill: str


@pytest.fixture
def copied(api: Api, api3: Api, skill: str, migration_url: str) -> Copied:
    """A renamed copy of another developer's solution, flagged."""
    _solved(api3, skill, ORIGINAL)
    dev, s = _solved(api, skill, RENAMED)
    assert _compare(s)
    return Copied(dev, s, str(_flags(migration_url, s)[0][0]), skill)


# ------------------------------------------------------------------------------- the check


def test_a_renamed_copy_flags_the_later_session_once(
    api: Api, api2: Api, api3: Api, skill: str, migration_url: str
) -> None:
    _a, first = _solved(api3, skill, ORIGINAL)
    dev, copy = _solved(api, skill, RENAMED)
    assert first.cid == copy.cid
    assert _row(migration_url, copy.id, "flagged") == (False,)
    assert _compare(copy)
    assert not _compare(copy)  # a retry adds nothing
    assert not _compare(first)  # nor does the other side
    ((flag, status, subjects, details),) = _flags(migration_url, copy)
    assert (status, [str(s) for s in subjects]) == ("OPEN", [dev.user_id])
    assert set(details) == {
        "challenge", "challenge_id", "attempt_id", "other_attempt_id", "similarity",
    }  # fmt: skip
    assert (details["other_attempt_id"], details["similarity"]) == (first.id, "1.0000")
    assert TOLD == [1]
    assert _row(migration_url, copy.id, "flagged") == (True,)
    assert _row(migration_url, first.id, "flagged") == (False,)
    assert _flags(migration_url, first) == []
    # Dismissed: the same pair isn't raised again, and nothing about the session changed.
    r = api2.post(f"{BASE}/admin/flags/{flag}/dismiss", json={"reason": REASON})
    assert r.status_code == 200, r.text
    assert not _compare(copy)
    assert _evidence(migration_url, copy.id)[0][2] is None
    assert "similar" not in api.get(f"{BASE}/coding-attempts/{copy.id}").text.lower()


def test_different_short_or_broken_solutions_are_not_flagged(
    api: Api, api3: Api, skill: str, migration_url: str
) -> None:
    _solved(api3, skill, ORIGINAL)
    for source in (OTHER, "print(input())", "# devsync-fake: unavailable\n" + ORIGINAL):
        _dev, s = _solved(api, skill, source)
        assert not _compare(s)
        assert _flags(migration_url, s) == []
    assert not _job(coding_similarity.check(uuid.UUID(UNKNOWN), get_clock().now()))


def test_the_reference_solution_is_compared_too(
    api: Api, api2: Api, skill: str, migration_url: str
) -> None:
    _dev, s = _solved(api, skill, RENAMED)
    _sql(migration_url, "UPDATE challenge_solutions SET source = :s WHERE challenge_id = :c",
         s=ORIGINAL, c=s.cid)  # fmt: skip
    assert _compare(s)
    ((_id, _status, _subjects, details),) = _flags(migration_url, s)
    assert details["other_attempt_id"] is None
    (match,) = api2.get(f"{ADMIN}/{s.id}").json()["matches"]
    assert (match["reference"], match["other_name"], match["other_source"]) == (
        True, None, ORIGINAL,
    )  # fmt: skip


def test_the_later_session_is_the_subject_whichever_is_checked_first() -> None:
    at = datetime(2026, 12, 20, 6, tzinfo=UTC)

    def session(minutes: int, source: str) -> _Session:
        return _Session(uuid.uuid4(), uuid.uuid4(), at + timedelta(minutes=minutes), source)

    mine, close, same, later = (
        session(10, ORIGINAL), session(1, ORIGINAL + "\nx = 1\n"), session(2, RENAMED),
        session(11, RENAMED),
    )  # fmt: skip
    found = coding_similarity.matches(
        _Loaded(mine, [later, same, close, session(3, OTHER)], OTHER, uuid.uuid4(), "T", "python")
    )
    assert [(m.later, m.other) for m in found] == [(mine, same), (later, mine)]  # the closest one
    assert found[0].score == Decimal(1)
    reverse = coding_similarity.matches(
        _Loaded(later, [mine], None, uuid.uuid4(), "T", "python")
    )  # fmt: skip
    assert reverse[0].key == found[1].key  # the same pair, so the same flag


def test_judging_queues_the_check_and_the_job_runs_it(
    api: Api, skill: str, migration_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = TASKS["coding.similarity"]
    assert (spec.path, spec.timeout, spec.retries) == (
        "app.jobs.coding_jobs.similarity_job", 60, 1,
    )  # fmt: skip
    queued: list[tuple[str, ...]] = []

    def record(name: str, *args: str) -> str:
        queued.append((name, *args))
        return "rq"

    monkeypatch.setattr("app.core.task_queue.enqueue", record)
    _dev, s = _solved(api, skill, ORIGINAL)
    assert [q[0] for q in queued] == ["coding.judge", "coding.similarity"]
    assert queued[1][2] == s.id
    ran: list[str] = []

    async def check(attempt_id: uuid.UUID, _now: datetime) -> bool:
        ran.append(str(attempt_id))
        return True

    monkeypatch.setattr(coding_similarity, "check", check)
    assert coding_jobs.similarity_job(queued[1][1], s.id)
    assert ran == [s.id]


# ------------------------------------------------------------------------------- reputation


def test_a_coding_flag_never_touches_reputation(
    api: Api,
    completed: dict[str, Any],  # noqa: F811
    migration_url: str,
) -> None:
    """Open and confirmed, on everyone in a finished project: the same values, the same check."""
    pid = completed["pid"]
    people = [completed[k].user_id for k in ("client", "lead", "other")]
    for _ in range(2):
        run_update(api, pid)

    def values() -> list[Any]:
        return [
            _sql(migration_url, "SELECT reviewer_id, weight::text FROM reviews "
                                "WHERE project_id = :p ORDER BY id", p=pid),
            _sql(migration_url, "SELECT developer_id, omega::text, x::text, beta::text, mu::text, "
                                "t::text, c::text, p::text FROM reputation_snapshots "
                                "WHERE developer_id = ANY(CAST(:d AS uuid[])) ORDER BY 1",
                 d=people),
            _sql(migration_url, "SELECT user_id, value::text, components->>'open_flag', "
                                "components->>'confirmed_colluder' FROM reviewer_trust "
                                "WHERE user_id = ANY(CAST(:d AS uuid[])) ORDER BY 1", d=people),
        ]  # fmt: skip

    before = values()
    run_update(api, pid)  # the control: a review marked inconsistent lowers trust one run later
    assert values() == before

    async def raise_flags() -> list[uuid.UUID]:
        async with open_session(DbContext.system(), job=True) as db:
            ids = [
                (await integrity.upsert_flag(
                    db, FlagRule.CODE_SIMILARITY, "USER", [uuid.UUID(p)],
                    {"attempt_id": UNKNOWN}, now=datetime.now(UTC), tell_admins=False,
                    key=f"{p}|{pid}",
                ))[0] for p in people
            ]  # fmt: skip
            await db.commit()
        return ids

    flags = _job(raise_flags())
    run_update(api, pid)
    assert values() == before
    assert _job(_check(pid)).ok
    now = datetime.now(UTC)
    for f in flags:
        assert _job(integrity.flag_effect(f, now)) == []
        assert _job(integrity.confirm_flag(f, REASON, uuid.UUID(people[0]), now)) == []
    run_update(api, pid)
    assert values() == before
    assert _job(_check(pid)).ok


# ------------------------------------------------------------------------------- reviewing


def test_the_queue_and_one_session_in_full(api: Api, api2: Api, copied: Copied) -> None:
    dev, s, _flag, skill = copied
    here = f"{ADMIN}?skill_id={skill}"
    assert {i["attempt_id"] for i in api2.get(here).json()} > {s.id}
    (item,) = api2.get(f"{here}&flagged=true").json()
    assert (item["attempt_id"], item["candidate_id"], item["score"], item["ended_by"]) == (
        s.id, dev.user_id, "1.000", "SUBMITTED",
    )  # fmt: skip
    assert len(api2.get(f"{here}&flagged=false").json()) == 1
    d = api2.get(f"{ADMIN}/{s.id}").json()
    assert (d["source"], d["can_void"], d["voided"]) == (RENAMED, True, False)
    assert [t["hidden"] for t in d["tests"]] == [False, False, True, True, True, True]
    (match,) = d["matches"]
    assert (match["other_source"], match["status"], match["reference"]) == (ORIGINAL, "OPEN", False)
    assert [x["seq"] for x in d["snapshots"]] == [1]
    assert api2.get(f"{ADMIN}/{s.id}/snapshots/1").json()["source"] == RENAMED
    assert api2.get(f"{ADMIN}/{s.id}/snapshots/2").status_code == 404
    assert api2.get(f"{ADMIN}/{UNKNOWN}").status_code == 404
    for url in (here, f"{ADMIN}/{s.id}", f"{ADMIN}/{s.id}/snapshots/1"):
        assert api.get(url).status_code == 404  # its own developer included


def test_marking_reviewed_happens_once_and_only_for_finished_sessions(
    api: Api, api2: Api, skill: str, migration_url: str
) -> None:
    api.sign_in_as("DEVELOPER")
    s = Session(api, skill)
    early = api2.post(f"{ADMIN}/{s.id}/review")
    assert (early.status_code, _code(early)) == (409, "INVALID_STATE")
    s.submit()
    s.judge()
    first = api2.post(f"{ADMIN}/{s.id}/review").json()["reviewed_at"]
    assert first is not None
    assert api2.post(f"{ADMIN}/{s.id}/review").json()["reviewed_at"] == first
    audited = _sql(migration_url, "SELECT count(*) FROM audit_log WHERE entity_id = :i AND "
                                  "action = 'coding_session.review'", i=s.id)  # fmt: skip
    assert audited == [(1,)]
    assert api2.post(f"{ADMIN}/{UNKNOWN}/review").status_code == 404


def test_voiding_needs_a_step_up_and_frees_the_slot(
    api: Api, api2: Api, boss: SeededUser, skill: str, migration_url: str
) -> None:
    dev, s = _solved(api, skill, ORIGINAL)
    url = f"{ADMIN}/{s.id}/void"
    refused = api2.post(url, json={"reason": REASON})
    assert (refused.status_code, _code(refused)) == (403, "STEP_UP_REQUIRED")
    _step_up(api2, boss)
    assert api2.post(url, json={"reason": "x" * 19}).status_code == 422
    assert _code(_start(api, skill)) == "RETAKE_LOCKED"
    done = api2.post(url, json={"reason": REASON})
    assert done.status_code == 200, done.text
    assert (done.json()["voided"], done.json()["void_reason"]) == (True, REASON)
    assert _evidence(migration_url, s.id)[0][2] is not None
    assert _code(api2.post(url, json={"reason": REASON})) == "INVALID_STATE"
    told = _sql(
        migration_url,
        "SELECT title, body, link_path FROM notifications "
        "WHERE user_id = :u AND type = 'CODING_ASSESSMENT_VOIDED'",
        u=dev.user_id,
    )
    assert len(told) == 1
    assert told[0][0] == "Your coding assessment was voided"
    assert told[0][1].endswith("You can take the assessment again now.")
    assert REASON not in told[0][1]
    seen = api.get(f"{BASE}/coding-attempts/{s.id}").json()["session"]
    assert (seen["voided"], seen["next_allowed_at"]) == (True, None)
    open_one = Session(api, skill)
    assert _code(api2.post(f"{ADMIN}/{open_one.id}/void", json={"reason": REASON})) == (
        "INVALID_STATE"
    )
    assert api2.post(f"{ADMIN}/{UNKNOWN}/void", json={"reason": REASON}).status_code == 404


def test_confirming_the_flag_voids_the_session_and_pauses_new_ones(
    api: Api, api2: Api, boss: SeededUser, copied: Copied, migration_url: str
) -> None:
    s, flag = copied.session, copied.flag
    detail = api2.get(f"{BASE}/admin/flags/{flag}").json()
    assert detail["effect_note"] == (
        "No effect on reputation. Confirming voids the coding session."
    )
    assert (detail["effect"], detail["reviews"]) == ([], [])
    assert "def " not in str(detail)
    _step_up(api2, boss)
    done = api2.post(f"{BASE}/admin/flags/{flag}/confirm", json={"reason": REASON})
    assert done.status_code == 200, done.text
    assert done.json()["projects_rerun"] == 0
    assert _evidence(migration_url, s.id)[0][2] is not None
    blocked = _start(api, copied.skill)
    assert (blocked.status_code, _code(blocked)) == (403, "ROLE_NOT_ALLOWED")
    ((body,),) = _sql(migration_url, "SELECT body FROM notifications WHERE user_id = :u AND "
                                     "type = 'CODING_ASSESSMENT_VOIDED'",
                      u=copied.dev.user_id)  # fmt: skip
    until = coding_void.lifts_at(datetime.fromisoformat(
        api2.get(f"{BASE}/admin/flags/{flag}").json()["decided_at"]))  # fmt: skip
    assert f"paused for your account until {until:%d %b %Y}" in body


def test_confirming_after_the_session_was_voided_by_hand_still_works(
    api2: Api, boss: SeededUser, copied: Copied
) -> None:
    s, flag = copied.session, copied.flag
    _step_up(api2, boss)
    assert api2.post(f"{ADMIN}/{s.id}/void", json={"reason": REASON}).status_code == 200
    done = api2.post(f"{BASE}/admin/flags/{flag}/confirm", json={"reason": REASON})
    assert done.status_code == 200, done.text


# ------------------------------------------------------------------------------- retention


def test_saved_versions_go_after_180_days_unless_a_flag_waits(
    api: Api, skill: str, migration_url: str
) -> None:
    _dev, s = _solved(api, skill, ORIGINAL)

    def left(**cols: str) -> int:
        sets = ", ".join(f"{k} = {v}" for k, v in cols.items())
        _sql(migration_url, f"UPDATE coding_attempts SET {sets} WHERE id = :i", i=s.id)  # noqa: S608

        async def clean() -> None:
            async with open_session(DbContext.system(), job=True) as db:
                await coding.delete_old_snapshots(db, get_clock().now())
                await db.commit()

        _job(clean())
        return int(_sql(migration_url, "SELECT count(*) FROM coding_attempt_snapshots "
                                       "WHERE attempt_id = :i", i=s.id)[0][0])  # fmt: skip

    assert left(judged_at="now() - interval '179 days'") == 1
    assert left(judged_at="now() - interval '181 days'", flagged="true") == 1
    assert left(admin_reviewed_at="now()") == 0
