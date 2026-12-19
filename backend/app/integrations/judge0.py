"""Judge0 CE client (spec §14.12; D311). Called from jobs only, never inside a request.

One batch request carries every test, then the client polls until each has a final status or the
budget is spent. Judge0's answers are untrusted: they are validated and cleaned here, before
anything is stored. Expected outputs are never sent.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
from collections.abc import Awaitable, Callable, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

import httpx

from app.core.circuit_breaker import BreakerOpen, CircuitBreaker
from app.core.coding_rules import (
    CPU_LIMIT_MS,
    JUDGE_COMPILE,
    JUDGE_PENDING,
    JUDGE_STATUS_IDS,
    MEMORY_LIMIT_KB,
    OUTPUT_LIMIT_BYTES,
    WALL_LIMIT_SECONDS,
    JudgeCase,
    JudgeResult,
)
from app.core.config import Settings
from app.core.redis import get_redis

BREAKER = "judge0"
TIMEOUT = httpx.Timeout(10.0, connect=3.0)
REQUEST_SECONDS = 15.0
BUDGET_SECONDS = 25.0
POLL_FIRST, POLL_MAX = 0.5, 4.0
MAX_RESPONSE_BYTES = 8 * 1024 * 1024  # ten tests of 2 × 64 KB, in base64, fit several times over

_TOKEN = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # everything but \t and \n
_HTTP_CREATED, _HTTP_OK = 201, 200
_MAX_TIME_SECONDS = Decimal(60)
_MAX_MEMORY_KB = 16 * 1024 * 1024


class JudgeUnavailable(Exception):  # noqa: N818 - reads as the condition
    """No usable answer: unreachable, refused, too slow, or paused by the breaker."""


class JudgeInvalid(Exception):  # noqa: N818
    """Judge0 answered with something that isn't a valid result."""


class Judge(Protocol):
    """What the jobs need; `FakeJudge0` implements it too."""

    async def run(
        self,
        *,
        source: str,
        language_id: int,
        cases: Sequence[JudgeCase],
        time_limit_ms: int,
        memory_limit_kb: int,
    ) -> list[JudgeResult]:
        """One result per case, in order. Raises `JudgeUnavailable` or `JudgeInvalid`."""
        ...


def clean_output(raw: bytes) -> tuple[str, bool]:
    """Program output as storable text: UTF-8 with replacement, no control characters but `\\n` and
    `\\t`, at most 64 KB. Also says whether something was cut."""
    text = raw[:OUTPUT_LIMIT_BYTES].decode("utf-8", "replace").replace("\r\n", "\n")
    data = _CONTROL.sub("", text).encode("utf-8")
    # Replacement characters are three bytes each, so the text can outgrow the limit again.
    cut = data[:OUTPUT_LIMIT_BYTES].decode("utf-8", "ignore")
    return cut, len(raw) >= OUTPUT_LIMIT_BYTES or len(data) > OUTPUT_LIMIT_BYTES


def _decode(value: Any, field: str) -> bytes:
    if value is None:
        return b""
    if not isinstance(value, str):
        raise JudgeInvalid(f"{field} is not text")
    try:
        return base64.b64decode("".join(value.split()), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise JudgeInvalid(f"{field} is not base64") from exc


def _number(value: Any, field: str, maximum: Decimal) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise JudgeInvalid(f"{field} is not a number")
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise JudgeInvalid(f"{field} is not a number") from exc
    if not number.is_finite() or not 0 <= number <= maximum:
        raise JudgeInvalid(f"{field} is out of range")
    return number


def status_of(row: Any) -> int:
    """The status id of one submission, or `JudgeInvalid`."""
    status = row.get("status_id") if isinstance(row, dict) else None
    if isinstance(status, bool) or not isinstance(status, int) or status not in JUDGE_STATUS_IDS:
        raise JudgeInvalid("unknown status")
    return status


def parse_result(row: Any) -> JudgeResult:
    """One submission as Judge0 returns it (base64) to a validated result."""
    status = status_of(row)
    seconds = _number(row.get("time"), "time", _MAX_TIME_SECONDS)
    memory = _number(row.get("memory"), "memory", Decimal(_MAX_MEMORY_KB))
    stdout, cut_out = clean_output(_decode(row.get("stdout"), "stdout"))
    stderr, cut_err = clean_output(_decode(row.get("stderr"), "stderr"))
    build, cut_build = clean_output(_decode(row.get("compile_output"), "compile_output"))
    return JudgeResult(
        status_id=status,
        time_ms=None if seconds is None else int(seconds * 1000),
        memory_kb=None if memory is None else int(memory),
        stdout=stdout,
        stderr=stderr,
        compile_output=build,
        truncated=cut_out or cut_err or cut_build,
    )


def _encode(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class Judge0Client:
    """The real Judge0, at the one address in `JUDGE0_URL`."""

    def __init__(
        self,
        base_url: str,
        token: str,
        breaker: CircuitBreaker,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        budget_seconds: float = BUDGET_SECONDS,
    ) -> None:
        self._base_url = base_url
        self._token = token
        self._breaker = breaker
        self._transport = transport
        self._sleep = sleep
        self._budget = budget_seconds

    async def run(
        self,
        *,
        source: str,
        language_id: int,
        cases: Sequence[JudgeCase],
        time_limit_ms: int,
        memory_limit_kb: int,
    ) -> list[JudgeResult]:
        """See `Judge.run`. Bounded by `BUDGET_SECONDS` in total."""
        limits = {
            "source_code": _encode(source),
            "language_id": language_id,
            "cpu_time_limit": min(time_limit_ms, CPU_LIMIT_MS) / 1000,
            "wall_time_limit": WALL_LIMIT_SECONDS,
            "memory_limit": min(memory_limit_kb, MEMORY_LIMIT_KB),
            "max_processes_and_or_threads": 32,
            "max_file_size": OUTPUT_LIMIT_BYTES // 1024,
            "enable_network": False,
        }
        body = {"submissions": [{**limits, "stdin": _encode(c.stdin)} for c in cases]}
        try:
            async with (
                self._breaker.guard(),
                httpx.AsyncClient(
                    base_url=self._base_url,
                    headers={"X-Auth-Token": self._token},
                    timeout=TIMEOUT,
                    transport=self._transport,
                    follow_redirects=False,
                    trust_env=False,
                ) as http,
            ):
                return await self._submit_and_wait(http, body, len(cases))
        except BreakerOpen as exc:
            raise JudgeUnavailable(str(exc)) from exc

    async def _submit_and_wait(
        self, http: httpx.AsyncClient, body: dict[str, Any], count: int
    ) -> list[JudgeResult]:
        try:
            async with asyncio.timeout(self._budget):
                created = await self._request(
                    http, "POST", "/submissions/batch", _HTTP_CREATED, json_body=body
                )
                tokens = self._tokens(created, count)
                statuses = await self._wait(http, tokens)
                if JUDGE_COMPILE in statuses:
                    # One compiler output is enough: it is the same for every test.
                    failed = tokens[statuses.index(JUDGE_COMPILE)]
                    row = await self._request(
                        http, "GET", f"/submissions/{failed}", _HTTP_OK,
                        fields="status_id,compile_output",
                    )  # fmt: skip
                    return [parse_result(row)] * count
                rows = await self._batch(http, tokens, "status_id,time,memory,stdout,stderr")
                return [parse_result(row) for row in rows]
        except TimeoutError as exc:
            raise JudgeUnavailable("no result in time") from exc

    @staticmethod
    def _tokens(created: Any, count: int) -> list[str]:
        tokens = [r.get("token") if isinstance(r, dict) else None for r in _as_list(created)]
        if len(tokens) != count:
            raise JudgeInvalid("wrong number of submissions")
        if not all(isinstance(t, str) and _TOKEN.match(t) for t in tokens):
            raise JudgeInvalid("a submission was refused")
        return [str(t) for t in tokens]

    async def _wait(self, http: httpx.AsyncClient, tokens: list[str]) -> list[int]:
        """Poll until every status is final; the caller's budget ends it otherwise."""
        pause = POLL_FIRST
        while True:
            await self._sleep(pause)
            rows = await self._batch(http, tokens, "status_id")
            statuses = [status_of(row) for row in rows]
            if not JUDGE_PENDING.intersection(statuses):
                return statuses
            pause = min(pause * 2, POLL_MAX)

    async def _batch(self, http: httpx.AsyncClient, tokens: list[str], fields: str) -> list[Any]:
        data = await self._request(
            http, "GET", "/submissions/batch", _HTTP_OK, tokens=",".join(tokens), fields=fields
        )
        rows = _as_list(data.get("submissions") if isinstance(data, dict) else None)
        if len(rows) != len(tokens):
            raise JudgeInvalid("wrong number of results")
        return rows

    async def _request(
        self,
        http: httpx.AsyncClient,
        method: str,
        path: str,
        expected_status: int,
        *,
        json_body: dict[str, Any] | None = None,
        **params: str,
    ) -> Any:
        try:
            async with (
                asyncio.timeout(REQUEST_SECONDS),
                http.stream(
                    method, path, json=json_body, params={"base64_encoded": "true", **params}
                ) as response,
            ):
                if response.status_code != expected_status:
                    raise JudgeUnavailable(f"HTTP {response.status_code}")
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content += chunk
                    if len(content) > MAX_RESPONSE_BYTES:
                        raise JudgeInvalid("the answer is too large")
        except httpx.HTTPError as exc:
            raise JudgeUnavailable(type(exc).__name__) from exc
        try:
            return json.loads(content)
        except (ValueError, RecursionError) as exc:
            raise JudgeInvalid("the answer is not JSON") from exc


def _as_list(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise JudgeInvalid("the answer has another shape")
    return value


def get_judge(settings: Settings) -> Judge:
    """The judge `JUDGE0_URL` names. Production refuses the fake at startup (D315)."""
    if settings.judge_is_fake:
        if settings.is_production:
            raise RuntimeError("the fake judge is not allowed in production")
        from app.integrations.judge0_fake import FakeJudge0  # noqa: PLC0415

        return FakeJudge0()
    breaker = CircuitBreaker(BREAKER, get_redis(), counts=(JudgeUnavailable, JudgeInvalid))
    return Judge0Client(settings.JUDGE0_URL, settings.JUDGE0_AUTH_TOKEN, breaker)
