"""A signed-in session for the DAST scan (gate step 17, D157, D463). Runs in the `tests` container.

    python scripts/zap_session.py [--role DEVELOPER|CLIENT|ADMIN]

Seeds a fresh, verified user of the role through the test-only router and signs in through
Nginx, as a browser would (HTTPS, `Host: localhost`, same-origin `Origin`, CSRF token); an admin
also gives the TOTP code the test router computes from its seeded secret. Prints one JSON line
`{"cookie": "...", "user_id": "...", "ids": {...}}` for `zap_scan.py`, which hands the cookie to
ZAP and never writes it to a log. `ids` are real ids the API scan puts into its paths: the user's
own, a public project and one of its slots. The test stack's certificate is self-signed, so TLS
verification is off for this target only.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import uuid

import httpx

BASE = os.environ.get("EDGE_BASE_URL", "https://nginx:8443")
# The test stack's PUBLIC_ORIGIN (docker-compose.test.yml), as a browser on it would send.
HEADERS = {"Host": "localhost:8443", "Origin": "https://localhost:8443"}
OK = 200


def _code(r: httpx.Response) -> str:
    """The error code only (never the body: it could echo input)."""
    try:
        return str(r.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return "no error body"


def _ids(client: httpx.Client, user_id: str) -> dict[str, str]:
    """Real ids for the API scan's paths (D463): the user's own and a public project's."""
    ids = {"user_id": user_id, "developer_id": user_id, "client_id": user_id}
    r = client.get("/api/v1/public/projects", params={"limit": 1})
    items = r.json().get("items", []) if r.status_code == OK else []
    if items:
        ids["project_id"] = str(items[0]["id"])
        one = client.get(f"/api/v1/public/projects/{ids['project_id']}")
        slots = one.json().get("slots", []) if one.status_code == OK else []
        if slots:
            ids["slot_id"] = str(slots[0]["id"])
    return ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--role", choices=("DEVELOPER", "CLIENT", "ADMIN"), default="DEVELOPER")
    role = parser.parse_args(argv).role
    # TLS verification is off for this one target: the test stack's self-signed certificate.
    with httpx.Client(base_url=BASE, verify=False, headers=HEADERS, timeout=30) as client:  # noqa: S501  # forbidden-ok: self-signed test-stack certificate, this target only

        def token() -> str:
            r = client.get("/api/v1/auth/csrf")
            r.raise_for_status()
            return str(r.headers.get("x-csrf-token") or client.cookies.get("__Host-ds_csrf"))

        email = f"zap-{uuid.uuid4().hex[:10]}@example.com"
        phone = "+88017" + str(uuid.uuid4().int)[:8]
        password = f"zap scan {secrets.token_urlsafe(18)} 9!"  # new each run, never shown
        seeded = client.post(
            "/api/v1/__test__/seed/user",
            json={
                "role": role,
                "email": email,
                "phone": phone,
                "password": password,
                "verified": True,
                "with_totp": role == "ADMIN",  # admins sign in with a second factor
            },
            headers={"X-CSRF-Token": token()},
        )
        if seeded.status_code != OK:
            print(
                f"zap_session: seeding failed ({seeded.status_code} {_code(seeded)})",
                file=sys.stderr,
            )
            return 1
        login = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password, "captcha": "test-bypass"},
            headers={"X-CSRF-Token": token()},
        )
        if login.status_code == OK and login.json().get("status") == "TOTP_REQUIRED":
            secret = seeded.json().get("totp_secret") or ""
            code = client.get("/api/v1/__test__/totp", params={"secret": secret}).json()["code"]
            login = client.post(
                "/api/v1/auth/login/totp",
                json={"pre_auth": login.json()["pre_auth"], "code": code},
                headers={"X-CSRF-Token": token()},
            )
        if login.status_code != OK or login.json().get("status") != "SIGNED_IN":
            print(
                f"zap_session: sign-in failed ({login.status_code} {_code(login)})",
                file=sys.stderr,
            )
            return 1
        cookies = {k: v for k, v in client.cookies.items() if k.startswith("__Host-ds_")}
        if "__Host-ds_session" not in cookies:
            print("zap_session: no session cookie", file=sys.stderr)
            return 1
        cookie = "; ".join(f"{k}={v}" for k, v in sorted(cookies.items()))
        user_id = str(seeded.json().get("user_id"))
        print(json.dumps({"cookie": cookie, "user_id": user_id, "ids": _ids(client, user_id)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
