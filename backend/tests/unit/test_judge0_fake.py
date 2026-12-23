"""The fake judge (D315): it answers by directive, in Judge0's shape, and never runs the code."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.coding_rules import MEMORY_LIMIT_KB, JudgeCase, Judged, judge_outcome
from app.core.coding_types import CodingStatus, Verdict
from app.integrations.judge0 import JudgeInvalid, JudgeUnavailable
from app.integrations.judge0_fake import FakeJudge0

pytestmark = pytest.mark.unit
CASES = [JudgeCase(str(i), f"out {i}\n", hidden=i > 2) for i in range(1, 7)]


async def judge(source: str, language_id: int = 71, cases: list[JudgeCase] = CASES) -> Judged:
    results = await FakeJudge0().run(source=source, language_id=language_id, cases=cases,
                                     time_limit_ms=2000, memory_limit_kb=128_000)  # fmt: skip
    return judge_outcome(cases, results, 128_000)


@pytest.mark.parametrize(
    ("source", "language", "status", "passed"),
    [
        ("print(1)", 71, CodingStatus.PASSED, 6),  # no directive: a reference solution verifies
        ("# devsync-fake: pass", 71, CodingStatus.PASSED, 6),
        ("x = 1\n  # devsync-fake: fail 2\n", 71, CodingStatus.FAILED, 4),
        ("// devsync-fake: fail", 63, CodingStatus.FAILED, 5),
        ("//devsync-fake:fail 6", 54, CodingStatus.FAILED, 0),
        ("# devsync-fake: compile-error", 71, CodingStatus.COMPILE_ERROR, 0),
        ("// devsync-fake: fail 2", 71, CodingStatus.PASSED, 6),  # not a Python comment
        ("# devsync-fake: explode", 71, CodingStatus.PASSED, 6),
    ],
)
async def test_directives(source: str, language: int, status: CodingStatus, passed: int) -> None:
    judged = await judge(source, language)
    assert (judged.status, judged.passed) == (status, passed)


async def test_fail_takes_the_last_tests() -> None:
    judged = await judge("# devsync-fake: fail 2")
    assert [o.position for o in judged.outcomes if o.verdict is Verdict.WRONG_ANSWER] == [5, 6]


@pytest.mark.parametrize(
    ("kind", "verdict"),
    [("time-limit", Verdict.TIME_LIMIT), ("memory-limit", Verdict.MEMORY_LIMIT),
     ("runtime-error", Verdict.RUNTIME_ERROR)],
)  # fmt: skip
async def test_limits_and_crashes(kind: str, verdict: Verdict) -> None:
    judged = await judge(f"# devsync-fake: {kind}")
    assert {o.verdict for o in judged.outcomes} == {verdict}


async def test_failures_of_the_judge_itself() -> None:
    with pytest.raises(JudgeUnavailable):
        await judge("# devsync-fake: unavailable")
    with pytest.raises(JudgeInvalid):
        await judge("# devsync-fake: invalid")


async def test_own_input_is_echoed_and_nothing_is_executed(tmp_path: Path) -> None:
    target = tmp_path / "made-by-the-code"
    judged = await judge(f"open({str(target)!r}, 'w').write('x')", cases=[JudgeCase("hello")])
    assert judged.outcomes[0].result.stdout == "hello"
    assert not target.exists()
    assert MEMORY_LIMIT_KB == 131_072
