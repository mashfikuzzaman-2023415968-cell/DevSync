"""ETags on the anonymous `/public/*` GETs (spec §15.1; D455, D471).

- The tag is a strong validator: SHA-256 of the exact JSON body.
- `If-None-Match` is compared weakly (RFC 9110 §13.1.2): `W/` is ignored, `*` matches, lists are
  allowed. Nginx weakens the tag when it compresses a response (gzip, brotli), and the browser
  sends that weak form back, so a strong comparison would never match.
- `Cache-Control: private, no-cache`: a browser may keep the body but must ask every time; shared
  caches never store it. 304s keep every other header the middleware adds (security headers,
  request id).
- `Vary: Cookie` where the body differs for signed-in callers (`/public/projects/{id}` names the
  client only for them).
"""

from __future__ import annotations

import hashlib

from fastapi import Request, Response

CACHE_CONTROL = "private, no-cache"
MAX_HEADER = 4096  # a longer If-None-Match is not compared (it can't hold our tag sensibly)


def etag_of(body: bytes) -> str:
    return '"' + hashlib.sha256(body).hexdigest()[:40] + '"'


def _opaque(tag: str) -> str:
    tag = tag.strip()
    return tag[2:] if tag[:2] in {"W/", "w/"} else tag


def matches(if_none_match: str | None, etag: str) -> bool:
    """Whether the request's `If-None-Match` names this representation (weak comparison)."""
    if not if_none_match or len(if_none_match) > MAX_HEADER:
        return False
    wanted = _opaque(etag)
    for raw in if_none_match.split(","):
        candidate = raw.strip()
        if candidate == "*" or (candidate and _opaque(candidate) == wanted):
            return True
    return False


def json_response(request: Request, body: str | bytes, *, vary_cookie: bool = False) -> Response:
    """A 200 with the body and its ETag, or a bodiless 304 when the client already has it."""
    raw = body.encode() if isinstance(body, str) else body
    tag = etag_of(raw)
    headers = {"ETag": tag, "Cache-Control": CACHE_CONTROL}
    if vary_cookie:
        headers["Vary"] = "Cookie"
    if matches(request.headers.get("if-none-match"), tag):
        return Response(status_code=304, headers=headers)
    return Response(content=raw, media_type="application/json", headers=headers)
