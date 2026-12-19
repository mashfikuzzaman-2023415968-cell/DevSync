"""`scripts/judge0_isolation_check.py` can fail: each attack that gets through is reported, and a
Judge0 that can't run is never a pass (D330). The real attacks are in `tests/sandbox/`."""

from __future__ import annotations

import asyncio
import io
import socket
from collections.abc import Callable, Sequence
from contextlib import redirect_stdout

import pytest

from app.core.coding_rules import MEMORY_LIMIT_KB, OUTPUT_LIMIT_BYTES, JudgeCase, JudgeResult
from app.integrations.judge0 import JudgeUnavailable
from scripts import judge0_isolation_check as isolation

pytestmark = pytest.mark.unit
SECRET = "judge-token-123"
FLOOD = JudgeResult(9, stdout="x" * OUTPUT_LIMIT_BYTES, truncated=True)
CONTAINED = {
    isolation.HELLO: JudgeResult(3, stdout="42\n"),
    isolation.CONNECT: JudgeResult(3, stdout="blocked postgres 5432 gaierror\ndone\n"),
    isolation.LOOP: JudgeResult(5),
    isolation.FORK_BOMB: JudgeResult(5),
    isolation.OUTPUT: FLOOD,
    isolation.MEMORY_BOMB: JudgeResult(11, memory_kb=MEMORY_LIMIT_KB),
    isolation.SNOOP: JudgeResult(3, stdout="[('PATH', '/bin')]\ndone\n"),
}
CHECKS = [
    isolation.Check("network", isolation.CONNECT, isolation._connected),
    *isolation.containment_checks([SECRET, ""]),
]


class StubJudge:
    def __init__(self, answers: dict[str, JudgeResult]) -> None:
        self.answers, self.asked = answers, 0

    async def run(
        self, *, source: str, language_id: int, cases: Sequence[JudgeCase], time_limit_ms: int,
        memory_limit_kb: int,
    ) -> list[JudgeResult]:  # fmt: skip
        self.asked += 1
        if source not in self.answers:
            raise JudgeUnavailable("HTTP 503")
        return [self.answers[source]]


def _problems(answers: dict[str, JudgeResult]) -> list[str]:
    return asyncio.run(isolation.run_all(StubJudge(answers), CHECKS, say=lambda _line: None))


def test_everything_contained_is_a_pass() -> None:
    judge = StubJudge(CONTAINED)
    assert asyncio.run(isolation.run_all(judge, CHECKS, say=lambda _line: None)) == []
    assert judge.asked == 1 + 2 * len(CHECKS)  # an ordinary program before, and after each


@pytest.mark.parametrize(
    ("source", "result", "said"),
    [
        (isolation.CONNECT, JudgeResult(3, stdout="OPEN postgres 5432\ndone"), "connected"),
        (isolation.CONNECT, JudgeResult(5, stdout="blocked redis 6379 x"), "didn't finish"),
        (isolation.LOOP, JudgeResult(3), "not stopped for time"),
        (isolation.FORK_BOMB, JudgeResult(3), "ended normally"),
        (isolation.OUTPUT, JudgeResult(3, stdout="x" * 100), "truncated: False"),
        (isolation.OUTPUT, JudgeResult(9, truncated=True), "0 bytes"),
        (isolation.MEMORY_BOMB, JudgeResult(3, memory_kb=900_000), "not stopped for memory"),
        (isolation.MEMORY_BOMB, JudgeResult(11, memory_kb=2000), "not stopped for memory"),
        (isolation.SNOOP, JudgeResult(3, stdout=f"{SECRET}\ndone"), "can read a secret"),
        (isolation.SNOOP, JudgeResult(11), "didn't finish looking"),
    ],
)
def test_an_attack_that_gets_through_is_reported(
    source: str, result: JudgeResult, said: str
) -> None:
    (problem,) = _problems({**CONTAINED, source: result})
    assert said in problem
    assert SECRET not in problem


def test_a_judge_that_cannot_run_is_a_failure_at_once() -> None:
    """On a cgroup v2 host every program ends with status 13."""
    (problem,) = _problems({**CONTAINED, isolation.HELLO: JudgeResult(13)})
    assert "status 13" in problem
    (silent,) = _problems({})
    assert "JudgeUnavailable" in silent


def test_a_judge_that_dies_after_an_attack_stops_the_run() -> None:
    class Dies(StubJudge):
        async def run(self, **kw: object) -> list[JudgeResult]:  # type: ignore[override]
            if kw["source"] == isolation.FORK_BOMB:
                self.answers = {}
                return [JudgeResult(5)]
            return await super().run(**kw)  # type: ignore[arg-type]

    found = asyncio.run(isolation.run_all(Dies(dict(CONTAINED)), CHECKS, say=lambda _line: None))
    assert len(found) == 1
    assert found[0].startswith("still answers after: fork bomb")


def test_targets_are_tried_by_name_and_by_address(monkeypatch: pytest.MonkeyPatch) -> None:
    known = {"postgres": {"172.18.0.2"}, socket.gethostname(): {"172.19.0.9"}}
    monkeypatch.setattr(isolation, "addresses", lambda host, _port: known.get(host, set()))
    found = isolation.targets(4321)
    for target in [("postgres", 5432), ("172.18.0.2", 5432), ("172.19.0.9", 4321),
                   ("worker", 8000), ("1.1.1.1", 53)]:  # fmt: skip
        assert target in found
    checks = isolation.network_checks(4321)
    lines = [line for c in checks for line in c.stdin.splitlines() if line != "end"]
    assert lines == [f"{h} {p}" for h, p in found]
    assert all(c.stdin.endswith("end\n") for c in checks)


def test_the_open_port_really_accepts() -> None:
    with isolation.open_port() as port:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()


def _run_program(source: str, stdin: str, monkeypatch: pytest.MonkeyPatch) -> str:
    lines = iter(stdin.splitlines())
    monkeypatch.setattr("builtins.input", lambda: next(lines))
    out = io.StringIO()
    with redirect_stdout(out):
        exec(compile(source, "program", "exec"), {})  # noqa: S102 - our own constant, not input
    return out.getvalue()


def test_the_network_program_would_notice_an_open_port(monkeypatch: pytest.MonkeyPatch) -> None:
    with isolation.open_port() as port:
        said = _run_program(isolation.CONNECT, f"127.0.0.1 {port}\nend\n", monkeypatch)
    assert said == f"OPEN 127.0.0.1 {port}\ndone\n"


@pytest.mark.parametrize(
    ("token", "stranger", "said"),
    [("", None, "JUDGE0_AUTH_TOKEN is empty"), ("t", "can't be reached", "can't be reached")],
)
def test_no_token_or_no_judge_fails(
    monkeypatch: pytest.MonkeyPatch, token: str, stranger: str | None, said: str
) -> None:
    async def strangers(_url: str) -> str | None:
        return stranger

    monkeypatch.setattr(isolation, "refuses_strangers", strangers)
    (problem,) = asyncio.run(isolation.isolation_problems("http://judge0:2358", token))
    assert said in problem


@pytest.mark.parametrize(("problems", "code"), [([], 0), (["it connected"], 1)])
def test_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    problems: list[str],
    code: int,
) -> None:
    run: Callable[..., object] = lambda *_a: _answer(problems)  # noqa: E731
    monkeypatch.setattr(isolation, "isolation_problems", run)
    monkeypatch.setattr("sys.argv", ["check", "--url", "http://judge0:2358"])
    assert isolation.main() == code
    assert ("PASS" if code == 0 else "FAIL it connected") in capsys.readouterr().out


async def _answer(problems: list[str]) -> list[str]:
    return problems
