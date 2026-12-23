"""GitHub REST client (spec §2.4, §14.12; D317). Called from the `github.sync` job only.

It reads who did what and when in one public repository: pull requests, commits, reviews. Nothing
it returns holds code, file names, messages, titles or bodies, because the parsers never read them.

- One host, `https://api.github.com`: the transport refuses any other, redirects aren't followed.
- Every answer is untrusted: size, shape, types and lengths are checked before anything is used.
- ETags: what hasn't changed costs no rate limit and comes back as None ("keep what you have").
- A 5xx or a timeout is tried again up to three times with growing, uneven pauses, and counts
  towards the shared circuit breaker.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.core.circuit_breaker import BreakerOpen, CircuitBreaker
from app.core.clock import get_clock
from app.core.config import Settings
from app.core.github_rules import Repo
from app.core.redis import get_redis

BREAKER = "github"
HOST = "api.github.com"
BASE_URL = f"https://{HOST}"
TIMEOUT = httpx.Timeout(10.0, connect=3.0)
REQUEST_SECONDS = 15.0
BUDGET_SECONDS = 100.0  # the job may run 120 s (§11)
PER_PAGE, MAX_PAGES = 100, 10
REVIEWED_PRS = 50
RETRY_PAUSES = (1.0, 2.0, 4.0)
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_WAIT = timedelta(days=1)
DEFAULT_WAIT = timedelta(hours=1)

_LOGIN = re.compile(r"[A-Za-z0-9_-]{1,90}(?:\[bot\])?")
_SHA = re.compile(r"[0-9a-f]{40,64}")
_ETAG = re.compile(r'(?:W/)?"[\x21\x23-\x7e]{1,200}"')
_OK, _NOT_MODIFIED, _UNAUTHORIZED, _FORBIDDEN, _NOT_FOUND = 200, 304, 401, 403, 404
_CONFLICT, _TOO_MANY = 409, 429
_SERVER_ERROR = 500


class GithubUnavailable(Exception):  # noqa: N818 - reads as the condition
    """No usable answer: unreachable, too slow, a 5xx, or paused by the breaker."""

    def __init__(self, why: str, retry_after: float = 0) -> None:
        self.retry_after = retry_after
        super().__init__(why)


class GithubRateLimited(Exception):  # noqa: N818
    """GitHub's limit is used up until `until`."""

    def __init__(self, until: datetime) -> None:
        self.until = until
        super().__init__("rate limited")


class GithubNotFound(Exception):  # noqa: N818
    """No such repository, it isn't public, or it has moved."""


class GithubInvalid(Exception):  # noqa: N818
    """GitHub answered something this client doesn't understand, or refused the token."""


class ForbiddenHost(Exception):  # noqa: N818
    """Somebody tried to send a request anywhere but to GitHub's API."""


@dataclass(frozen=True)
class Pull:
    number: int
    author: str | None
    created_at: datetime
    updated_at: datetime
    merged_at: datetime | None
    is_open: bool


@dataclass(frozen=True)
class Commit:
    sha: str
    author: str | None
    at: datetime


@dataclass(frozen=True)
class Review:
    id: int
    pull: int
    pull_author: str | None
    author: str | None
    at: datetime


@dataclass(frozen=True)
class Activity:
    """What a sync found. None: unchanged since the last sync, keep the stored rows."""

    pulls: tuple[Pull, ...] | None
    commits: tuple[Commit, ...] | None
    commits_complete: bool
    reviews: tuple[Review, ...]
    partial: bool
    etags: dict[str, Any]


class OnlyGithub(httpx.AsyncBaseTransport):
    """The last gate before the network: any host, scheme or port but GitHub's API is refused."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.scheme != "https" or url.host != HOST or url.port is not None or url.userinfo:
            raise ForbiddenHost(url.host)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


# ------------------------------------------------------------------------------------ parsing


def _dict(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise GithubInvalid("an object was expected")
    return value


def _when(value: Any) -> datetime:
    if not isinstance(value, str) or len(value) > 40:  # noqa: PLR2004 - longer than any timestamp
        raise GithubInvalid("a time was expected")
    try:
        at = datetime.fromisoformat(value)
    except ValueError as exc:
        raise GithubInvalid("a time was expected") from exc
    if at.tzinfo is None:
        raise GithubInvalid("a time zone was expected")
    return at.astimezone(UTC)


def _number(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 2**63:
        raise GithubInvalid("a number was expected")
    return value


def _login(user: Any) -> str | None:
    """None for a deleted account, or a commit whose author has no GitHub account."""
    if user is None:
        return None
    login = _dict(user).get("login")
    if login is None:
        return None
    if not isinstance(login, str) or not _LOGIN.fullmatch(login):
        raise GithubInvalid("a login was expected")
    return login


def parse_pull(row: Any) -> Pull:
    r = _dict(row)
    merged = r.get("merged_at")
    state = r.get("state")
    if state not in ("open", "closed"):
        raise GithubInvalid("unknown pull request state")
    return Pull(
        number=_number(r.get("number")),
        author=_login(r.get("user")),
        created_at=_when(r.get("created_at")),
        updated_at=_when(r.get("updated_at")),
        merged_at=None if merged is None else _when(merged),
        is_open=state == "open",
    )


def parse_commit(row: Any) -> Commit:
    r = _dict(row)
    sha = r.get("sha")
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise GithubInvalid("a commit id was expected")
    # The committer's date is the one `since=` filters by.
    at = _when(_dict(_dict(r.get("commit")).get("committer")).get("date"))
    return Commit(sha, _login(r.get("author")), at)


def parse_review(row: Any, pull: Pull) -> Review | None:
    r = _dict(row)
    if r.get("submitted_at") is None:  # still being written: only its author sees it
        return None
    return Review(
        _number(r.get("id")), pull.number, pull.author, _login(r.get("user")),
        _when(r.get("submitted_at")),
    )  # fmt: skip


# ------------------------------------------------------------------------------------- client


@dataclass(frozen=True)
class _Answer:
    status: int
    body: Any
    etag: str | None
    more: bool


@dataclass
class _Pages:
    rows: list[Any]
    etag: str | None
    complete: bool


@dataclass
class _Sync:
    """One sync's conversation: the ETags it was given, and the ones to keep."""

    http: httpx.AsyncClient
    root: str
    old: Mapping[str, Any]
    kept: dict[str, Any] = field(default_factory=dict)
    partial: bool = False


class GithubClient:
    def __init__(
        self,
        token: str,
        breaker: CircuitBreaker,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        budget_seconds: float = BUDGET_SECONDS,
    ) -> None:
        self._token = token
        self._breaker = breaker
        self._transport = transport
        self._sleep = sleep
        self._budget = budget_seconds

    async def fetch(self, repo: Repo, since: datetime, etags: Mapping[str, Any]) -> Activity:
        """Everything since `since`, all or nothing: any failure raises and nothing is kept."""
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "DevSync",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            async with (
                asyncio.timeout(self._budget),
                httpx.AsyncClient(
                    base_url=BASE_URL,
                    headers=headers,
                    timeout=TIMEOUT,
                    follow_redirects=False,
                    trust_env=False,
                    transport=OnlyGithub(self._transport or httpx.AsyncHTTPTransport()),
                ) as http,
            ):
                sync = _Sync(http, f"/repos/{repo.owner}/{repo.name}", etags)
                return await self._fetch(sync, since)
        except TimeoutError as exc:
            raise GithubUnavailable("the sync took too long") from exc

    async def _fetch(self, sync: _Sync, since: datetime) -> Activity:
        await self._repository(sync)
        pulls = await self._pulls(sync, since)
        reviews: list[Review] = []
        if pulls is None:
            # A review also changes its pull request, so there are no new ones either.
            sync.kept.update({k: v for k, v in sync.old.items() if k.startswith("reviews/")})
        else:
            for pull in pulls[:REVIEWED_PRS]:
                reviews += await self._reviews(sync, pull)
            sync.partial = sync.partial or len(pulls) > REVIEWED_PRS
        commits = await self._commits(sync, since)
        return Activity(
            pulls=None if pulls is None else tuple(pulls),
            commits=None if commits is None else tuple(parse_commit(r) for r in commits.rows),
            commits_complete=commits is not None and commits.complete,
            reviews=tuple(r for r in reviews if r.at >= since),
            partial=sync.partial,
            etags=sync.kept,
        )

    async def _repository(self, sync: _Sync) -> None:
        answer = await self._get(sync, sync.root, {}, None)
        if _dict(answer.body).get("private") is not False:
            raise GithubNotFound

    async def _pulls(self, sync: _Sync, since: datetime) -> list[Pull] | None:
        """Newest change first, until one that last changed before the project started."""
        pages = await self._pages(
            sync, "pulls", f"{sync.root}/pulls",
            {"state": "all", "sort": "updated", "direction": "desc"},
            past=lambda row: parse_pull(row).updated_at < since,
        )  # fmt: skip
        if pages is None:
            return None
        found = {p.number: p for p in map(parse_pull, pages.rows) if p.updated_at >= since}
        return sorted(found.values(), key=lambda p: (p.updated_at, p.number), reverse=True)

    async def _commits(self, sync: _Sync, since: datetime) -> _Pages | None:
        stamp = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return await self._pages(sync, "commits", f"{sync.root}/commits", {"since": stamp})

    async def _reviews(self, sync: _Sync, pull: Pull) -> list[Review]:
        pages = await self._pages(
            sync, f"reviews/{pull.number}", f"{sync.root}/pulls/{pull.number}/reviews", {}
        )
        rows = [] if pages is None else pages.rows
        return [r for r in (parse_review(row, pull) for row in rows) if r is not None]

    async def _pages(
        self, sync: _Sync, key: str, path: str, params: dict[str, str],
        *, past: Callable[[Any], bool] | None = None,
    ) -> _Pages | None:  # fmt: skip
        """All pages of one list, or None when its first page says nothing changed. Only the first
        page has an ETag: these lists start with the newest, so a change always shows there."""
        old = sync.old.get(key)
        old_tag = old.get("etag") if isinstance(old, dict) else None
        pages = _Pages([], None, complete=False)
        for page in range(1, MAX_PAGES + 1):
            query = {**params, "per_page": str(PER_PAGE), "page": str(page)}
            answer = await self._get(sync, path, query, old_tag if page == 1 else None)
            if answer.status == _NOT_MODIFIED:
                sync.kept[key] = old
                sync.partial = sync.partial or bool(_dict(old).get("partial"))
                return None
            if not isinstance(answer.body, list):
                raise GithubInvalid("a list was expected")
            pages.rows += answer.body
            pages.etag = answer.etag if page == 1 else pages.etag
            if not answer.more or (past is not None and answer.body and past(answer.body[-1])):
                pages.complete = True
                break
        if pages.etag is not None:
            sync.kept[key] = {"etag": pages.etag, "partial": not pages.complete}
        sync.partial = sync.partial or not pages.complete
        return pages

    async def _get(
        self, sync: _Sync, path: str, params: dict[str, str], etag: str | None
    ) -> _Answer:
        """One GET, tried again after a 5xx or a timeout."""
        for pause in (*RETRY_PAUSES, None):
            try:
                async with self._breaker.guard():
                    return await self._once(sync.http, path, params, etag)
            except BreakerOpen as exc:
                raise GithubUnavailable(str(exc), exc.retry_after) from exc
            except GithubUnavailable:
                if pause is None:
                    raise
                await self._sleep(pause * (1 + secrets.randbelow(500) / 1000))
        raise GithubUnavailable("unreachable")  # pragma: no cover - the loop returns or raises

    async def _once(
        self, http: httpx.AsyncClient, path: str, params: dict[str, str], etag: str | None
    ) -> _Answer:
        headers = {"If-None-Match": etag} if etag else {}
        try:
            async with (
                asyncio.timeout(REQUEST_SECONDS),
                http.stream("GET", path, params=params, headers=headers) as response,
            ):
                _check_status(response)
                content = bytearray()
                if response.status_code == _OK:
                    async for chunk in response.aiter_bytes():
                        content += chunk
                        if len(content) > MAX_RESPONSE_BYTES:
                            raise GithubInvalid("the answer is too large")
        except (httpx.HTTPError, TimeoutError) as exc:
            raise GithubUnavailable(type(exc).__name__) from exc
        if response.status_code == _NOT_MODIFIED:
            return _Answer(_NOT_MODIFIED, None, etag, more=False)
        if response.status_code == _CONFLICT:  # "Git Repository is empty."
            return _Answer(_OK, [], None, more=False)
        try:
            body = json.loads(content)
        except (ValueError, RecursionError) as exc:
            raise GithubInvalid("the answer is not JSON") from exc
        tag = response.headers.get("etag", "")
        return _Answer(
            _OK, body, tag if _ETAG.fullmatch(tag) else None,
            # Only whether there is a next page; its address is never used.
            more='rel="next"' in response.headers.get("link", ""),
        )  # fmt: skip


def _check_status(response: httpx.Response) -> None:
    status = response.status_code
    if status in (_OK, _NOT_MODIFIED) or (
        status == _CONFLICT and response.request.url.path.endswith("/commits")
    ):
        return
    if status in (_FORBIDDEN, _TOO_MANY):
        until = _blocked_until(response.headers, get_clock().now(), status)
        if until is not None:
            raise GithubRateLimited(until)
    if status >= _SERVER_ERROR:
        raise GithubUnavailable(f"HTTP {status}")
    if status == _NOT_FOUND or httpx.codes.is_redirect(status) or status == 451:  # noqa: PLR2004
        raise GithubNotFound  # a renamed repository answers with a redirect
    raise GithubInvalid(f"HTTP {status}")


def _blocked_until(headers: httpx.Headers, now: datetime, status: int) -> datetime | None:
    """When GitHub's limit (or its short secondary one) ends, at most a day ahead; None when the
    answer isn't about a limit."""
    until: datetime | None = None
    reset, after = headers.get("x-ratelimit-reset", ""), headers.get("retry-after", "")
    if re.fullmatch(r"\d{1,6}", after):
        until = now + timedelta(seconds=int(after))
    elif headers.get("x-ratelimit-remaining") == "0":
        known = re.fullmatch(r"\d{1,11}", reset)
        until = datetime.fromtimestamp(int(reset), UTC) if known else now + DEFAULT_WAIT
    elif status == _TOO_MANY:
        until = now + DEFAULT_WAIT
    if until is None:
        return None
    return min(max(until, now + timedelta(seconds=1)), now + MAX_WAIT)


def get_github(settings: Settings) -> GithubClient:
    """The client the settings ask for: recorded answers when `GITHUB_FIXTURES_DIR` is set, which
    production refuses at startup (D315)."""
    transport: httpx.AsyncBaseTransport | None = None
    if settings.GITHUB_FIXTURES_DIR:
        if settings.is_production:
            raise RuntimeError("recorded GitHub answers are not allowed in production")
        from app.integrations.github_fixtures import RecordedGithub  # noqa: PLC0415

        transport = RecordedGithub(settings.GITHUB_FIXTURES_DIR)
    breaker = CircuitBreaker(BREAKER, get_redis(), counts=(GithubUnavailable,))
    return GithubClient(settings.GITHUB_TOKEN, breaker, transport=transport)
