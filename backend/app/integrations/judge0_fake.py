"""A judge that never runs code (D315), for tests, E2E and laptops where Judge0 can't run.

The submitted source is never executed or interpreted. One directive in a comment chooses the
answer; without one every test passes, so reference solutions verify. Answers are built in
Judge0's own shape and go through the real client's validation.

    devsync-fake: pass | fail N (the last N tests) | compile-error | time-limit | memory-limit
                  | runtime-error | invalid | unavailable
"""

from __future__ import annotations

import base64
import re
from collections.abc import Sequence
from typing import Any

from app.core.coding_rules import CODING_LANGUAGES, MEMORY_LIMIT_KB, JudgeCase, JudgeResult
from app.integrations.judge0 import JudgeUnavailable, parse_result

_OUTCOMES = "pass|fail|compile-error|time-limit|memory-limit|runtime-error|invalid|unavailable"


def directive(source: str, language_id: int) -> tuple[str, int]:
    """The first directive written as a comment of this language, and its number (1 if none)."""
    marker = re.escape(CODING_LANGUAGES[language_id].comment)
    found = re.search(
        rf"^[ \t]*{marker}[ \t]*devsync-fake:[ \t]*({_OUTCOMES})(?:[ \t]+(\d{{1,2}}))?[ \t]*$",
        source,
        re.MULTILINE,
    )
    return (found[1], int(found[2] or 1)) if found else ("pass", 0)


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class FakeJudge0:
    """Implements `app.integrations.judge0.Judge`."""

    async def run(
        self,
        *,
        source: str,
        language_id: int,
        cases: Sequence[JudgeCase],
        time_limit_ms: int,
        memory_limit_kb: int,
    ) -> list[JudgeResult]:
        kind, number = directive(source, language_id)
        if kind == "unavailable":
            raise JudgeUnavailable("the fake judge was told to be unavailable")
        limit = min(memory_limit_kb, MEMORY_LIMIT_KB)
        rows: list[dict[str, Any]] = []
        for i, case in enumerate(cases):
            row: dict[str, Any] = {"status_id": 3, "time": "0.012", "memory": 9216,
                                   "stdout": _b64(case.expected if case.expected is not None
                                                  else case.stdin)}  # fmt: skip
            if kind == "fail" and i >= len(cases) - number:
                row["stdout"] = _b64("wrong answer\n")
            elif kind == "compile-error":
                row = {"status_id": 6, "compile_output": _b64("main: syntax error on line 1\n")}
            elif kind == "time-limit":
                row = {"status_id": 5, "time": str(time_limit_ms / 1000), "memory": 9216}
            elif kind == "memory-limit":
                row = {"status_id": 11, "time": "0.2", "memory": limit, "stderr": _b64("Killed\n")}
            elif kind == "runtime-error":
                row = {"status_id": 11, "time": "0.01", "memory": 9216,
                       "stderr": _b64("Error: something went wrong\n")}  # fmt: skip
            elif kind == "invalid":
                row["status_id"] = 99
            rows.append(row)
        return [parse_result(row) for row in rows]
