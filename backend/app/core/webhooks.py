"""The webhook verifier (spec §14.23, D324).

DevSync has **no inbound webhook route**: GitHub is pulled and Judge0 is polled. This is the one
way a route added later may read a delivery, so it can't be done half-right in a hurry:

    delivery = await receive(request, github(settings.GITHUB_WEBHOOK_SECRET), get_redis(), now)
    if delivery.repeated:
        return  # answer 2xx; it was handled before
    ...queue a job and answer...

`receive` reads the **raw** body (at most 1 MB), checks its HMAC-SHA256 signature in constant time
before anything in it is looked at, then the signed time when the provider sends one, the event
type and the delivery id, which is remembered for 7 days. It refuses everything while no secret is
set. Such a route has no session and no CSRF check, so it needs its own rate limit.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fastapi import Request
from redis.asyncio import Redis

from app.core.errors import AuthError, DomainError, ErrorCode

MAX_BODY_BYTES = 1024 * 1024
MAX_AGE = timedelta(minutes=5)
KEEP_IDS = timedelta(days=7)
_DELIVERY_ID = re.compile(r"[A-Za-z0-9._:-]{1,100}")
_TIMESTAMP = re.compile(r"[0-9]{1,12}")


@dataclass(frozen=True)
class Provider:
    """Who sends the deliveries and where their parts are. With a `timestamp_header` the
    provider signs `<timestamp>.<body>`, otherwise the body alone."""

    name: str
    secret: str = field(repr=False)
    events: frozenset[str]
    signature_header: str
    event_header: str
    delivery_header: str
    timestamp_header: str | None = None
    signature_prefix: str = "sha256="


@dataclass(frozen=True)
class Delivery:
    id: str
    event: str
    body: bytes
    repeated: bool  # seen in the last 7 days: answer as before and do nothing


def github(secret: str) -> Provider:
    """GitHub's headers; only pushes were ever planned (§14.23)."""
    return Provider(
        name="github", secret=secret, events=frozenset({"push"}),
        signature_header="X-Hub-Signature-256", event_header="X-GitHub-Event",
        delivery_header="X-GitHub-Delivery",
    )  # fmt: skip


def sign(provider: Provider, body: bytes, timestamp: str | None = None) -> str:
    signed = body if timestamp is None else timestamp.encode() + b"." + body
    digest = hmac.new(provider.secret.encode(), signed, hashlib.sha256).hexdigest()
    return provider.signature_prefix + digest


async def _raw_body(request: Request) -> bytes:
    """The body as it was sent; stops reading as soon as it is too large, whatever
    Content-Length said."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise DomainError(code=ErrorCode.PAYLOAD_TOO_LARGE)
    return bytes(body)


def _refused() -> AuthError:
    """One answer for every signature problem: a sender learns nothing about which it was."""
    return AuthError("The signature isn't valid.")


def _check_signature(provider: Provider, request: Request, body: bytes, now: datetime) -> None:
    given = request.headers.get(provider.signature_header, "")
    timestamp = None
    if provider.timestamp_header is not None:
        timestamp = request.headers.get(provider.timestamp_header, "")
        if not _TIMESTAMP.fullmatch(timestamp):
            raise _refused()
    if not provider.secret or not given:
        raise _refused()
    if not hmac.compare_digest(sign(provider, body, timestamp).encode(), given.encode()):
        raise _refused()
    if timestamp is not None and abs(now.timestamp() - int(timestamp)) > MAX_AGE.total_seconds():
        raise _refused()


async def receive(request: Request, provider: Provider, redis: Redis, now: datetime) -> Delivery:
    """Verify one delivery and remember its id. If Redis can't answer, the error goes up and the
    sender tries again: an unchecked repeat is never handled."""
    body = await _raw_body(request)
    _check_signature(provider, request, body, now)
    event = request.headers.get(provider.event_header, "")
    if event not in provider.events:
        raise DomainError("This event type isn't handled.", code=ErrorCode.VALIDATION_ERROR)
    delivery_id = request.headers.get(provider.delivery_header, "")
    if not _DELIVERY_ID.fullmatch(delivery_id):
        raise DomainError(
            "The delivery id is missing or malformed.", code=ErrorCode.VALIDATION_ERROR
        )
    fresh = await redis.set(f"webhook:{provider.name}:{delivery_id}", b"1", nx=True, ex=KEEP_IDS)
    return Delivery(delivery_id, event, body, repeated=not fresh)
