"""Nginx edge behaviour against the running test stack (spec §14.3, §15.3, Phase 0 tests).

Run from the `tests` container on the `edge` network: EDGE_BASE_URL=https://nginx:8443.
The dev certificate is self-signed, so TLS verification is off here only.
"""

from __future__ import annotations

import os
import re
import ssl

import httpx
import pytest

from app.core.middleware import API_SECURITY_HEADERS

pytestmark = pytest.mark.edge

BASE = os.environ.get("EDGE_BASE_URL", "")
HTTP = os.environ.get("EDGE_HTTP_URL", "")
HOST = {"Host": "localhost"}

# style-src carries a per-response nonce (DECISIONS D23); everything else is fixed.
EXPECTED_CSP = re.compile(
    r"default-src 'self'; script-src 'self'; style-src 'self' 'nonce-(?P<nonce>[0-9a-f]{32})'; "
    r"img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
    r"base-uri 'none'; form-action 'self'; object-src 'none'; upgrade-insecure-requests"
)

if not BASE:
    pytest.skip("EDGE_BASE_URL not set (edge tests run in the test stack)", allow_module_level=True)


@pytest.fixture(scope="module")
def edge() -> httpx.Client:
    return httpx.Client(base_url=BASE, verify=False, headers=HOST, timeout=10)


def test_http_redirects_to_https() -> None:
    r = httpx.get(f"{HTTP}/some/page?x=1", headers=HOST, follow_redirects=False, timeout=10)
    assert r.status_code == 301
    assert r.headers["location"] == "https://localhost/some/page?x=1"


def test_spa_has_exact_csp_and_security_headers(edge: httpx.Client) -> None:
    r = edge.get("/")
    assert r.status_code == 200
    assert EXPECTED_CSP.fullmatch(r.headers["content-security-policy"])
    assert "unsafe-inline" not in r.headers["content-security-policy"]
    assert r.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert r.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=(), payment=()"
    assert r.headers["cross-origin-opener-policy"] == "same-origin"
    assert r.headers["cross-origin-resource-policy"] == "same-origin"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"


def test_style_nonce_matches_the_page_and_changes_per_response(edge: httpx.Client) -> None:
    nonces = []
    for path in ("/", "/login", "/some/unknown/page"):
        r = edge.get(path)
        match = EXPECTED_CSP.fullmatch(r.headers["content-security-policy"])
        assert match
        nonce = match.group("nonce")
        assert f'<meta name="csp-nonce" content="{nonce}"' in r.text
        assert "__CSP_NONCE__" not in r.text
        nonces.append(nonce)
    assert len(set(nonces)) == len(nonces)


def test_permissions_policy_allows_full_screen(edge: httpx.Client) -> None:
    """The role assessment opens in full screen (role assessment spec §7.2, §15): the site's own
    origin must keep it, so the policy never lists `fullscreen`."""
    for path in ("/", "/dev/projects/x", "/api/v1/health"):
        policy = edge.get(path).headers.get("permissions-policy", "")
        assert "fullscreen" not in policy, (path, policy)


def test_server_version_is_hidden(edge: httpx.Client) -> None:
    server = edge.get("/").headers.get("server", "")
    assert not any(ch.isdigit() for ch in server)


def test_api_health_through_nginx(edge: httpx.Client) -> None:
    r = edge.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    assert r.headers["strict-transport-security"].startswith("max-age=31536000")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-request-id"]
    assert r.headers["cache-control"] == "no-store"


def test_job_event_stream_location_proxies_to_the_api(edge: httpx.Client) -> None:
    """The SSE location (unbuffered, D107) reaches the API: anonymous is the API's own 401 JSON,
    with the API headers and the no-buffering marker; a malformed id falls to `/api/` (422)."""
    r = edge.get("/api/v1/jobs/0b7c1a52-8d1e-4f55-9a3e-2f1c6f2d9b10/events")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"
    assert r.headers["x-accel-buffering"] == "no"
    assert r.headers["x-request-id"]
    assert r.headers["strict-transport-security"].startswith("max-age=31536000")
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    other = edge.get("/api/v1/jobs/not-a-uuid/events")
    assert "x-accel-buffering" not in other.headers


def test_notification_stream_location_proxies_to_the_api(edge: httpx.Client) -> None:
    """The notification stream has its own unbuffered SSE location (D153); only the exact path
    gets it."""
    r = edge.get("/api/v1/notifications/stream")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"
    assert r.headers["x-accel-buffering"] == "no"
    assert r.headers["strict-transport-security"].startswith("max-age=31536000")
    other = edge.get("/api/v1/notifications/streamx")
    assert "x-accel-buffering" not in other.headers


@pytest.mark.parametrize("path", ["/metrics", "/api/v1/health/ready"])
def test_internal_endpoints_are_not_reachable(edge: httpx.Client, path: str) -> None:
    r = edge.get(path)
    assert r.status_code == 404
    # The API's own 404, with every security header (D497): nothing tells them apart.
    assert r.json()["error"]["code"] == "NOT_FOUND"
    assert r.headers["content-security-policy"].startswith("default-src 'none'")
    assert r.headers["strict-transport-security"].startswith("max-age=31536000")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-request-id"]


def test_trace_is_blocked(edge: httpx.Client) -> None:
    assert edge.request("TRACE", "/").status_code == 405


def test_unknown_method_is_blocked(edge: httpx.Client) -> None:
    assert edge.request("PROPFIND", "/api/v1/health").status_code == 405


def test_oversize_body_is_413(edge: httpx.Client) -> None:
    r = edge.post("/api/v1/health", content=b"x" * (1024 * 1024 + 1))
    assert r.status_code == 413


@pytest.mark.parametrize(
    ("body", "status"),
    [(b"", 405), (b"x" * (1024 * 1024 + 1), 413)],
    ids=["from-the-api", "from-nginx-itself"],
)
def test_api_errors_carry_each_security_header_once(
    edge: httpx.Client, body: bytes, status: int
) -> None:
    """Nginx's own errors (413, 429, 502, 504) never reach the API's header middleware."""
    r = edge.post("/api/v1/health", content=body)
    assert r.status_code == status
    for name, value in API_SECURITY_HEADERS:
        assert r.headers.get_list(name.decode()) == [value.decode()], name


def test_spa_fallback_serves_index(edge: httpx.Client) -> None:
    r = edge.get("/some/client/route")
    assert r.status_code == 200
    assert '<div id="root">' in r.text


@pytest.mark.parametrize("path", ["/api/v1/health", "/api/v1/admin/session", "/admin", "/admin/x"])
def test_api_and_admin_carry_one_noindex_header(edge: httpx.Client, path: str) -> None:
    r = edge.get(path)
    assert r.headers.get_list("x-robots-tag") == ["noindex, nofollow"]  # spec §14.17


@pytest.mark.parametrize("path", ["/", "/projects", "/some/client/route"])
def test_public_pages_stay_indexable(edge: httpx.Client, path: str) -> None:
    assert "x-robots-tag" not in edge.get(path).headers


def test_robots_txt_does_not_name_the_admin_area(edge: httpx.Client) -> None:
    r = edge.get("/robots.txt")
    assert r.status_code == 200
    assert "admin" not in r.text.lower()


def test_api_trailing_slash_is_a_relative_308(edge: httpx.Client) -> None:
    r = edge.post("/api/v1/health/?x=1", follow_redirects=False)
    assert r.status_code == 308
    assert r.headers["location"] == "/api/v1/health?x=1"


def test_unknown_host_is_rejected_by_api(edge: httpx.Client) -> None:
    r = edge.get("/api/v1/health", headers={"Host": "evil.example"})
    assert r.status_code == 400


def test_tls_1_1_is_refused() -> None:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.maximum_version = ssl.TLSVersion.TLSv1_1
    ctx.minimum_version = ssl.TLSVersion.TLSv1
    host, port = BASE.removeprefix("https://").split(":")
    import socket  # noqa: PLC0415

    with (
        socket.create_connection((host, int(port)), timeout=5) as sock,
        pytest.raises(ssl.SSLError),
    ):
        ctx.wrap_socket(sock, server_hostname="localhost")


@pytest.mark.parametrize("path", ["/api/v1/public/stats", "/api/v1/public/projects?limit=100"])
@pytest.mark.parametrize("encoding", ["gzip", "br", "identity"])
def test_public_etags_revalidate_through_nginx(
    edge: httpx.Client, path: str, encoding: str
) -> None:
    """D455: Nginx may weaken the tag when it compresses; the weak comparison still matches,
    and the 304 keeps the security headers once each."""
    first = edge.get(path, headers={"Accept-Encoding": encoding})
    assert first.status_code == 200
    tag = first.headers["etag"]
    assert tag.removeprefix("W/").startswith('"')
    assert first.headers["cache-control"] == "private, no-cache"
    again = edge.get(path, headers={"Accept-Encoding": encoding, "If-None-Match": tag})
    assert again.status_code == 304
    assert again.headers["etag"].removeprefix("W/") == tag.removeprefix("W/")
    assert again.headers.get_list("x-content-type-options") == ["nosniff"]
    assert "content-length" not in again.headers or again.headers["content-length"] == "0"
    stale = edge.get(path, headers={"Accept-Encoding": encoding, "If-None-Match": '"stale"'})
    assert stale.status_code == 200


def test_signed_in_reads_stay_no_store_without_an_etag(edge: httpx.Client) -> None:
    r = edge.get("/api/v1/skills")  # anonymous: refused before any cache
    assert r.status_code == 401
    assert "etag" not in r.headers
    assert r.headers["cache-control"] == "no-store"
