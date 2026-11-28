"""Live progress of a background job, for the SSE stream (spec §10.3, D107).

The worker appends small JSON events to a capped Redis list `job:{id}:events` (at most
`MAX_EVENTS`, expiring `TTL_SECONDS` after the last write); the stream reads it from an index,
so a reconnecting browser resumes with `Last-Event-ID`. Events carry only ids, a phase,
progress, iteration and best fitness — never candidate data, prices or names.

`acquire_stream`/`release_stream` count each user's open streams (`sse.concurrent`, max 3).
A stream takes its slot inside its own generator, in the same `try/finally` that gives it back;
the endpoint only checks `streams_full` first, so it can answer 429 before the response starts.
Taking the slot in the endpoint leaked it whenever the browser left before the response began
streaming (a quick reload): the generator never started, so its `finally` never ran, and the
slot stayed taken until its 31-minute expiry (Phase 9 gate, D178).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator
from typing import Any

import anyio
from redis import Redis as SyncRedis
from redis.asyncio import Redis
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

MAX_EVENTS = 500
TTL_SECONDS = 3600
MAX_STREAMS_PER_USER = 3
STREAM_SLOT_TTL_SECONDS = 31 * 60  # a crashed web worker can't hold a slot past the 30 min cap
TERMINAL = frozenset({"SUCCEEDED", "FAILED", "CANCELLED", "INFEASIBLE", "TIMED_OUT"})
ALLOWED_KEYS = frozenset({"type", "status", "progress", "iteration", "best_fitness", "run_id"})


def events_key(job_id: uuid.UUID) -> str:
    return f"job:{job_id}:events"


def _streams_key(user_id: uuid.UUID) -> str:
    return f"sse:concurrent:{user_id}"


async def publish(redis: Redis, job_id: uuid.UUID, event: dict[str, Any]) -> None:
    """Append one event (unknown keys are refused, so nothing sensitive slips in)."""
    unknown = set(event) - ALLOWED_KEYS
    if unknown:
        raise ValueError(f"unexpected event keys: {sorted(unknown)}")
    key = events_key(job_id)
    pipe = redis.pipeline(transaction=True)
    pipe.rpush(key, json.dumps(event, separators=(",", ":")))
    pipe.ltrim(key, -MAX_EVENTS, -1)
    pipe.expire(key, TTL_SECONDS)
    await pipe.execute()


def publish_sync(redis: SyncRedis, job_id: uuid.UUID, event: dict[str, Any]) -> None:
    """`publish` for code running in a worker thread (the PSO progress callback)."""
    unknown = set(event) - ALLOWED_KEYS
    if unknown:
        raise ValueError(f"unexpected event keys: {sorted(unknown)}")
    key = events_key(job_id)
    pipe = redis.pipeline(transaction=True)
    pipe.rpush(key, json.dumps(event, separators=(",", ":")))
    pipe.ltrim(key, -MAX_EVENTS, -1)
    pipe.expire(key, TTL_SECONDS)
    pipe.execute()


async def read_from(redis: Redis, job_id: uuid.UUID, start: int) -> list[dict[str, Any]]:
    """Events from index `start` on (the list is capped, so very old indexes are gone)."""
    raw = await redis.lrange(events_key(job_id), max(start, 0), -1)
    out: list[dict[str, Any]] = []
    for item in raw:
        try:
            value = json.loads(item)
        except ValueError:
            continue
        if isinstance(value, dict):
            out.append(value)
    return out


async def streams_full(redis: Redis, user_id: uuid.UUID) -> bool:
    """Whether all of the user's stream slots are taken (checked before a stream starts)."""
    return int(await redis.get(_streams_key(user_id)) or 0) >= MAX_STREAMS_PER_USER


async def acquire_stream(redis: Redis, user_id: uuid.UUID) -> bool:
    """Take one of the user's stream slots; False when all are in use."""
    key = _streams_key(user_id)
    count = int(await redis.incr(key))
    await redis.expire(key, STREAM_SLOT_TTL_SECONDS)
    if count > MAX_STREAMS_PER_USER:
        await redis.decr(key)
        return False
    return True


async def release_stream(redis: Redis, user_id: uuid.UUID) -> None:
    key = _streams_key(user_id)
    if int(await redis.decr(key)) <= 0:
        await redis.delete(key)


SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


class SseResponse(StreamingResponse):
    """A Server-Sent Events response that always closes its stream when the response ends.

    When the browser goes away, Starlette cancels the streaming task but leaves the generator
    suspended at its `yield`; its `finally` (which gives the stream slot back) then runs only
    when the garbage collector gets to it, or never. So three quick reloads left three slots
    taken for up to 31 minutes and the user got 429 instead of live updates (Phase 9 gate,
    D178). Closing the generator here, shielded from the cancellation, runs that `finally`
    deterministically.
    """

    def __init__(self, content: AsyncGenerator[str, None]) -> None:
        super().__init__(content, media_type="text/event-stream", headers=SSE_HEADERS)
        self._events = content

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self._events.aclose()
