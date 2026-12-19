"""Enums of coding challenges and GitHub data (spec §7.2, §7.5; D312, D314, D318).

They live in `core` so the pure rules, the models and the API share one definition.
"""

from __future__ import annotations

import enum


class ChallengePurpose(enum.StrEnum):
    """Practice problems are open and never scored; assessment problems are never listed (D312)."""

    PRACTICE = "PRACTICE"
    ASSESSMENT = "ASSESSMENT"


class CodingStatus(enum.StrEnum):
    """`coding_attempts.status` (D314). Only a scored session is ever IN_PROGRESS."""

    IN_PROGRESS = "IN_PROGRESS"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    COMPILE_ERROR = "COMPILE_ERROR"
    ERROR = "ERROR"


class Verdict(enum.StrEnum):
    """The result of one test (D314)."""

    PASSED = "PASSED"
    WRONG_ANSWER = "WRONG_ANSWER"
    TIME_LIMIT = "TIME_LIMIT"
    MEMORY_LIMIT = "MEMORY_LIMIT"
    RUNTIME_ERROR = "RUNTIME_ERROR"


class GithubEventKind(enum.StrEnum):
    COMMIT = "COMMIT"
    PULL_REQUEST = "PULL_REQUEST"
    REVIEW = "REVIEW"


class GithubSyncStatus(enum.StrEnum):
    """`github_syncs.status` (D318). A failed sync never deletes earlier data."""

    NEVER = "NEVER"
    RUNNING = "RUNNING"
    OK = "OK"
    PARTIAL = "PARTIAL"
    RATE_LIMITED = "RATE_LIMITED"
    UNAVAILABLE = "UNAVAILABLE"
    NOT_FOUND = "NOT_FOUND"
    FAILED = "FAILED"


# A judged attempt: these never change again.
FINAL_STATUSES = frozenset(
    {CodingStatus.PASSED, CodingStatus.FAILED, CodingStatus.COMPILE_ERROR, CodingStatus.ERROR}
)
# Judged on its merits, so it has a score. ERROR is ours and is never scored.
SCORED_STATUSES = FINAL_STATUSES - {CodingStatus.ERROR}
