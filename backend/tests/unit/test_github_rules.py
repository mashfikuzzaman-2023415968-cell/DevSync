"""Repository addresses (§14.12 SSRF, D316), login matching (D320) and counting (D318, D332).

Modules driven: `app/core/github_rules.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.coding_types import GithubEventKind
from app.core.github_rules import (
    Event,
    Repo,
    Stats,
    owners_of,
    parse_repo_url,
    reviews_on_teammates,
    stats_by_member,
)

pytestmark = pytest.mark.unit
A, B, C = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
START = datetime(2026, 11, 30, 18, 0, tzinfo=UTC)  # 1 December, 00:00 in Dhaka


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("https://github.com/octo/repo", "https://github.com/octo/repo"),
        ("https://github.com/octo/repo/", "https://github.com/octo/repo"),
        ("https://github.com/octo/repo.git", "https://github.com/octo/repo"),
        ("https://GitHub.com/Octo-Cat/My.Repo_1", "https://github.com/Octo-Cat/My.Repo_1"),
        ("https://github.com/o/.github", "https://github.com/o/.github"),
        (
            f"https://github.com/{'a' * 39}/{'b' * 100}",
            f"https://github.com/{'a' * 39}/{'b' * 100}",
        ),
    ],
)
def test_addresses_are_accepted_and_normalised(typed: str, stored: str) -> None:
    repo = parse_repo_url(typed)
    assert repo is not None
    assert repo.url == stored


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "github.com/octo/repo",
        "http://github.com/octo/repo",
        "ssh://git@github.com/octo/repo",
        "git@github.com:octo/repo.git",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://gitlab.com/octo/repo",
        "https://github.com.evil.com/octo/repo",
        "https://evilgithub.com/octo/repo",
        "https://www.github.com/octo/repo",
        "https://api.github.com/octo/repo",
        "https://github.com@evil.com/a/b",
        "https://evil.com@github.com/a/b",
        "https://user:pass@github.com/a/b",
        "https://github.com:443/a/b",
        "https://github.com:8080/a/b",
        "https://127.0.0.1/a/b",
        "https://[::1]/a/b",
        "https://169.254.169.254/latest/meta-data",
        "https://2130706433/a/b",
        "https://localhost/a/b",
        "https://postgres/a/b",
        "https://postgres:5432/a/b",
        "https://github.com%2eevil.com/a/b",
        "https://github.com/%6fcto/repo",
        "https://github.com/octo/re%2Fpo",
        "https://github.com/octo%2f..%2fadmin/repo",
        "https://g\u0456thub.com/octo/repo",  # a Cyrillic letter
        "https://xn--gthub-n4a.com/octo/repo",
        "https://github.com/ócto/repo",
        "https://github.com/octo/repo/issues",
        "https://github.com/octo/repo//",
        "https://github.com//repo",
        "https://github.com/octo/",
        "https://github.com/octo",
        "https://github.com/",
        "https://github.com/octo/repo?x=1",
        "https://github.com/octo/repo#readme",
        "https://github.com/octo/.",
        "https://github.com/octo/..",
        "https://github.com/../repo",
        "https://github.com/octo/.git",
        "https://github.com/octo/repo.git/",
        "https://github.com/octo/repo.git.git",
        " https://github.com/octo/repo",
        "https://github.com/octo/repo ",
        "https://github.com/octo/repo\n",
        "https://github.com/octo\t/repo",
        "https://github.com/octo/re\x00po",
        "https://github.com\\@evil.com/a/b",
        "https://github.com/-octo/repo",
        f"https://github.com/{'a' * 40}/repo",
        f"https://github.com/octo/{'b' * 101}",
        "HTTPS://github.com/octo/repo",
    ],
)
def test_anything_else_is_refused(typed: str) -> None:
    assert parse_repo_url(typed) is None


@given(st.text(max_size=80))
def test_whatever_is_accepted_is_only_two_plain_names(tail: str) -> None:
    for typed in (tail, f"https://github.com/{tail}", f"https://github.com/octo/{tail}"):
        repo = parse_repo_url(typed)
        if repo is not None:
            assert (repo.owner + repo.name).isascii()
            assert not set(repo.owner + repo.name) & set("/\\@:?#% \t\r\n")
            assert parse_repo_url(repo.url) == repo


def test_logins_match_without_case_and_a_shared_one_belongs_to_nobody() -> None:
    assert owners_of([(A, "Nadia-Dev"), (B, "tanvir"), (C, None)]) == {"nadia-dev": A, "tanvir": B}
    assert owners_of([(A, "nadia-dev"), (B, "NADIA-DEV"), (C, "c")]) == {"c": C}


def _event(kind: GithubEventKind, who: uuid.UUID | None, ref: str, **kw: object) -> Event:
    return Event(kind, ref, who, **{"occurred_at": START, **kw})  # type: ignore[arg-type]


PULL, COMMIT, REVIEW = (
    GithubEventKind.PULL_REQUEST,
    GithubEventKind.COMMIT,
    GithubEventKind.REVIEW,
)


def test_totals_since_the_project_started() -> None:
    before, day = START - timedelta(seconds=1), timedelta(days=1)
    events = [
        _event(PULL, A, "1", occurred_at=before, merged_at=START),  # opened before, merged after
        _event(PULL, A, "2"),
        _event(COMMIT, A, "a", occurred_at=before),
        _event(COMMIT, A, "b", occurred_at=START + day - timedelta(seconds=1)),  # the same date
        _event(COMMIT, A, "c", occurred_at=START + day),  # the next date in Dhaka
        _event(PULL, B, "3", occurred_at=before, merged_at=before),
        _event(COMMIT, None, "d"),
    ]
    assert stats_by_member(events, START) == {
        A: Stats(merged_prs=1, opened_prs=1, reviews_given=0, active_days=2, commits=2)
    }


def test_a_pull_request_reviewed_many_times_counts_once_and_your_own_never() -> None:
    theirs = {"pr_author_login": "Nadia", "pr_author_id": A, "author_login": "tanvir"}
    events = [
        _event(REVIEW, B, "7#1", **theirs),
        _event(REVIEW, B, "7#2", **theirs),
        _event(REVIEW, B, "8#3", **theirs),
        _event(REVIEW, A, "7#4", pr_author_login="nadia", pr_author_id=A, author_login="Nadia"),
        _event(REVIEW, B, "9#5", pr_author_login="bot[bot]", author_login="tanvir"),
    ]
    found = stats_by_member(events, START)
    assert found[B].reviews_given == 3
    assert found[A].reviews_given == 0
    # Towards teamwork (D332): only teammates' pull requests.
    assert reviews_on_teammates(events, {A, B}, B) == 2
    assert reviews_on_teammates(events, {A, B}, A) == 0
    assert reviews_on_teammates(events, {B, C}, B) == 0


def test_the_stored_form_round_trips() -> None:
    assert parse_repo_url(Repo("o", "r").url) == Repo("o", "r")
