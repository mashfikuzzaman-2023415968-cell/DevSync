"""GitHub's answers from recorded files, for tests and the E2E stack (D315): no test ever calls
GitHub. Chosen by `GITHUB_FIXTURES_DIR`, which startup refuses outside development and test.

One JSON file per repository, `<owner>__<repo>.json` in lower case:

    {"recorded_at": "2026-12-01T06:00:00Z",        // optional: shift every time to now
     "answers": {"<path below the repository>?page=N": {"status", "headers", "body", "timeout"}}}

A repository without a file, and a path without an answer, is a 404. An answer with an `etag` header
is a 304 when the request sends that ETag.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from app.core.clock import get_clock

_PATH = re.compile(r"/repos/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})(/.*)?")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


def _shifted(value: Any, by: timedelta) -> Any:
    if isinstance(value, dict):
        return {k: _shifted(v, by) for k, v in value.items()}
    if isinstance(value, list):
        return [_shifted(v, by) for v in value]
    if isinstance(value, str) and _TIME.fullmatch(value):
        return (datetime.fromisoformat(value) + by).strftime("%Y-%m-%dT%H:%M:%SZ")
    return value


class RecordedGithub(httpx.AsyncBaseTransport):
    """Serves one directory of recordings."""

    def __init__(self, directory: str) -> None:
        self._directory = Path(directory)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        found = _PATH.fullmatch(request.url.path)
        answer = self._answer(found, request) if found else None
        if answer is None:
            return httpx.Response(404, json={"message": "Not Found"}, request=request)
        if answer.get("timeout"):
            raise httpx.ReadTimeout("recorded timeout", request=request)
        headers = {k.lower(): str(v) for k, v in answer.get("headers", {}).items()}
        if "etag" in headers and request.headers.get("if-none-match") == headers["etag"]:
            return httpx.Response(304, headers=headers, request=request)
        return httpx.Response(
            answer.get("status", 200), headers=headers, json=answer.get("body"), request=request
        )

    def _answer(self, found: re.Match[str], request: httpx.Request) -> dict[str, Any] | None:
        owner, name, rest = found.groups()
        file = self._directory / f"{owner}__{name}.json".lower()
        if not file.is_file():
            return None
        recording = json.loads(file.read_text(encoding="utf-8"))
        if "recorded_at" in recording:
            recorded_at = datetime.fromisoformat(recording["recorded_at"])
            recording = _shifted(recording, get_clock().now() - recorded_at)
        key = f"{rest or ''}?page={request.url.params.get('page', '1')}"
        answer: dict[str, Any] | None = recording["answers"].get(key)
        return answer
