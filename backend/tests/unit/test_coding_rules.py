"""The coding rules (D311, D313, D314, D327, D331): constants, comparison, verdicts, test sets."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core import coding_rules as rules
from app.core.coding_rules import JudgeCase, JudgeResult, judge_outcome, verdict_for
from app.core.coding_types import CodingStatus, Verdict

pytestmark = pytest.mark.unit
LIMIT = rules.MEMORY_LIMIT_KB


def test_the_named_constants_are_the_decided_values() -> None:
    assert {k: (v.key, v.comment) for k, v in rules.CODING_LANGUAGES.items()} == {
        71: ("python", "#"), 63: ("javascript", "//"), 54: ("cpp", "//"),
    }  # fmt: skip
    assert (rules.CPU_LIMIT_MS, rules.WALL_LIMIT_SECONDS, rules.MEMORY_LIMIT_KB) == (
        2000, 5, 131_072,
    )  # fmt: skip
    assert rules.OUTPUT_LIMIT_BYTES == rules.SOURCE_MAX_BYTES == 65_536
    assert rules.STDIN_MAX_BYTES == 16_384
    assert rules.CODING_LEAVE_LIMIT == 3
    assert timedelta(seconds=5) == rules.CODING_GRACE
    assert rules.AUTOSAVE_SECONDS == 30
    assert rules.SNAPSHOT_CAP == 180
    assert (rules.AUTOSAVES_PER_MINUTE, rules.RETIRED_TOKENS, rules.FOCUS_EVENTS_KEPT) == (6, 9, 30)
    assert (timedelta(seconds=15), timedelta(seconds=60)) == (rules.HEARTBEAT, rules.GAP)
    assert (rules.LARGE_INSERT_CHARS, rules.LARGE_INSERT_FLAG) == (200, 5)
    assert timedelta(minutes=2) == rules.OFFLINE_FLAG
    assert (rules.POOL_MIN, rules.RETAKE_DAYS, rules.FREE_ERRORS) == (2, 30, 2)
    assert Decimal("0.85") == rules.SIMILARITY_THRESHOLD
    assert rules.SIMILARITY_MIN_TOKENS == 60
    assert timedelta(days=365) == rules.SIMILARITY_LOOKBACK
    assert rules.SIMILARITY_MAX_COMPARE == 500
    assert timedelta(days=180) == rules.SNAPSHOT_RETENTION
    assert timedelta(days=30) == rules.RUN_RETENTION
    assert rules.SIMILARITY_BLOCK_DAYS == 180


@pytest.mark.parametrize(
    ("printed", "expected", "same"),
    [
        ("1 2\n", "1 2", True),
        ("1 2  \t\r\n3\r\n\r\n", "1 2\n3", True),
        (" 1", "1", False),  # leading spaces count
        ("1\n\n2", "1\n2", False),  # so do blank lines in the middle
        ("1  2", "1 2", False),
        ("Yes", "yes", False),
        ("", "\n\n", True),
        ("a\rb", "a\nb", False),
    ],
)
def test_output_comparison(printed: str, expected: str, same: bool) -> None:
    assert (rules.normalise_output(printed) == rules.normalise_output(expected)) is same


@given(st.text())
def test_normalising_twice_changes_nothing(text: str) -> None:
    once = rules.normalise_output(text)
    assert rules.normalise_output(once) == once


@pytest.mark.parametrize(
    ("status", "memory", "stdout", "verdict"),
    [
        (3, 100, "ok", Verdict.PASSED),
        (3, 100, "no", Verdict.WRONG_ANSWER),
        (3, LIMIT, "ok", Verdict.PASSED),  # using the memory isn't a failure by itself
        (4, 100, "ok", Verdict.WRONG_ANSWER),
        (5, LIMIT, "", Verdict.TIME_LIMIT),
        *[(s, 100, "ok", Verdict.RUNTIME_ERROR) for s in range(7, 13)],
        *[(s, LIMIT, "", Verdict.MEMORY_LIMIT) for s in range(7, 13)],
        (11, 124_519, "", Verdict.MEMORY_LIMIT),  # 95 % of 131 072 is 124 518.4
        (11, 124_518, "", Verdict.RUNTIME_ERROR),
        (11, None, "", Verdict.RUNTIME_ERROR),
    ],
)
def test_verdicts(status: int, memory: int | None, stdout: str, verdict: Verdict) -> None:
    result = JudgeResult(status_id=status, memory_kb=memory, stdout=stdout)
    assert verdict_for(result, "ok", LIMIT) is verdict


CASES = [JudgeCase("1", "a"), JudgeCase("2", "b", hidden=True), JudgeCase("3", "c", hidden=True)]


def _results(*pairs: tuple[int, str]) -> list[JudgeResult]:
    return [JudgeResult(status_id=s, stdout=out, memory_kb=1) for s, out in pairs]


def test_an_attempt_passes_only_when_every_test_does() -> None:
    good = judge_outcome(CASES, _results((3, "a"), (3, "b"), (3, "c")), LIMIT)
    assert (good.status, good.passed) == (CodingStatus.PASSED, 3)
    bad = judge_outcome(CASES, _results((3, "a"), (5, ""), (3, "c")), LIMIT)
    assert (bad.status, bad.passed) == (CodingStatus.FAILED, 2)
    assert [(o.position, o.hidden, o.verdict) for o in bad.outcomes] == [
        (1, False, Verdict.PASSED), (2, True, Verdict.TIME_LIMIT), (3, True, Verdict.PASSED),
    ]  # fmt: skip


@pytest.mark.parametrize("broken", [13, 14])
def test_a_broken_judge_is_never_the_developers_result(broken: int) -> None:
    judged = judge_outcome(CASES, _results((3, "a"), (broken, ""), (6, "")), LIMIT)
    assert judged == rules.Judged(CodingStatus.ERROR, error_code=rules.JUDGE_INTERNAL)
    assert judge_outcome(CASES, _results((3, "a")), LIMIT).status is CodingStatus.ERROR


def test_a_compile_error_ends_the_attempt_with_its_output() -> None:
    results = [JudgeResult(status_id=6, compile_output="line 1: boom")] * 3
    judged = judge_outcome(CASES, results, LIMIT)
    assert judged == rules.Judged(CodingStatus.COMPILE_ERROR, compile_output="line 1: boom")


def test_a_run_on_own_input_has_nothing_to_compare() -> None:
    judged = judge_outcome([JudgeCase("5")], _results((3, "whatever")), LIMIT)
    assert judged.status is CodingStatus.PASSED


@pytest.mark.parametrize(
    ("passed", "total", "score"),
    [(0, 6, "0.000"), (6, 6, "1.000"), (2, 3, "0.667"), (1, 6, "0.167"), (1, 8, "0.125"),
     (0, 0, "0.000")],
)  # fmt: skip
def test_score_is_passed_over_total_half_up(passed: int, total: int, score: str) -> None:
    assert str(rules.score_of(passed, total)) == score


@pytest.mark.parametrize(
    ("samples", "hidden", "problem"),
    [
        (1, 3, None), (2, 3, None), (2, 4, None), (3, 4, None), (3, 7, None), (1, 9, None),
        (0, 4, "sample tests"), (4, 5, "sample tests"), (1, 2, "4 to 10 tests"),
        (3, 8, "4 to 10 tests"), (2, 2, "at least 3 hidden"), (3, 3, "more hidden"),
    ],
)  # fmt: skip
def test_the_tests_of_a_challenge_are_checked_as_a_set(
    samples: int, hidden: int, problem: str | None
) -> None:
    found = rules.problem_with_tests([False] * samples + [True] * hidden)
    assert found is None if problem is None else problem in str(found)


def test_the_tests_hash_covers_order_content_and_visibility() -> None:
    a, b = ("1", "x", False), ("2", "y", True)
    base = rules.hash_of_tests([a, b])
    assert len(base) == 64
    assert rules.hash_of_tests([a, b]) == base
    assert base not in {
        rules.hash_of_tests([b, a]),
        rules.hash_of_tests([a, ("2", "y", False)]),
        rules.hash_of_tests([a, ("2", "z", True)]),
        rules.hash_of_tests([a]),
        rules.hash_of_tests([("1x", "", False), b]),  # fields can't run together
    }


def test_sizes_count_bytes_not_characters() -> None:
    assert rules.utf8_size("abc") == 3
    assert rules.utf8_size("বাংলা") == 15
