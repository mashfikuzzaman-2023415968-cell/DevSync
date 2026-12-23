"""GitHub evidence without any I/O (D316, D318, D320, D332): which repository addresses are
accepted, whose login is whose, and what the stored events add up to.

A repository address is only ever taken apart here: the server never fetches it. The client builds
its own `https://api.github.com/repos/{owner}/{name}` from the two validated parts.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime

from app.core.clock import DISPLAY_TZ
from app.core.coding_types import GithubEventKind

# GitHub's own username rule, also the profile's check.
GITHUB_USERNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPO_NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")
_ADDRESS = re.compile(r"https://([^/]+)/([^/]+)/([^/]+)(/?)")
_HOST = "github.com"
_GIT = ".git"
BAD_REPO_URL = "Enter a GitHub repository address like https://github.com/owner/repo"


@dataclass(frozen=True)
class Repo:
    owner: str
    name: str

    @property
    def url(self) -> str:
        """The one form that is stored."""
        return f"https://{_HOST}/{self.owner}/{self.name}"


def parse_repo_url(text: str) -> Repo | None:
    """`https://github.com/<owner>/<repo>`, with one trailing `/` or a `.git` removed; None for
    anything else. Each part is matched against what is allowed, so `@`, ports, queries, fragments,
    percent-encoding, look-alike letters, spaces and control characters have no way in."""
    found = _ADDRESS.fullmatch(text)
    if found is None:
        return None
    host, owner, name, slash = found.groups()
    if not slash and name.lower().endswith(_GIT):
        name = name[: -len(_GIT)]
    if (
        host.lower() != _HOST
        or not GITHUB_USERNAME.fullmatch(owner)
        or not _REPO_NAME.fullmatch(name)
        or name in {".", ".."}
        or name.lower().endswith(_GIT)
    ):
        return None
    return Repo(owner, name)


def owners_of(usernames: Iterable[tuple[uuid.UUID, str | None]]) -> dict[str, uuid.UUID]:
    """Lower-case login → member (D320). A username that two members both claim belongs to neither:
    nobody can collect a teammate's work by typing their login."""
    pairs = [(name.lower(), uid) for uid, name in usernames if name]
    claims = Counter(name for name, _uid in pairs)
    return {name: uid for name, uid in pairs if claims[name] == 1}


@dataclass(frozen=True)
class Event:
    """One stored `github_events` row, as the counting sees it."""

    kind: GithubEventKind
    external_id: str
    developer_id: uuid.UUID | None
    occurred_at: datetime
    merged_at: datetime | None = None
    author_login: str | None = None
    # Reviews: whose pull request.
    pr_author_id: uuid.UUID | None = None
    pr_author_login: str | None = None

    @property
    def pr_number(self) -> str:
        """A review is stored as `<pull request>#<review>`, a pull request by its number."""
        return self.external_id.split("#", 1)[0]


@dataclass(frozen=True)
class Stats:
    merged_prs: int = 0
    opened_prs: int = 0
    reviews_given: int = 0
    active_days: int = 0
    commits: int = 0


def is_own_review(e: Event) -> bool:
    """GitHub also records an author's replies on their own pull request as reviews."""
    if e.pr_author_login is None or e.author_login is None:
        return False
    return e.pr_author_login.lower() == e.author_login.lower()


def stats_by_member(events: Iterable[Event], start: datetime) -> dict[uuid.UUID, Stats]:
    """Everyone's totals since the project's start. A merged pull request counts by its merge date,
    an opened one by its creation. `reviews_given` counts the pull requests someone else wrote that
    the member reviewed, once each: every reply in a review thread is a "review" to GitHub, so
    counting rows would reward chatter."""
    merged: Counter[uuid.UUID] = Counter()
    opened: Counter[uuid.UUID] = Counter()
    commits: Counter[uuid.UUID] = Counter()
    reviewed: defaultdict[uuid.UUID, set[str]] = defaultdict(set)
    days: defaultdict[uuid.UUID, set[object]] = defaultdict(set)
    for e in events:
        who = e.developer_id
        if who is None:
            continue
        if e.merged_at is not None and e.merged_at >= start:
            merged[who] += 1
        if e.occurred_at < start:
            continue
        days[who].add(e.occurred_at.astimezone(DISPLAY_TZ).date())
        if e.kind is GithubEventKind.PULL_REQUEST:
            opened[who] += 1
        elif e.kind is GithubEventKind.COMMIT:
            commits[who] += 1
        elif not is_own_review(e):
            reviewed[who].add(e.pr_number)
    return {
        who: Stats(merged[who], opened[who], len(reviewed[who]), len(days[who]), commits[who])
        for who in {*merged, *days}
    }


def reviews_on_teammates(
    events: Iterable[Event], team: Collection[uuid.UUID], member: uuid.UUID
) -> int:
    """§9.1.5's code reviews given on teammates' pull requests (D332): distinct pull requests whose
    author is another member of this team."""
    return len({
        e.pr_number for e in events
        if e.kind is GithubEventKind.REVIEW and e.developer_id == member
        and e.pr_author_id is not None and e.pr_author_id != member and e.pr_author_id in team
    })  # fmt: skip
