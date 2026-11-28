"""The job event channel refuses anything but the few safe keys (D107)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from typing import Any

import pytest
from starlette.requests import ClientDisconnect

from app.api.v1.jobs import _resume_index
from app.core.job_events import SseResponse, publish

pytestmark = pytest.mark.unit


async def test_publish_refuses_unknown_keys() -> None:
    with pytest.raises(ValueError, match="unexpected event keys"):
        await publish(None, uuid.uuid4(), {"progress": 1, "team": ["names"]})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("header", "expected"),
    [(None, 0), ("0", 1), ("41", 42), ("-1", 0), ("abc", 0), ("1234567", 0), ("", 0)],
)
def test_resume_index(header: str | None, expected: int) -> None:
    assert _resume_index(header) == expected


# ------------------------------------------------------------------------- SseResponse (D178)


def _events(closed: list[bool]) -> AsyncGenerator[str, None]:
    async def gen() -> AsyncGenerator[str, None]:
        try:
            while True:
                yield ": heartbeat\n\n"
                await asyncio.sleep(0.01)
        finally:
            closed.append(True)  # where a stream gives its slot back

    return gen()


def _scope(spec: str) -> dict[str, Any]:
    return {"type": "http", "asgi": {"spec_version": spec}, "method": "GET", "path": "/s",
            "headers": []}  # fmt: skip


async def test_a_browser_that_leaves_while_waiting_still_closes_the_stream() -> None:
    """ASGI < 2.4: Starlette cancels the stream when it hears `http.disconnect`, leaving the
    generator suspended; the response must close it so its `finally` runs now."""
    closed: list[bool] = []

    async def receive() -> dict[str, Any]:
        await asyncio.sleep(0.05)
        return {"type": "http.disconnect"}

    async def send(_message: dict[str, Any]) -> None:
        return None

    await SseResponse(_events(closed))(_scope("2.3"), receive, send)
    assert closed == [True]


async def test_a_browser_that_is_gone_when_sending_still_closes_the_stream() -> None:
    """ASGI 2.4: a failed send raises `ClientDisconnect`; the stream is closed all the same."""
    closed: list[bool] = []
    sent: list[str] = []

    async def receive() -> dict[str, Any]:
        await asyncio.sleep(10)
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message["type"])
        if message["type"] == "http.response.body":
            raise OSError("connection reset")

    with pytest.raises(ClientDisconnect):
        await SseResponse(_events(closed))(_scope("2.4"), receive, send)
    assert sent[0] == "http.response.start"
    assert closed == [True]


async def test_a_stream_that_ends_by_itself_is_closed_once() -> None:
    closed: list[bool] = []

    async def finite() -> AsyncGenerator[str, None]:
        try:
            yield "data: 1\n\n"
        finally:
            closed.append(True)

    async def receive() -> dict[str, Any]:
        await asyncio.sleep(10)
        return {"type": "http.disconnect"}

    async def send(_message: dict[str, Any]) -> None:
        return None

    await SseResponse(finite())(_scope("2.4"), receive, send)
    assert closed == [True]
