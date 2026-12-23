"""Hostile programs on the real Judge0 (spec §14.12, §16.4; FR-SKILL-*; D330).

Needs the `sandbox` profile and a host where Judge0 can run (cgroup v1, docs/TESTING.md):

    docker compose … --profile sandbox up -d --wait
    docker compose … run --rm tests pytest -m sandbox

Without Judge0 they skip, except with JUDGE0_REQUIRED=1 (the gate), where they fail.
Modules driven: `scripts/judge0_isolation_check.py`, `app/integrations/judge0.py`.
"""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from app.core.coding_rules import CPU_LIMIT_MS, MEMORY_LIMIT_KB, JudgeCase, judge_outcome
from app.core.coding_types import CodingStatus
from app.integrations.judge0 import Judge
from scripts import judge0_isolation_check as isolation
from scripts.seed_integrations import load_challenges

pytestmark = pytest.mark.sandbox
URL = os.environ.get("JUDGE0_SANDBOX_URL", "")
TOKEN = os.environ.get("JUDGE0_AUTH_TOKEN", "")
CPP = 54
NODE = 63


@pytest.fixture(scope="module", autouse=True)
def reachable() -> None:
    try:
        up = bool(URL) and httpx.get(
            f"{URL}/languages", headers={"X-Auth-Token": TOKEN}, timeout=10, trust_env=False
        ).is_success  # fmt: skip
    except httpx.HTTPError:
        up = False
    if up:
        return
    if os.environ.get("JUDGE0_REQUIRED") == "1":
        pytest.fail("Judge0 isn't reachable, and JUDGE0_REQUIRED=1")
    pytest.skip("Judge0 isn't reachable")


@pytest.fixture
def judge() -> Judge:
    return isolation.make_judge(URL, TOKEN)


@pytest.fixture
def api_stays_up() -> Iterator[None]:
    """Asks the API for its health twice a second while the attack runs."""
    stop, failures, asked = threading.Event(), [], []

    def watch() -> None:
        while not stop.is_set():
            try:
                answer = httpx.get(
                    "http://api:8000/api/v1/health", timeout=5, trust_env=False,
                    headers={"Host": "localhost"},
                )  # fmt: skip
                asked.append(answer.status_code)
                if not answer.is_success:
                    failures.append(str(answer.status_code))
            except httpx.HTTPError as exc:
                failures.append(type(exc).__name__)
            stop.wait(0.5)

    thread = threading.Thread(target=watch)
    thread.start()
    yield
    stop.set()
    thread.join()
    assert asked
    assert failures == []


def _run(judge: Judge, check: isolation.Check) -> None:
    async def both() -> list[str]:
        return await isolation.run_all(judge, [check])

    assert asyncio.run(both()) == []


def test_judge0_answers_nobody_without_the_token() -> None:
    assert asyncio.run(isolation.refuses_strangers(URL)) is None


def test_submitted_code_reaches_no_network(judge: Judge) -> None:
    with isolation.open_port() as port:
        for check in isolation.network_checks(port):
            _run(judge, check)


@pytest.mark.usefixtures("api_stays_up")
@pytest.mark.parametrize(
    "check", isolation.containment_checks([TOKEN]), ids=lambda c: c.name.replace(" ", "-")
)
def test_a_hostile_program_is_contained(judge: Judge, check: isolation.Check) -> None:
    _run(judge, check)


@pytest.mark.parametrize(
    ("language", "source"),
    [
        (isolation.PYTHON, isolation.HELLO),
        (NODE, "const n = +require('fs').readFileSync(0, 'utf8');\nconsole.log(n * 2);\n"),
        (CPP, "#include <iostream>\nint main() { int n; std::cin >> n; std::cout << n * 2; }\n"),
    ],
    ids=["python", "javascript", "cpp"],
)
def test_every_language_compiles_and_runs(judge: Judge, language: int, source: str) -> None:
    cases = [JudgeCase("21\n", "42\n"), JudgeCase("-4\n", "-8\n", hidden=True)]
    results = asyncio.run(
        judge.run(
            source=source,
            language_id=language,
            cases=cases,
            time_limit_ms=CPU_LIMIT_MS,
            memory_limit_kb=MEMORY_LIMIT_KB,
        )
    )
    assert judge_outcome(cases, results, MEMORY_LIMIT_KB).status is CodingStatus.PASSED


def test_a_program_that_does_not_compile(judge: Judge) -> None:
    cases = [JudgeCase("", "")]
    results = asyncio.run(
        judge.run(
            source="int main() { return missing; }\n",
            language_id=CPP,
            cases=cases,
            time_limit_ms=CPU_LIMIT_MS,
            memory_limit_kb=MEMORY_LIMIT_KB,
        )
    )
    judged = judge_outcome(cases, results, MEMORY_LIMIT_KB)
    assert judged.status is CodingStatus.COMPILE_ERROR
    assert "missing" in judged.compile_output


@pytest.mark.parametrize("challenge", load_challenges(), ids=lambda c: c["title"].replace(" ", "-"))
def test_every_seeded_reference_solution_passes_its_tests(
    judge: Judge, challenge: dict[str, Any]
) -> None:
    """The seed stores its challenges as verified (D327): this is the proof."""
    cases = [JudgeCase(t["stdin"], t["expected_stdout"], t["hidden"]) for t in challenge["tests"]]
    results = asyncio.run(
        judge.run(
            source=challenge["solution"],
            language_id=challenge["language_id"],
            cases=cases,
            time_limit_ms=CPU_LIMIT_MS,
            memory_limit_kb=MEMORY_LIMIT_KB,
        )
    )
    judged = judge_outcome(cases, results, MEMORY_LIMIT_KB)
    assert (judged.status, judged.passed) == (CodingStatus.PASSED, len(cases))
