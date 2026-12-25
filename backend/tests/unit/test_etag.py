"""`core/etag.py`: weak comparison of If-None-Match, 304 without a body (D455)."""

from __future__ import annotations

import pytest
from starlette.requests import Request

from app.core import etag

pytestmark = pytest.mark.unit

BODY = b'{"items":[],"next_cursor":null}'
TAG = etag.etag_of(BODY)


def req(if_none_match: str | None = None) -> Request:
    headers = [] if if_none_match is None else [(b"if-none-match", if_none_match.encode())]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers})


@pytest.mark.parametrize(
    ("header", "match"),
    [
        (TAG, True),
        (f"W/{TAG}", True),  # what a browser sends back after Nginx compressed the body
        (f'"other", {TAG}', True),
        (f'W/"other" ,  W/{TAG}', True),
        ("*", True),
        ('"other"', False),
        (TAG[:-2] + '"', False),
        ("", False),
        (",,,", False),
        ("W/", False),
        (None, False),
        (TAG + "," * 5000, False),  # absurdly long: not compared
    ],
)
def test_if_none_match_is_compared_weakly(header: str | None, match: bool) -> None:
    assert etag.matches(header, TAG) is match


def test_the_tag_is_strong_and_changes_with_the_body() -> None:
    assert TAG.startswith('"')
    assert TAG.endswith('"')
    assert etag.etag_of(BODY + b" ") != TAG


def test_a_fresh_request_gets_the_body_with_its_tag() -> None:
    res = etag.json_response(req(), BODY)
    assert res.status_code == 200
    assert res.body == BODY
    assert res.headers["etag"] == TAG
    assert res.headers["cache-control"] == "private, no-cache"
    assert "vary" not in res.headers


def test_a_matching_request_gets_304_without_a_body() -> None:
    res = etag.json_response(req(f"W/{TAG}"), BODY.decode(), vary_cookie=True)
    assert res.status_code == 304
    assert res.body == b""
    assert res.headers["etag"] == TAG
    assert res.headers["vary"] == "Cookie"
    assert res.headers["cache-control"] == "private, no-cache"
