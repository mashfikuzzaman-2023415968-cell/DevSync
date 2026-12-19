"""The webhook verifier (spec §14.23, D324): valid, missing, wrong, replayed, oversized, unknown and
late deliveries. No route uses it: that is checked too."""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from starlette.requests import Request

from app.core.errors import DomainError, ErrorCode
from app.core.webhooks import MAX_BODY_BYTES, Provider, github, receive, sign
from app.main import create_app

NOW = datetime(2026, 12, 20, 6, tzinfo=UTC)
GITHUB = github("It's a Secret to Everybody")
TIMED = Provider(
    name="timed", secret="another secret", events=frozenset({"ping"}),
    signature_header="X-Signature", event_header="X-Event", delivery_header="X-Id",
    timestamp_header="X-Time",
)  # fmt: skip


class FakeRedis:
    def __init__(self) -> None:
        self.keys: dict[str, timedelta] = {}

    async def set(self, key: str, _value: bytes, *, nx: bool, ex: timedelta) -> bool | None:
        assert nx
        if key in self.keys:
            return None
        self.keys[key] = ex
        return True


def request(body: bytes, headers: dict[str, str], chunk: int = 64 * 1024) -> Request:
    parts = [body[i : i + chunk] for i in range(0, len(body), chunk)] or [b""]

    async def read() -> dict[str, Any]:
        part = parts.pop(0)
        return {"type": "http.request", "body": part, "more_body": bool(parts)}

    raw = [(k.lower().encode(), v.encode("latin-1")) for k, v in headers.items()]
    return Request({"type": "http", "method": "POST", "path": "/", "headers": raw}, read)


def push(body: bytes = b'{"ref": "main"}', **over: str) -> Request:
    headers = {"X-Hub-Signature-256": sign(GITHUB, body), "X-GitHub-Event": "push",
               "X-GitHub-Delivery": "72d3162e-cc78-11e3-81ab-4c9367dc0958"}  # fmt: skip
    return request(body, headers | {k.replace("_", "-"): v for k, v in over.items()})


async def refused(req: Request, provider: Provider = GITHUB, redis: Any = None) -> ErrorCode:
    redis = redis or FakeRedis()
    with pytest.raises(DomainError) as e:
        await receive(req, provider, redis, NOW)
    assert redis.keys == {}  # a refused delivery never uses up an id
    return e.value.code


def test_the_signature_is_githubs_documented_example() -> None:
    assert sign(GITHUB, b"Hello, World!") == (
        "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"
    )


async def test_a_valid_delivery_gives_its_raw_body_and_a_repeat_is_marked() -> None:
    redis: Any = FakeRedis()
    body = b'{ "b" : 1,\n"a":2}'
    first = await receive(push(body), GITHUB, redis, NOW)
    assert (first.event, first.body, first.repeated) == ("push", body, False)
    assert list(redis.keys.values()) == [timedelta(days=7)]
    assert (await receive(push(body), GITHUB, redis, NOW)).repeated


@pytest.mark.parametrize(
    "signature",
    ["", "sha256=", "sha256=" + "0" * 64, sign(GITHUB, b"another body"), "sha1=" + "0" * 40,
     sign(GITHUB, b'{"ref": "main"}').removeprefix("sha256="), "sha256=\xe9"],
)  # fmt: skip
async def test_a_missing_or_wrong_signature_is_refused(signature: str) -> None:
    assert await refused(push(X_Hub_Signature_256=signature)) == ErrorCode.UNAUTHENTICATED


async def test_without_a_secret_nothing_is_accepted() -> None:
    """An empty secret is a key everybody knows."""
    body = b"{}"
    forged = "sha256=" + hmac.new(b"", body, hashlib.sha256).hexdigest()
    req = push(body, X_Hub_Signature_256=forged)
    assert await refused(req, github("")) == ErrorCode.UNAUTHENTICATED


async def test_the_body_may_have_one_megabyte_and_not_a_byte_more() -> None:
    redis: Any = FakeRedis()
    delivery = await receive(push(b"x" * MAX_BODY_BYTES), GITHUB, redis, NOW)
    assert len(delivery.body) == MAX_BODY_BYTES
    assert await refused(push(b"x" * (MAX_BODY_BYTES + 1))) == ErrorCode.PAYLOAD_TOO_LARGE


async def test_an_unknown_event_or_a_bad_delivery_id_is_refused() -> None:
    for over in ({"X_GitHub_Event": "deploy_key"}, {"X_GitHub_Event": ""},
                 {"X_GitHub_Delivery": ""}, {"X_GitHub_Delivery": "a b"},
                 {"X_GitHub_Delivery": "x" * 101}):  # fmt: skip
        assert await refused(push(**over)) == ErrorCode.VALIDATION_ERROR


def timed(at: datetime, signed_at: datetime | None = None) -> Request:
    stamp, signed = (str(int(t.timestamp())) for t in (at, signed_at or at))
    return request(b"{}", {"X-Signature": sign(TIMED, b"{}", signed), "X-Event": "ping",
                           "X-Id": "1", "X-Time": stamp})  # fmt: skip


async def test_a_signed_time_may_be_five_minutes_off() -> None:
    edge = timedelta(minutes=5)
    for at in (NOW, NOW - edge, NOW + edge):
        redis: Any = FakeRedis()
        assert not (await receive(timed(at), TIMED, redis, NOW)).repeated
    for at in (NOW - edge - timedelta(seconds=1), NOW + edge + timedelta(seconds=1)):
        assert await refused(timed(at), TIMED) == ErrorCode.UNAUTHENTICATED
    # A fresh time on an old signature, no time, and a time that isn't a number.
    assert await refused(timed(NOW, NOW - timedelta(days=1)), TIMED) == ErrorCode.UNAUTHENTICATED
    for stamp in ("", "soon", "-5"):
        headers = {"X-Signature": sign(TIMED, b"{}", stamp), "X-Event": "ping", "X-Id": "1",
                   "X-Time": stamp}  # fmt: skip
        assert await refused(request(b"{}", headers), TIMED) == ErrorCode.UNAUTHENTICATED


def test_the_secret_is_not_in_the_repr_and_no_route_takes_webhooks() -> None:
    assert GITHUB.secret not in repr(GITHUB)
    assert [
        p for p in create_app().openapi()["paths"] if "webhook" in p or "hook" in p.split("/")
    ] == []
