"""The rules of coding challenges and scored sessions (D311–D314, D327, D331). Pure.

§6.2 has no keys for these, so they are named constants (D63), each pinned by a unit test.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.core.coding_types import CodingStatus, Verdict


@dataclass(frozen=True)
class Language:
    """A language Judge0 1.13.1 runs, and the line-comment marker of its syntax."""

    id: int
    key: str
    name: str
    comment: str


# Confirmed with GET /languages on judge0/judge0:1.13.1 (19 Dec 2026, D311, D343).
CODING_LANGUAGES: dict[int, Language] = {
    lang.id: lang
    for lang in (
        Language(71, "python", "Python 3.8", "#"),
        Language(63, "javascript", "Node.js 12", "//"),
        Language(54, "cpp", "C++ (GCC 9)", "//"),
    )
}

# §14.12 per test. infra/judge0/judge0.conf holds the same values, so neither side can exceed them.
CPU_LIMIT_MS = 2000
WALL_LIMIT_SECONDS = 5
MEMORY_LIMIT_KB = 131_072
OUTPUT_LIMIT_BYTES = 64 * 1024

SOURCE_MAX_BYTES = 64 * 1024
STDIN_MAX_BYTES = 16 * 1024

# A challenge's tests (D313): hard-coding the visible outputs can't pass.
TESTS_MIN, TESTS_MAX = 4, 10
SAMPLES_MIN, SAMPLES_MAX = 1, 3
HIDDEN_MIN = 3

# Scored sessions (D314, D331).
RULES_VERSION = 1
CODING_GRACE = timedelta(seconds=5)
CODING_LEAVE_LIMIT = 3
AUTOSAVE_SECONDS = 30
AUTOSAVES_PER_MINUTE = 6
HEARTBEAT = timedelta(seconds=15)
GAP = timedelta(seconds=60)  # a longer silence is a connection gap (role assessments' rule)
RETIRED_TOKENS = 9
FOCUS_EVENTS_KEPT = 30
SNAPSHOT_CAP = 180
LARGE_INSERT_CHARS = 200
LARGE_INSERT_FLAG = 5
OFFLINE_FLAG = timedelta(minutes=2)
POOL_MIN = 2
RETAKE_DAYS = 30
FREE_ERRORS = 2
SNAPSHOT_RETENTION = timedelta(days=180)
RUN_RETENTION = timedelta(days=30)
SIMILARITY_THRESHOLD = Decimal("0.85")
SIMILARITY_MIN_TOKENS = 60
SIMILARITY_LOOKBACK = timedelta(days=365)
SIMILARITY_MAX_COMPARE = 500
SIMILARITY_BLOCK_DAYS = 180

# A dead worker must not block "one run at a time" for good (D339).
STUCK_RUNNING = timedelta(minutes=2)
STUCK_QUEUED = timedelta(minutes=10)

# Judge0's status ids (GET /statuses on 1.13.1).
JUDGE_PENDING = frozenset({1, 2})
JUDGE_ACCEPTED, JUDGE_WRONG, JUDGE_TIME, JUDGE_COMPILE = 3, 4, 5, 6
JUDGE_RUNTIME = frozenset(range(7, 13))
JUDGE_BROKEN = frozenset({13, 14})
# Why an attempt ended as ERROR (`coding_attempts.error_code`).
JUDGE_INTERNAL = "JUDGE_INTERNAL"
JUDGE_UNAVAILABLE = "JUDGE_UNAVAILABLE"
JUDGE_INVALID = "JUDGE_INVALID"
JUDGE_ABANDONED = "JUDGE_ABANDONED"
JUDGE_STATUS_IDS = frozenset(range(1, 15))


@dataclass(frozen=True)
class JudgeCase:
    """One test to run. `expected` stays in DevSync: it is never sent to Judge0 (D314). None is a
    run on the developer's own input, which has nothing to compare with."""

    stdin: str
    expected: str | None = None
    hidden: bool = False


@dataclass(frozen=True)
class JudgeResult:
    """One validated answer of the judge."""

    status_id: int
    time_ms: int | None = None
    memory_kb: int | None = None
    stdout: str = ""
    stderr: str = ""
    compile_output: str = ""
    truncated: bool = False


@dataclass(frozen=True)
class TestOutcome:
    """One test's verdict, with what the program printed."""

    __test__ = False  # not a pytest class despite the name

    position: int
    hidden: bool
    verdict: Verdict
    result: JudgeResult


@dataclass(frozen=True)
class Judged:
    """An attempt after judging. `outcomes` is empty for COMPILE_ERROR and ERROR."""

    status: CodingStatus
    outcomes: tuple[TestOutcome, ...] = ()
    compile_output: str = ""
    error_code: str | None = None

    @property
    def passed(self) -> int:
        return sum(o.verdict is Verdict.PASSED for o in self.outcomes)


def normalise_output(text: str) -> str:
    """What is compared (D313): `\\r\\n` is `\\n`; trailing spaces and tabs on a line, and trailing
    newlines at the end, don't count. Everything else does."""
    lines = text.replace("\r\n", "\n").split("\n")
    return "\n".join(line.rstrip(" \t") for line in lines).rstrip("\n")


def verdict_for(result: JudgeResult, expected: str | None, memory_limit_kb: int) -> Verdict:
    """Judge0's status to ours (D314). Statuses 6, 13 and 14 end the whole attempt, not a test.

    Judge0 1.13 has no memory status: a program killed for memory looks like a crash, so a crash
    at 95 % of the limit or more is MEMORY_LIMIT."""
    if result.status_id == JUDGE_TIME:
        return Verdict.TIME_LIMIT
    if result.status_id in JUDGE_RUNTIME:
        used = result.memory_kb or 0
        at_limit = used * 100 >= memory_limit_kb * 95
        return Verdict.MEMORY_LIMIT if at_limit else Verdict.RUNTIME_ERROR
    if result.status_id == JUDGE_WRONG:
        return Verdict.WRONG_ANSWER
    if expected is None or normalise_output(result.stdout) == normalise_output(expected):
        return Verdict.PASSED
    return Verdict.WRONG_ANSWER


def judge_outcome(
    cases: Sequence[JudgeCase], results: Sequence[JudgeResult], memory_limit_kb: int
) -> Judged:
    """The whole attempt. A broken judge on any test makes it ERROR: a partial result would score
    the developer on our failure."""
    if len(results) != len(cases) or any(r.status_id in JUDGE_BROKEN for r in results):
        return Judged(CodingStatus.ERROR, error_code=JUDGE_INTERNAL)
    failed_build = next((r for r in results if r.status_id == JUDGE_COMPILE), None)
    if failed_build is not None:
        return Judged(CodingStatus.COMPILE_ERROR, compile_output=failed_build.compile_output)
    outcomes = tuple(
        TestOutcome(i, case.hidden, verdict_for(result, case.expected, memory_limit_kb), result)
        for i, (case, result) in enumerate(zip(cases, results, strict=True), start=1)
    )
    every = all(o.verdict is Verdict.PASSED for o in outcomes)
    return Judged(CodingStatus.PASSED if every else CodingStatus.FAILED, outcomes)


def score_of(passed: int, total: int) -> Decimal:
    """passed / total to 0.001, half up (the timed tests' rule)."""
    if total <= 0:
        return Decimal("0.000")
    return (Decimal(passed) / total).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def problem_with_tests(hidden_flags: Sequence[bool]) -> str | None:
    """Why this list of tests isn't allowed, or None (D313)."""
    hidden = sum(hidden_flags)
    samples = len(hidden_flags) - hidden
    if not TESTS_MIN <= len(hidden_flags) <= TESTS_MAX:
        return f"A challenge needs {TESTS_MIN} to {TESTS_MAX} tests."
    if not SAMPLES_MIN <= samples <= SAMPLES_MAX:
        return f"A challenge needs {SAMPLES_MIN} to {SAMPLES_MAX} sample tests."
    if hidden < HIDDEN_MIN:
        return f"A challenge needs at least {HIDDEN_MIN} hidden tests."
    if hidden <= samples:
        return "There must be more hidden tests than sample tests."
    return None


def hash_of_tests(tests: Sequence[tuple[str, str, bool]]) -> str:
    """SHA-256 of the ordered (stdin, expected, hidden) list: what a verification proves (D327)."""
    canonical = json.dumps([list(t) for t in tests], ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def utf8_size(text: str) -> int:
    """Bytes, not characters: the limits are on what is stored and sent."""
    return len(text.encode("utf-8", "surrogatepass"))
