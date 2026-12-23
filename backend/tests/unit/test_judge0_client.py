"""The Judge0 client against recorded answers (D311, §14.12): what it sends, how it polls, and that
nothing unchecked comes out of it. No network and no real sleeps."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.circuit_breaker import CircuitBreaker
from app.core.coding_rules import JudgeCase, JudgeResult
from app.core.config import Environment
from app.integrations import judge0
from app.integrations.judge0 import (
    Judge0Client,
    JudgeInvalid,
    JudgeUnavailable,
    clean_output,
    get_judge,
    parse_result,
)
from app.integrations.judge0_fake import FakeJudge0
from tests.conftest import make_settings

pytestmark = pytest.mark.unit
TOKENS = ["aaaaaaaa-0001", "aaaaaaaa-0002"]
CASES = [JudgeCase("in-1", "SECRET-EXPECTED-1"), JudgeCase("in-2", "SECRET-EXPECTED-2", True)]


class NoRedis:
    """The breaker lets calls through when Redis is down; its states have their own tests."""

    async def eval(self, *_args: object) -> int:
        raise RedisConnectionError("down")


def b64(value: bytes | str) -> str:
    raw = value.encode() if isinstance(value, str) else value
    return base64.encodebytes(raw).decode()  # with newlines, as Ruby's Base64.encode64 does


def row(**over: Any) -> dict[str, Any]:
    return {"status_id": 3, "time": "0.021", "memory": 3072, "stdout": b64("ok\n"),
            "stderr": None, **over}  # fmt: skip


class Recorded:
    """Judge0's side of the conversation."""

    def __init__(self, polls: list[list[int]], rows: list[dict[str, Any]] | None = None) -> None:
        self.polls, self.rows = polls, rows or [row(), row()]
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST":
            return httpx.Response(201, json=[{"token": t} for t in TOKENS])
        if request.url.path == "/submissions/batch":
            if request.url.params["fields"] == "status_id":
                statuses = self.polls.pop(0)
                return httpx.Response(200, json={"submissions": [{"status_id": s}
                                                                 for s in statuses]})  # fmt: skip
            return httpx.Response(200, json={"submissions": self.rows})
        return httpx.Response(200, json={"status_id": 6, "compile_output": b64("boom")})


async def run(
    handler: Callable[[httpx.Request], Any], pauses: list[float] | None = None, **kw: Any
) -> list[JudgeResult]:
    async def sleep(seconds: float) -> None:
        if pauses is not None:
            pauses.append(seconds)
        await asyncio.sleep(0)

    breaker = CircuitBreaker("test", NoRedis(), counts=(JudgeUnavailable,))  # type: ignore[arg-type]
    client = Judge0Client("http://judge0:2358", "the-token", breaker,
                          transport=httpx.MockTransport(handler), sleep=sleep, **kw)  # fmt: skip
    return await client.run(
        source="print(1)", language_id=71, cases=CASES, time_limit_ms=9000, memory_limit_kb=999_999
    )


async def test_one_batch_with_our_limits_and_never_the_expected_output() -> None:
    server, pauses = Recorded([[1, 2], [3, 2], [2, 3], [1, 3], [3, 3]]), []
    results = await run(server, pauses)
    assert [(r.stdout, r.time_ms, r.memory_kb) for r in results] == [("ok\n", 21, 3072)] * 2
    assert pauses == [0.5, 1.0, 2.0, 4.0, 4.0]
    assert [r.method for r in server.requests] == ["POST"] + ["GET"] * 6
    sent = server.requests[0]
    assert sent.url == "http://judge0:2358/submissions/batch?base64_encoded=true"
    assert {r.headers["X-Auth-Token"] for r in server.requests} == {"the-token"}
    first = json.loads(sent.content)["submissions"][0]
    assert base64.b64decode(first.pop("source_code")) == b"print(1)"
    assert base64.b64decode(first.pop("stdin")) == b"in-1"
    assert first == {
        "language_id": 71, "cpu_time_limit": 2.0, "wall_time_limit": 5, "memory_limit": 131_072,
        "max_processes_and_or_threads": 32, "max_file_size": 64, "enable_network": False,
    }  # fmt: skip
    for request in server.requests:
        assert b"SECRET" not in request.content
        assert base64.b64encode(b"SECRET") not in request.content


async def test_a_compile_error_fetches_one_compiler_output() -> None:
    server = Recorded([[6, 6]])
    results = await run(server)
    assert [(r.status_id, r.compile_output) for r in results] == [(6, "boom")] * 2
    assert server.requests[-1].url.path == f"/submissions/{TOKENS[0]}"


@pytest.mark.parametrize("status", [302, 401, 422, 500, 503])
async def test_a_refusal_or_server_error_is_unavailable(status: int) -> None:
    with pytest.raises(JudgeUnavailable, match=str(status)):
        await run(lambda _r: httpx.Response(status, headers={"Location": "http://evil/"}))


@pytest.mark.parametrize("error", [httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError])
async def test_network_failures_are_unavailable_and_dont_name_the_token(
    error: type[httpx.HTTPError],
) -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        raise error("the-token leaked here")

    with pytest.raises(JudgeUnavailable) as caught:
        await run(fail)
    assert "the-token" not in str(caught.value)


async def test_the_budget_ends_a_submission_that_never_finishes() -> None:
    class Forever(Recorded):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            self.polls = [[1, 1]]
            return super().__call__(request)

    with pytest.raises(JudgeUnavailable, match="in time"):
        await run(Forever([]), budget_seconds=0.05)


@pytest.mark.parametrize(
    "answer",
    [
        b"not json", b'{"a": 1}', b"[]", b'[{"token": "aaaaaaaa-0001"}]',
        b'[{"token": "aaaaaaaa-0001"}, {"language_id": ["is invalid"]}]',
        b'[{"token": "aaaaaaaa-0001"}, {"token": "../../x?y=1"}]',
        b'[{"token": "aaaaaaaa-0001"}, 7]',
    ],
)  # fmt: skip
async def test_a_malformed_creation_is_invalid(answer: bytes) -> None:
    with pytest.raises(JudgeInvalid):
        await run(lambda _r: httpx.Response(201, content=answer))


@pytest.mark.parametrize(
    "rows",
    [
        [row()], [row(), None], [row(), row(status_id=0)], [row(), row(status_id=15)],
        [row(), row(status_id="3")], [row(), row(status_id=True)], [row(), row(time="-0.1")],
        [row(), row(time="NaN")], [row(), row(time="soon")], [row(), row(time=[1])],
        [row(), row(memory=-1)], [row(), row(memory=10**12)], [row(), row(stdout="***")],
        [row(), row(stdout=5)],
    ],
)  # fmt: skip
async def test_a_malformed_result_is_invalid(rows: list[Any]) -> None:
    with pytest.raises(JudgeInvalid):
        await run(Recorded([[3, 3]], rows))


async def test_an_endless_answer_is_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(judge0, "MAX_RESPONSE_BYTES", 1000)
    with pytest.raises(JudgeInvalid, match="too large"):
        await run(lambda _r: httpx.Response(201, content=b" " * 2000))


def test_output_is_cleaned_and_cut_at_64_kb() -> None:
    assert clean_output(b"a\x00\x1b[31mb\tc\r\nd\x7f") == ("a[31mb\tc\nd", False)
    assert clean_output(b"\xff\xfe ok") == ("\ufffd\ufffd ok", False)
    text, cut = clean_output(b"x" * 100_000)
    assert (len(text), cut) == (65_536, True)
    assert clean_output(b"x" * 65_536)[1] is True  # Judge0 stopped the file at exactly 64 KB
    binary, cut = clean_output(b"\xff" * 60_000)  # three bytes each once replaced
    assert len(binary.encode()) <= 65_536
    assert cut is True


def test_missing_numbers_are_allowed() -> None:
    assert parse_result({"status_id": 6, "time": None, "memory": None}) == JudgeResult(6)


def test_the_judge_follows_the_configuration() -> None:
    assert isinstance(get_judge(make_settings(JUDGE0_URL="fake://judge0")), FakeJudge0)
    with pytest.raises(RuntimeError, match="production"):
        get_judge(make_settings(JUDGE0_URL="fake://judge0", DEVSYNC_ENV=Environment.PRODUCTION))


async def test_the_real_client_is_built_from_the_environment() -> None:
    settings = make_settings(JUDGE0_URL="http://judge0:2358", JUDGE0_AUTH_TOKEN="t")
    assert isinstance(get_judge(settings), Judge0Client)
