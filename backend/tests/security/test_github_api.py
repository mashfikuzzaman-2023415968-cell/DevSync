"""A project's GitHub repository over HTTP (spec §10.2, §13.5 #38; D316, D318–D320, D332), against
recorded answers: who may link and sync, that a hostile address is refused, that a failed sync
changes no evidence and a second one no row, whose work counts, and that only who, when and which
is ever stored.

Modules driven: `app/api/v1/github.py`, `app/services/github_sync.py`, `app/schemas/github.py`,
`app/jobs/github_jobs.py`, `app/api/v1/test_seed.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.circuit_breaker import OPEN_SECONDS
from app.core.clock import get_clock
from app.core.github_rules import BAD_REPO_URL
from app.core.redis import get_redis
from app.core.task_queue import TASKS
from app.db.context import DbContext
from app.db.session import open_session
from app.integrations import github
from app.jobs import github_jobs
from app.models.formation import TeamMember
from app.models.projects import Project
from app.services import github_sync, reputation_update
from tests.helpers import Api, SeededUser
from tests.security.formation_world import BASE, _code, _job, _sql
from tests.security.workspace_world import act_as, set_project_status, started_project

pytestmark = [pytest.mark.security, pytest.mark.api]
HOST = "https://github.com/devsync-fixtures/"
BOARD = f"{HOST}inventory-board"


@pytest.fixture
def w(api: Api, migration_url: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The project started yesterday, so the recordings (minutes old) are always inside it. The
    lead and the member have the recorded usernames."""
    monkeypatch.setattr(github, "RETRY_PAUSES", (0.0, 0.0, 0.0))
    world = started_project(api, migration_url)
    _sql(migration_url, "UPDATE projects SET start_date = start_date - 1 WHERE id = :p",
         p=world["pid"])  # fmt: skip
    world["url"] = migration_url
    _username(world, "lead", "nadia-dev")
    _username(world, "member", "Tanvir-Codes")
    _job(_close_breaker())
    return world


async def _close_breaker() -> None:
    await get_redis().delete(f"breaker:{github.BREAKER}")


def _username(w: dict[str, Any], who: str, name: str | None) -> None:
    _sql(
        w["url"],
        "INSERT INTO developer_profiles (user_id, github_username) VALUES (:u, :n) "
        "ON CONFLICT (user_id) DO UPDATE SET github_username = :n",
        u=w[who].user_id,
        n=name,
    )


def _path(w: dict[str, Any]) -> str:
    return f"{BASE}/projects/{w['pid']}/github"


def _link(api: Api, w: dict[str, Any], url: str | None) -> Any:
    return api.put(_path(w), json={"repo_url": url})


def _sync(w: dict[str, Any], now: datetime | None = None) -> str:
    return _job(github_sync.sync_project(uuid.UUID(w["pid"]), now or get_clock().now()))


def _linked(api: Api, w: dict[str, Any], url: str = BOARD) -> dict[str, Any]:
    assert _link(api, w, url).status_code == 200
    status = _sync(w)
    return {"status": status, **api.get(_path(w)).json()}


def _member(view: dict[str, Any], user: SeededUser) -> dict[str, Any]:
    return next(m for m in view["members"] if m["member"]["id"] == user.user_id)


def _rows(w: dict[str, Any]) -> list[Any]:
    return _sql(
        w["url"],
        "SELECT kind, external_id, author_login, developer_id, occurred_at, merged_at, state, "
        "pr_author_login, pr_author_id FROM github_events "
        "WHERE project_id = :p ORDER BY kind, external_id",
        p=w["pid"],
    )


# ------------------------------------------------------------------------------------- linking


def test_the_client_and_the_lead_link_members_and_admins_only_read(
    api: Api, w: dict[str, Any]
) -> None:
    empty = api.get(_path(w)).json()
    assert (empty["repo_url"], empty["can_link"], empty["can_sync"]) == (None, True, False)
    assert empty["sync"]["status"] == "NEVER"
    linked = _link(api, w, f"{BOARD}.git")
    assert linked.status_code == 200, linked.text
    assert linked.json()["repo_url"] == BOARD
    assert linked.json()["can_sync"] is True
    act_as(api, w["lead"])
    assert _link(api, w, f"{HOST}other/").json()["repo_url"] == f"{HOST}other"
    act_as(api, w["member"])
    assert api.get(_path(w)).json()["can_link"] is False
    assert _link(api, w, BOARD).status_code == 403
    for stranger in ("former", "outsider", "other_client"):
        act_as(api, w[stranger])
        assert api.get(_path(w)).status_code == 404
        assert _link(api, w, BOARD).status_code == 404
        assert api.post(f"{_path(w)}/sync").status_code == 404
    api.sign_in_as("ADMIN")
    seen = api.get(_path(w)).json()
    assert (seen["repo_url"], seen["can_link"]) == (f"{HOST}other", False)
    assert _link(api, w, BOARD).status_code == 403
    audit = _sql(
        w["url"],
        "SELECT before, after, actor_id FROM audit_log "
        "WHERE action = 'project.github.link' AND entity_id = :p ORDER BY seq",
        p=w["pid"],
    )
    assert [(b["repo_url"], a["repo_url"]) for b, a, _ in audit] == [
        (None, BOARD), (BOARD, f"{HOST}other"),
    ]  # fmt: skip
    assert str(audit[1][2]) == w["lead"].user_id


@pytest.mark.parametrize(
    "address",
    ["https://github.com@evil.com/a/b", "http://github.com/a/b", "https://169.254.169.254/a/b",
     "https://gitlab.com/a/b", "https://github.com/a/b/issues", "", "javascript:alert(1)"],
)  # fmt: skip
def test_any_other_address_is_refused_with_the_message(
    api: Api, w: dict[str, Any], address: str
) -> None:
    r = _link(api, w, address)
    assert r.status_code == 422
    assert r.json()["error"]["fields"]["repo_url"] == BAD_REPO_URL
    assert api.get(_path(w)).json()["repo_url"] is None


@pytest.mark.parametrize(
    "body", [{}, {"repo_url": 5}, {"repo_url": BOARD, "status": "OK"}, {"repo_url": "x" * 301}]
)
def test_the_body_is_strict(api: Api, w: dict[str, Any], body: dict[str, Any]) -> None:
    assert api.put(_path(w), json=body).status_code == 422


@pytest.mark.parametrize(
    ("status", "link", "sync"),
    [("ON_HOLD", 200, 202), ("REVIEW_WINDOW", 409, 202), ("COMPLETED", 409, 409),
     ("CANCELLED", 409, 409)],
)  # fmt: skip
def test_when_linking_and_syncing_are_open(
    api: Api, w: dict[str, Any], status: str, link: int, sync: int
) -> None:
    assert _link(api, w, BOARD).status_code == 200
    set_project_status(w["url"], w["pid"], status)
    assert _link(api, w, f"{HOST}other").status_code == link
    assert api.post(f"{_path(w)}/sync").status_code == sync


def test_another_repository_replaces_the_old_ones_data(api: Api, w: dict[str, Any]) -> None:
    assert _linked(api, w)["status"] == "OK"
    assert _link(api, w, BOARD).json()["sync"]["status"] == "OK"  # the same address: nothing lost
    assert len(_rows(w)) == 15
    changed = _link(api, w, f"{HOST}other").json()
    assert (changed["sync"]["status"], changed["sync"]["last_synced_at"]) == ("NEVER", None)
    assert _rows(w) == []
    assert [m["stats"] for m in changed["members"]] == [None, None, None]
    assert _sql(w["url"], "SELECT etags FROM github_syncs WHERE project_id = :p",
                p=w["pid"])[0][0] == {}  # fmt: skip
    assert _link(api, w, None).json()["repo_url"] is None


# ------------------------------------------------------------------------------------- syncing


def test_a_sync_counts_each_members_own_work(api: Api, w: dict[str, Any]) -> None:
    view = _linked(api, w)
    assert view["status"] == view["sync"]["status"] == "OK"
    assert view["sync"]["last_synced_at"] is not None
    assert _member(view, w["lead"])["stats"] == {
        "merged_prs": 2, "opened_prs": 3, "reviews_given": 2, "active_days": 1, "commits": 2,
    }  # fmt: skip
    # Two reviews of one pull request count once.
    assert _member(view, w["member"])["stats"] == {
        "merged_prs": 1, "opened_prs": 1, "reviews_given": 2, "active_days": 1, "commits": 1,
    }  # fmt: skip
    former = _member(view, w["former"])
    assert (former["github_username"], former["stats"]) == (None, None)
    assert view["unlinked"] == [
        {"login": "dependabot[bot]", "commits": 0, "pull_requests": 1, "reviews": 0},
        {"login": None, "commits": 1, "pull_requests": 0, "reviews": 0},
    ]


def test_only_who_when_and_which_is_stored(api: Api, w: dict[str, Any]) -> None:
    _linked(api, w)
    for table in ("github_events", "github_stats", "github_syncs"):
        stored = _sql(w["url"], f"SELECT t.*::text FROM {table} t WHERE project_id = :p",  # noqa: S608
                      p=w["pid"])  # fmt: skip
        assert stored
        assert "SECRET" not in str(stored)
        assert "example.com" not in str(stored)


def test_syncing_again_gives_the_same_rows(api: Api, w: dict[str, Any]) -> None:
    _linked(api, w)
    first = _rows(w)
    assert _sync(w) == "OK"  # every list answers 304
    assert _rows(w) == first
    _sql(w["url"], "UPDATE github_syncs SET etags = '{}' WHERE project_id = :p", p=w["pid"])
    assert _sync(w) == "OK"  # everything fetched again
    again = _rows(w)
    assert [r[:4] for r in again] == [r[:4] for r in first]


def test_a_changed_username_moves_the_work_at_the_next_sync(api: Api, w: dict[str, Any]) -> None:
    _linked(api, w)
    _username(w, "lead", None)
    _username(w, "former", "NADIA-DEV")
    _sync(w)
    view = api.get(_path(w)).json()
    assert _member(view, w["lead"])["stats"] is None
    assert _member(view, w["former"])["stats"]["merged_prs"] == 2


def test_a_username_two_members_claim_counts_for_neither(api: Api, w: dict[str, Any]) -> None:
    _username(w, "member", "Nadia-Dev")
    view = _linked(api, w)
    for who in ("lead", "member"):
        assert _member(view, w[who])["username_shared"] is True
        assert _member(view, w[who])["stats"] is None


def test_a_rewritten_history_loses_its_old_commits(api: Api, w: dict[str, Any]) -> None:
    _linked(api, w)
    _sql(
        w["url"],
        "INSERT INTO github_events (project_id, kind, external_id, author_login, occurred_at) "
        "VALUES (:p, 'COMMIT', :sha, 'nadia-dev', now())",
        p=w["pid"],
        sha="f" * 40,
    )
    _sql(w["url"], "UPDATE github_syncs SET etags = '{}' WHERE project_id = :p", p=w["pid"])
    _sync(w)
    assert "f" * 40 not in [r[1] for r in _rows(w)]


@pytest.mark.parametrize(
    ("name", "status"),
    [("limited", "RATE_LIMITED"), ("private", "NOT_FOUND"), ("absent", "NOT_FOUND"),
     ("broken", "FAILED"), ("down", "UNAVAILABLE"), ("slow", "UNAVAILABLE")],
)  # fmt: skip
def test_a_failed_sync_keeps_the_evidence(
    api: Api, w: dict[str, Any], name: str, status: str
) -> None:
    before = _linked(api, w)
    rows = _rows(w)
    # The same project with a repository that now answers differently.
    _sql(w["url"], "UPDATE projects SET repo_url = :r WHERE id = :p", p=w["pid"],
         r=f"{HOST}{name}")  # fmt: skip
    assert _sync(w) == status
    after = api.get(_path(w)).json()
    assert after["sync"]["status"] == status
    assert after["sync"]["last_synced_at"] == before["sync"]["last_synced_at"]
    assert after["members"] == before["members"]
    assert _rows(w) == rows
    waits = status in ("RATE_LIMITED", "UNAVAILABLE")
    assert (after["sync"]["next_try_at"] is not None) is waits
    if waits:
        assert _sync(w) == "TOO_EARLY"
        r = api.post(f"{_path(w)}/sync")
        assert (r.status_code, _code(r)) == (429, "RATE_LIMITED")
        assert uuid.UUID(w["pid"]) not in _job(github_sync.due(get_clock().now()))


def test_the_breaker_opens_after_five_failures_and_the_next_sync_waits(
    api: Api, w: dict[str, Any]
) -> None:
    _link(api, w, f"{HOST}down")
    now = get_clock().now()
    assert _sync(w) == "UNAVAILABLE"  # four tries
    _sql(w["url"], "UPDATE github_syncs SET next_try_at = NULL WHERE project_id = :p", p=w["pid"])
    assert _sync(w) == "UNAVAILABLE"  # the fifth opens it, so nothing more is asked
    assert _job(get_redis_failures()) == 5
    next_try = _sql(w["url"], "SELECT next_try_at FROM github_syncs WHERE project_id = :p",
                    p=w["pid"])[0][0]  # fmt: skip
    assert next_try >= now + timedelta(seconds=OPEN_SECONDS)
    _job(_close_breaker())


async def get_redis_failures() -> int:
    return int(await get_redis().hget(f"breaker:{github.BREAKER}", "failures") or 0)


def test_two_syncs_never_run_at_once_and_a_dead_one_is_taken_over(
    api: Api, w: dict[str, Any]
) -> None:
    _link(api, w, BOARD)
    now = get_clock().now()
    claimed = _job(github_sync._claim(uuid.UUID(w["pid"]), now))
    assert claimed[0] == BOARD
    assert api.get(_path(w)).json()["sync"]["status"] == "RUNNING"
    assert _sync(w, now + timedelta(minutes=2)) == "ALREADY_RUNNING"
    assert _sync(w, now + timedelta(minutes=4)) == "OK"


def test_what_comes_back_after_the_link_changed_is_dropped(
    api: Api, w: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _link(api, w, BOARD)
    real = github.GithubClient.fetch

    async def slow(self: github.GithubClient, *args: Any) -> github.Activity:
        found = await real(self, *args)
        _sql(w["url"], "UPDATE projects SET repo_url = :r WHERE id = :p", p=w["pid"],
             r=f"{HOST}other")  # fmt: skip
        return found

    monkeypatch.setattr(github.GithubClient, "fetch", slow)
    assert _sync(w) == "SUPERSEDED"
    assert _rows(w) == []


def test_our_own_crash_is_recorded_and_retried(
    api: Api, w: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _link(api, w, BOARD)

    async def crash(*_a: Any) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr(github.GithubClient, "fetch", crash)
    with pytest.raises(RuntimeError):
        _sync(w)
    assert api.get(_path(w)).json()["sync"]["status"] == "FAILED"


# ---------------------------------------------------------------------------- asking for a sync


def test_one_manual_sync_per_ten_minutes(api: Api, w: dict[str, Any]) -> None:
    nothing = api.post(f"{_path(w)}/sync")
    assert (nothing.status_code, _code(nothing)) == (409, "INVALID_STATE")
    _link(api, w, BOARD)
    act_as(api, w["member"])
    r = api.post(f"{_path(w)}/sync")
    assert r.status_code == 202, r.text
    allowed = datetime.fromisoformat(api.get(_path(w)).json()["sync"]["manual_allowed_at"])
    assert timedelta(minutes=9) < allowed - datetime.now(UTC) <= timedelta(minutes=10)
    job = api.get(f"{BASE}/jobs/{r.json()['job_id']}").json()
    assert job["type"] == "github.sync"
    # Per project, whoever asks, and also after another repository is linked.
    for who in ("member", "lead", "client"):
        api.login(w[who])
        again = api.post(f"{_path(w)}/sync")
        assert (again.status_code, _code(again)) == (429, "RATE_LIMITED")
        assert 0 < int(again.headers["retry-after"]) <= 600
    _link(api, w, f"{HOST}other")
    assert api.post(f"{_path(w)}/sync").status_code == 429


def test_the_job_and_its_schedule(api: Api, w: dict[str, Any]) -> None:
    spec = TASKS["github.sync"]
    assert (spec.timeout, spec.retries, spec.queue) == (120, 3, "default")
    pid = uuid.UUID(w["pid"])
    now = get_clock().now()
    assert pid not in _job(github_sync.due(now))  # no repository
    _link(api, w, BOARD)
    assert pid in _job(github_sync.due(now))
    set_project_status(w["url"], w["pid"], "REVIEW_WINDOW")
    assert pid in _job(github_sync.due(now))  # the final numbers
    for status in ("ON_HOLD", "COMPLETED"):
        set_project_status(w["url"], w["pid"], status)
        assert pid not in _job(github_sync.due(now))


def test_the_scheduled_run_queues_one_job_per_project(
    api: Api, w: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _link(api, w, BOARD)
    queued: list[tuple[str, ...]] = []
    monkeypatch.setattr("app.core.task_queue.enqueue", lambda *a: queued.append(a) or "rq")
    assert github_jobs.sync_due_job() == len(queued)
    mine = [job for name, job, pid in queued if pid == w["pid"] and name == "github.sync"]
    assert len(mine) == 1
    assert github_jobs.sync_job(mine[0], w["pid"]) == "OK"
    assert _sql(w["url"], "SELECT status FROM jobs WHERE id = :j", j=mine[0])[0][0] == "SUCCEEDED"


# ------------------------------------------------------------------------------------ reputation


def test_FR_REP_reviews_on_teammates_pull_requests_count_as_help(  # noqa: N802
    api: Api, w: dict[str, Any]
) -> None:
    """§9.1.5: the member reviewed two of the lead's pull requests, the lead one of the member's
    (and one of a bot's, which counts for nothing)."""
    _linked(api, w)

    async def given(who: str) -> int:
        async with open_session(DbContext.system(), job=True) as db:
            project = await db.get(Project, uuid.UUID(w["pid"]))
            member = await db.get(TeamMember, uuid.UUID(w[f"{who}_member"]))
            assert project is not None
            assert member is not None
            return await reputation_update._reviews_on_teammates(db, project, member)

    assert (_job(given("member")), _job(given("lead")), _job(given("former"))) == (2, 1, 0)
