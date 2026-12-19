"""The GitHub client against recorded answers (D315, D317): what it asks, what it refuses, when it
stops, and that no text of anybody's work or the token gets out of it. No network, no real sleeps.

Modules driven: `app/integrations/github.py`, `app/integrations/github_fixtures.py`.
"""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.circuit_breaker import CircuitBreaker
from app.core.clock import get_clock
from app.core.config import Environment
from app.core.github_rules import Repo
from app.integrations import github
from app.integrations.github import (
    Activity,
    ForbiddenHost,
    GithubClient,
    GithubInvalid,
    GithubNotFound,
    GithubRateLimited,
    GithubUnavailable,
    OnlyGithub,
    get_github,
)
from app.integrations.github_fixtures import RecordedGithub
from tests.conftest import make_settings
from tests.unit.test_judge0_client import NoRedis

pytestmark = pytest.mark.unit
FIXTURES = str(Path(__file__).resolve().parents[1] / "fixtures" / "github")
REPO = Repo("octo", "repo")
SINCE = datetime(2026, 12, 1, tzinfo=UTC)
TOKEN = "ghp_not-a-real-token"
NEXT = {"link": '<https://evil.example/next>; rel="next", <https://x>; rel="last"'}


def at(days: float) -> str:
    return (SINCE + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def pull(number: int, days: float = 1, **over: Any) -> dict[str, Any]:
    return {"number": number, "user": {"login": "nadia"}, "state": "closed", "created_at": at(0),
            "updated_at": at(days), "merged_at": at(days), "title": "T", **over}  # fmt: skip


def commit(n: int, **over: Any) -> dict[str, Any]:
    return {"sha": f"{n:040x}", "author": {"login": "nadia"},
            "commit": {"message": "M", "committer": {"date": at(1)}}, **over}  # fmt: skip


class Server:
    """Answers by path below the repository and page; a list is served one after another."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = {"": httpx.Response(200, json={"private": False}), "/pulls": [],
                        "/commits": [], **answers}  # fmt: skip
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix("/repos/octo/repo")
        answer = self.answers.get(f"{path}?{request.url.params.get('page')}",
                                  self.answers.get(path, []))  # fmt: skip
        if callable(answer):
            answer = answer(request)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    @property
    def asked(self) -> list[str]:
        return [r.url.path.removeprefix("/repos/octo/repo") for r in self.requests]


async def fetch(
    server: Callable[[httpx.Request], httpx.Response] | httpx.AsyncBaseTransport,
    etags: dict[str, Any] | None = None, *, pauses: list[float] | None = None, repo: Repo = REPO,
    since: datetime = SINCE, token: str = TOKEN, budget: float = 100,
) -> Activity:  # fmt: skip
    async def sleep(seconds: float) -> None:
        if pauses is not None:
            pauses.append(seconds)

    inner = server if isinstance(server, httpx.AsyncBaseTransport) else httpx.MockTransport(server)
    breaker = CircuitBreaker("test", NoRedis(), counts=(GithubUnavailable,))  # type: ignore[arg-type]
    client = GithubClient(token, breaker, transport=inner, sleep=sleep, budget_seconds=budget)
    return await client.fetch(repo, since, etags or {})


# ------------------------------------------------------------------------- where requests go


async def test_every_request_goes_to_githubs_api_with_our_headers() -> None:
    server = Server({"/pulls": [pull(1)], "/pulls/1/reviews": []})
    await fetch(server)
    assert server.asked == ["", "/pulls", "/pulls/1/reviews", "/commits"]
    for r in server.requests:
        assert (r.method, r.url.scheme, r.url.host) == ("GET", "https", "api.github.com")
        assert r.headers["authorization"] == f"Bearer {TOKEN}"
        assert r.headers["accept"] == "application/vnd.github+json"
        assert r.headers["x-github-api-version"] == "2022-11-28"
        assert r.headers["user-agent"] == "DevSync"
        assert TOKEN not in str(r.url)
    pulls, commits = server.requests[1].url.params, server.requests[3].url.params
    assert (pulls["state"], pulls["sort"], pulls["direction"]) == ("all", "updated", "desc")
    assert commits["since"] == "2026-12-01T00:00:00Z"
    assert pulls["per_page"] == commits["per_page"] == "100"


async def test_without_a_token_no_authorization_is_sent() -> None:
    server = Server({})
    await fetch(server, token="")
    assert all("authorization" not in r.headers for r in server.requests)


@pytest.mark.parametrize(
    "url",
    [
        "http://api.github.com/x",
        "https://github.com/x",
        "https://api.github.com.evil.com/x",
        "https://api.github.com:8443/x",
        "https://a@api.github.com/x",
        "https://127.0.0.1/x",
        "http://postgres:5432/",
        "http://169.254.169.254/latest",
    ],
)
async def test_the_transport_refuses_any_other_address(url: str) -> None:
    def unreachable(_r: httpx.Request) -> httpx.Response:
        raise AssertionError("sent")

    async with httpx.AsyncClient(transport=OnlyGithub(httpx.MockTransport(unreachable))) as http:
        with pytest.raises(ForbiddenHost):
            await http.get(url)


async def test_a_redirect_is_never_followed() -> None:
    """A renamed repository; also how an answer could try to send us elsewhere."""
    moved = httpx.Response(301, headers={"location": "http://169.254.169.254/"})
    server = Server({"": moved})
    with pytest.raises(GithubNotFound):
        await fetch(server)
    assert len(server.requests) == 1


# ------------------------------------------------------------------------------- pagination


async def test_pages_until_the_projects_start() -> None:
    server = Server({
        "/pulls?1": httpx.Response(200, json=[pull(3), pull(2)], headers=NEXT),
        "/pulls?2": httpx.Response(200, json=[pull(1), pull(9, days=-1)], headers=NEXT),
    })  # fmt: skip
    found = await fetch(server)
    assert [p.number for p in found.pulls or ()] == [3, 2, 1]
    assert server.asked.count("/pulls") == 2
    assert found.partial is False


async def test_ten_pages_at_most_then_the_sync_is_partial() -> None:
    page = httpx.Response(200, json=[commit(1)], headers=NEXT)
    server = Server({"/commits": lambda _r: httpx.Response(200, json=page.json(), headers=NEXT)})
    found = await fetch(server)
    assert server.asked.count("/commits") == 10
    assert found.partial is True
    assert found.commits_complete is False


async def test_reviews_of_the_fifty_latest_pull_requests_only() -> None:
    server = Server({"/pulls": [pull(n, days=n / 100) for n in range(1, 52)]})
    found = await fetch(server)
    reviewed = [a for a in server.asked if a.endswith("/reviews")]
    assert len(reviewed) == 50
    assert reviewed[0] == "/pulls/51/reviews"
    assert "/pulls/1/reviews" not in reviewed
    assert found.partial is True


async def test_an_empty_repository_has_no_commits() -> None:
    server = Server({"/commits": httpx.Response(409, json={"message": "Git Repository is empty."})})
    found = await fetch(server)
    assert found.commits == ()
    assert found.partial is False


# ------------------------------------------------------------------------------------ ETags


async def test_unchanged_lists_answer_304_and_keep_their_etag() -> None:
    def tagged(tag: str, body: Any) -> Callable[[httpx.Request], httpx.Response]:
        def answer(r: httpx.Request) -> httpx.Response:
            if r.headers.get("if-none-match") == tag:
                return httpx.Response(304)
            return httpx.Response(200, json=body, headers={"etag": tag})

        return answer

    server = Server({
        "/pulls": tagged('W/"p"', [pull(1)]), "/commits": tagged('"c"', [commit(1)]),
        "/pulls/1/reviews": tagged('"r"', []),
    })  # fmt: skip
    first = await fetch(server)
    assert first.etags == {
        "pulls": {"etag": 'W/"p"', "partial": False},
        "reviews/1": {"etag": '"r"', "partial": False},
        "commits": {"etag": '"c"', "partial": False},
    }
    server.requests.clear()
    again = await fetch(server, first.etags)
    assert (again.pulls, again.commits, again.reviews) == (None, None, ())
    assert again.etags == first.etags
    # A review changes its pull request, so an unchanged list means no new reviews either.
    assert server.asked == ["", "/pulls", "/commits"]


async def test_an_unchanged_partial_list_is_still_partial() -> None:
    server = Server({"/commits": httpx.Response(304)})
    old = {"commits": {"etag": '"c"', "partial": True}}
    assert (await fetch(server, old)).partial is True


@pytest.mark.parametrize("tag", ["no-quotes", '"a"\r\nX-Evil: 1', '"' + "x" * 300 + '"', ""])
async def test_an_odd_etag_is_not_kept(tag: str) -> None:
    clean = tag.replace("\r\n", " ")  # the transport itself would refuse a line break
    server = Server({"/commits": httpx.Response(200, json=[], headers={"etag": clean})})
    assert "commits" not in (await fetch(server)).etags


# ------------------------------------------------------------------------------- when it fails


async def test_the_rate_limit_stops_at_once_until_the_reset() -> None:
    reset = get_clock().now().replace(microsecond=0) + timedelta(minutes=20)
    headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(reset.timestamp()))}
    limited = httpx.Response(403, headers=headers)
    server, pauses = Server({"/pulls": limited}), []
    with pytest.raises(GithubRateLimited) as caught:
        await fetch(server, pauses=pauses)
    assert caught.value.until == reset
    assert (server.asked, pauses) == (["", "/pulls"], [])


@pytest.mark.parametrize(
    ("status", "headers", "seconds"),
    [
        (429, {"retry-after": "90"}, 90),
        (403, {"retry-after": "60", "x-ratelimit-remaining": "4000"}, 60),
        (429, {}, 3600),
        (403, {"x-ratelimit-remaining": "0"}, 3600),
        (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "soon"}, 3600),
        (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "99999999999"}, 86_400),
        (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1"}, 1),
    ],
)
async def test_how_long_to_wait(status: int, headers: dict[str, str], seconds: int) -> None:
    before = get_clock().now()
    with pytest.raises(GithubRateLimited) as caught:
        await fetch(Server({"": httpx.Response(status, headers=headers)}))
    waited = (caught.value.until - before).total_seconds()
    assert seconds - 1 <= waited <= seconds + 5


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(404),
        httpx.Response(451),
        httpx.Response(200, json={"private": True}),
        httpx.Response(200, json={}),
    ],
)
async def test_missing_or_not_public(answer: httpx.Response) -> None:
    with pytest.raises(GithubNotFound):
        await fetch(Server({"": answer}))


@pytest.mark.parametrize(
    "failure", [httpx.Response(502), httpx.ReadTimeout("slow"), httpx.ConnectError("down")]
)
async def test_a_passing_failure_is_tried_again_with_growing_pauses(failure: Any) -> None:
    answers = [failure, failure, httpx.Response(200, json=[commit(1)])]
    server, pauses = Server({"/commits": lambda _r: _next(answers)}), []
    found = await fetch(server, pauses=pauses)
    assert len(found.commits or ()) == 1
    assert 1 <= pauses[0] <= 1.5
    assert 2 <= pauses[1] <= 3


def _next(answers: list[Any]) -> httpx.Response:
    answer = answers.pop(0)
    if isinstance(answer, Exception):
        raise answer
    return httpx.Response(answer.status_code, content=answer.content)


async def test_github_down_is_unavailable_after_three_retries() -> None:
    server, pauses = Server({"": lambda _r: httpx.Response(500)}), []
    with pytest.raises(GithubUnavailable):
        await fetch(server, pauses=pauses)
    assert (len(server.requests), len(pauses)) == (4, 3)


async def test_the_whole_sync_has_a_budget() -> None:
    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(5)
            raise AssertionError

    with pytest.raises(GithubUnavailable, match="too long"):
        await fetch(Slow(), budget=0.05)


@pytest.mark.parametrize(
    "answers",
    [
        {"": httpx.Response(200, content=b"<html>")},
        {"": httpx.Response(200, json=[])},
        {"": httpx.Response(401)},
        {"": httpx.Response(403, headers={"x-ratelimit-remaining": "10"})},
        {"/pulls": {"message": "x"}},
        {"/pulls": ["x"]},
        {"/pulls": [pull(0)]},
        {"/pulls": [pull(True)]},
        {"/pulls": [pull(1, state="strange")]},
        {"/pulls": [pull(1, created_at="yesterday")]},
        {"/pulls": [pull(1, created_at=None)]},
        {"/pulls": [pull(1, merged_at="2026-12-01T00:00:00")]},
        {"/pulls": [pull(1, user={"login": "<script>"})]},
        {"/pulls": [pull(1, user={"login": 7})]},
        {"/pulls": [pull(1, user="nadia")]},
        {"/commits": [commit(1, sha="../../etc")]},
        {"/commits": [commit(1, commit=None)]},
        {"/pulls": [pull(1)], "/pulls/1/reviews": [{"id": "1", "submitted_at": at(1)}]},
    ],
)
async def test_an_answer_that_makes_no_sense_is_refused(answers: dict[str, Any]) -> None:
    with pytest.raises(GithubInvalid) as caught:
        await fetch(Server(answers))
    assert TOKEN not in str(caught.value)


async def test_an_endless_answer_is_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(github, "MAX_RESPONSE_BYTES", 1000)
    with pytest.raises(GithubInvalid, match="too large"):
        await fetch(Server({"/pulls": httpx.Response(200, content=b" " * 2000)}))


# ------------------------------------------------------------------------------- recordings


async def test_the_recorded_repository_and_nothing_but_who_and_when() -> None:
    since = get_clock().now() - timedelta(hours=2)
    repo = Repo("DevSync-Fixtures", "inventory-board")
    found = await fetch(RecordedGithub(FIXTURES), repo=repo, since=since)
    assert [p.number for p in found.pulls or ()] == [5, 4, 3, 2, 1]
    assert [p.is_open for p in found.pulls or ()] == [True, False, False, False, False]
    assert {r.id for r in found.reviews} == {50, 51, 40, 30, 31, 10}  # 52 is still being written
    assert [c.author for c in found.commits or ()] == [
        "nadia-dev",
        "Nadia-Dev",
        "tanvir-codes",
        None,
    ]
    everything = repr(dataclasses.asdict(found))
    assert "SECRET" not in everything
    assert "example.com" not in everything
    again = await fetch(RecordedGithub(FIXTURES), found.etags, repo=repo, since=since)
    assert (again.pulls, again.commits) == (None, None)


@pytest.mark.parametrize(
    ("name", "error"),
    [("limited", GithubRateLimited), ("private", GithubNotFound), ("absent", GithubNotFound),
     ("broken", GithubInvalid), ("down", GithubUnavailable), ("slow", GithubUnavailable)],
)  # fmt: skip
async def test_the_recorded_failures(name: str, error: type[Exception]) -> None:
    with pytest.raises(error):
        await fetch(RecordedGithub(FIXTURES), repo=Repo("devsync-fixtures", name))


async def test_recordings_answer_nothing_outside_a_repository() -> None:
    async with httpx.AsyncClient(transport=RecordedGithub(FIXTURES)) as http:
        assert (await http.get("https://api.github.com/user")).status_code == 404


def test_which_client_the_settings_choose() -> None:
    real = get_github(make_settings(GITHUB_FIXTURES_DIR="", GITHUB_TOKEN=TOKEN))
    assert real._transport is None
    assert TOKEN not in repr(real)
    recorded = get_github(make_settings(GITHUB_FIXTURES_DIR=FIXTURES))
    assert isinstance(recorded._transport, RecordedGithub)
    production = make_settings(GITHUB_FIXTURES_DIR=FIXTURES, DEVSYNC_ENV=Environment.PRODUCTION)
    with pytest.raises(RuntimeError, match="not allowed in production"):
        get_github(production)
