"""DAST: ZAP's passive (baseline) scan of the running test stack (spec §16.6; D157, D171).

Used by `make zap` and gate step 17. Run on the host from the repository root, with the test
stack up (`make test-stack-up`):

1. For each role — developer, client and admin (with its second factor) — `zap_session.py` (in
   the `tests` container) seeds a user and signs in through Nginx; the session cookie comes back
   on stdout and is handed to ZAP only (never logged or written to the report folder; the plan
   that carries it is deleted after the scan).
2. ZAP (`zaproxy/zap-stable`, pinned by tag and digest, D171) runs an Automation Framework plan
   inside Nginx's network namespace against `https://localhost:8443`: the session is added to
   every request by the replacer; the spider and the client spider start from the public pages
   and the role's signed-in pages and API reads (a workspace included); the API part (D463)
   requests every GET operation in `docs/api/openapi.json` with real ids where the role has them
   (its own, a public project's) and a made-up one elsewhere (a 404 is scanned too); the
   test-only router, sign-out, money writes, Phase 14's irreversible actions, the SSE streams and
   signed file URLs are excluded; passive rules only (nothing is attacked or changed). ZAP
   accepts the test stack's self-signed certificate; TLS stays on.
3. The JSON report decides: any High or Medium alert fails, unless `infra/zap/ignore.json` lists
   that alert with the DECISIONS entry that shows it is a false positive (the entry must exist).

Reports: `runs/zap/<UTC timestamp>/<role>/` (report.json, report.html, summary.txt). Exit 0 =
every role passed.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
IMAGE = (
    "zaproxy/zap-stable:2.17.0@sha256:"
    "9624669db72f54d86c4b46a7064518bd9bf79d8c61a4c31befa9923489f328af"
)
COMPOSE = [
    "docker", "compose", "-p", "devsync-test",
    "-f", "docker-compose.yml", "-f", "docker-compose.test.yml",
]  # fmt: skip
NGINX = "devsync-test-nginx-1"
TARGET = "https://localhost:8443"
OPENAPI = ROOT / "docs" / "api" / "openapi.json"
IGNORE_FILE = ROOT / "infra" / "zap" / "ignore.json"
DECISIONS = ROOT / "DECISIONS.md"
FAILING = {"3": "High", "2": "Medium"}

ROLES = ("DEVELOPER", "CLIENT", "ADMIN")
# Pages a signed-in developer opens (the SPA shell plus the API reads behind them).
START_PAGES = [
    "/", "/login", "/register", "/dev", "/dev/find", "/dev/bids", "/dev/projects",
    "/dev/profile", "/dev/reputation", "/dev/earnings", "/notifications", "/settings",
]  # fmt: skip
START_API = [
    "/api/v1/health", "/api/v1/me", "/api/v1/me/projects", "/api/v1/me/bids",
    "/api/v1/notifications", "/api/v1/notifications/unread-count",
    "/api/v1/notification-preferences", "/api/v1/projects/search", "/api/v1/skills",
    "/api/v1/public/stats",
    # Phase 10 (D177, D197): the developer's money reads.
    "/api/v1/wallet", "/api/v1/wallet/transactions", "/api/v1/me/earnings",
    "/api/v1/me/earnings.csv",
    # Asked for by name, so they don't depend on how far the client spider gets in its two minutes.
    "/api/v1/me/certificates", "/api/v1/me/external-reviews", "/api/v1/me/reputation/history",
    "/api/v1/coding-challenges",
]  # fmt: skip
# The client's and the admin's pages (D463): their dashboards and the main Phase 13–14 screens.
CLIENT_PAGES = [
    "/", "/client", "/client/projects", "/client/projects/new", "/client/teams",
    "/client/payments", "/client/disputes", "/client/analytics", "/notifications", "/settings",
]  # fmt: skip
ADMIN_PAGES = [
    "/admin", "/admin/users", "/admin/projects", "/admin/disputes", "/admin/reports",
    "/admin/flags", "/admin/contests", "/admin/alerts", "/admin/payments", "/admin/policies",
    "/admin/settings", "/admin/fairness", "/admin/audit", "/admin/assessments",
    "/admin/content", "/admin/formation-runs", "/admin/reputation",
]  # fmt: skip
PAGES = {"DEVELOPER": START_PAGES, "CLIENT": CLIENT_PAGES, "ADMIN": ADMIN_PAGES}
HOME = {"DEVELOPER": "/dev", "CLIENT": "/client", "ADMIN": "/admin"}
EXCLUDE = [
    r".*/api/v1/__test__/.*",  # the test-only router (resets limits, seeds data)
    # Money writes stay out of the spider (D177): they move simulated money.
    r".*/api/v1/wallet/deposit.*",
    r".*/api/v1/projects/[^/]+/start.*",
    r".*/api/v1/milestones/[^/]+/escrow/fund.*",
    r".*/api/v1/submissions/[^/]+/(approve|request-changes).*",
    r".*/api/v1/splits/.*",
    r".*/api/v1/disputes$",
    r".*/api/v1/auth/logout.*",
    r".*/api/v1/notifications/stream.*",  # SSE: would hold the spider open
    r".*/api/v1/jobs/.*/events.*",
    r".*/api/v1/files/blob/.*",  # signed, short-lived URLs
    # Phase 14's irreversible actions (D463): decisions, sanctions, deletions, acceptances.
    r".*/api/v1/me/delete.*",
    r".*/api/v1/me/policy-acceptances.*",
    r".*/api/v1/me/sanctions/.*",
    r".*/api/v1/admin/users/[^/]+/(suspend|sanctions|restore).*",
    r".*/api/v1/admin/sanctions/.*",
    r".*/api/v1/admin/(disputes|appeals|sanction-appeals)/[^/]+/(decision|close|resolve|claim).*",
    r".*/api/v1/admin/(contests|reports|alerts)/[^/]+/(decide|action|resolve).*",
    r".*/api/v1/admin/(reviews|review-responses)/[^/]+/hide.*",
    r".*/api/v1/admin/projects/[^/]+/cancel.*",
    r".*/api/v1/projects/[^/]+/(cancel|agreement/accept).*",
    r".*/api/v1/disputes/[^/]+/(accept-decision|withdraw|appeals|offers).*",
    r".*/api/v1/(offers|appeals|plan-changes|lead-change-requests)/[^/]+/(accept|decline|withdraw).*",
    r".*/api/v1/invitations/[^/]+/accept.*",
    r".*/api/v1/reports$",
]
NOBODYS_ID = uuid.UUID("5eed0000-0000-4000-8000-000000000001")  # an id no row has
# GET operations the API part leaves out: streams, signed blobs, the test router, file downloads.
API_SKIP = re.compile(r"/stream$|/events$|/files/blob/|/__test__/")


def _value(param: dict[str, Any], ids: dict[str, str]) -> str | None:
    """A value for a path or required query parameter: a real id when the role has one."""
    name = str(param.get("name", ""))
    schema = param.get("schema") or {}
    kind, fmt = schema.get("type"), schema.get("format")
    if name in ids:
        value: str | None = ids[name]
    elif schema.get("enum"):
        value = str(schema["enum"][0])
    elif fmt == "uuid" or name.endswith("_id"):
        value = str(NOBODYS_ID)
    elif fmt == "date":
        value = (date(2026, 12, 1) if name in ("from", "a") else date(2026, 12, 25)).isoformat()
    elif kind == "integer":
        value = "1"
    elif kind == "string":
        value = "x"
    else:
        value = None
    return value


def api_requests(spec: dict[str, Any], ids: dict[str, str]) -> list[str]:
    """Every GET operation of the OpenAPI document as a URL (D463), path parameters filled."""
    urls: list[str] = []
    for path, ops in sorted(spec.get("paths", {}).items()):
        op = ops.get("get")
        if op is None or API_SKIP.search(path) or any(re.fullmatch(x, path) for x in EXCLUDE):
            continue
        url, query, ok = path, [], True
        for param in [*ops.get("parameters", []), *op.get("parameters", [])]:
            where = param.get("in")
            if where == "path" or (where == "query" and param.get("required")):
                value = _value(param, ids)
                if value is None:
                    ok = False
                    break
                if where == "path":
                    url = url.replace("{" + str(param["name"]) + "}", value)
                else:
                    query.append(f"{param['name']}={value}")
        if ok and "{" not in url:
            urls.append(url + ("?" + "&".join(query) if query else ""))
    return urls


SECRET_COOKIE = re.compile(r"(__Host-ds_[a-z]+=)[^;\s\"']+")


def redact(text: str, cookie: str) -> str:
    """ZAP echoes its plan (the replacer's value included) in its output: drop the session."""
    return SECRET_COOKIE.sub(r"\1<redacted>", text.replace(cookie, "<redacted>"))


def _plan(
    cookie: str,
    workspace: str,
    user_id: str,
    *,
    role: str = "DEVELOPER",
    api_paths: list[str] | None = None,
) -> str:
    tabs = ("overview", "milestones", "payments")
    pages = [*PAGES[role], *(f"/w/{workspace}/{t}" for t in tabs if role != "ADMIN")]
    urls = [f"{TARGET}{p}" for p in pages]
    reads = START_API if role == "DEVELOPER" else [
        "/api/v1/health", "/api/v1/me", "/api/v1/notifications", "/api/v1/public/stats",
        *(["/api/v1/wallet", "/api/v1/wallet/transactions"] if role == "CLIENT" else []),
    ]  # fmt: skip
    api = [f"{TARGET}{p}" for p in [*reads, f"/api/v1/projects/{workspace}/dashboard",
                                    f"/api/v1/projects/{workspace}/payments",
                                    f"/api/v1/developers/{user_id}/reputation",
                                    *(api_paths or [])]]  # fmt: skip
    api = list(dict.fromkeys(api))
    # `/me` answers 200 only when signed in: if the session didn't take, the plan fails here
    # instead of passing a scan that only ever saw sign-in pages.
    signed_in = {"url": f"{TARGET}/api/v1/me", "method": "GET", "responseCode": 200}
    plan = {
        "env": {
            "contexts": [
                {
                    "name": "devsync",
                    "urls": [f"{TARGET}/"],
                    "includePaths": [f"{re.escape(TARGET)}/.*"],
                    "excludePaths": EXCLUDE,
                }
            ],
            "parameters": {"failOnError": True, "progressToStdout": True},
        },
        "jobs": [
            {
                "type": "replacer",
                "parameters": {"deleteAllRules": True},
                "rules": [
                    {
                        "description": "devsync test session",
                        "url": f"{re.escape(TARGET)}/.*",
                        "matchType": "req_header",
                        "matchString": "Cookie",
                        "matchRegex": False,
                        "replacementString": cookie,
                        "tokenProcessing": False,
                    }
                ],
            },
            {"type": "passiveScan-config", "parameters": {"maxAlertsPerRule": 10}},
            {
                "type": "requestor",
                "requests": [signed_in, *({"url": u, "method": "GET"} for u in [*urls, *api])],
            },
            {
                "type": "spider",
                "parameters": {"context": "devsync", "url": f"{TARGET}/", "maxDuration": 2},
            },
            {
                "type": "spiderClient",
                # ZAP opens one Firefox per two CPU cores by default: 8 on the gate laptop, which
                # ran out of memory and answered the scan with 5xx errors.
                "parameters": {
                    "context": "devsync",
                    "url": f"{TARGET}{HOME[role]}",
                    "maxDuration": 2,
                    "numberOfBrowsers": 2,
                },
            },
            {"type": "passiveScan-wait", "parameters": {"maxDuration": 5}},
            *[
                {
                    "type": "report",
                    "parameters": {
                        "template": template,
                        "reportDir": "/zap/wrk/",
                        "reportFile": name,
                        "reportTitle": "DevSync DAST (ZAP baseline)",
                    },
                }
                for template, name in (
                    ("traditional-json", "report.json"),
                    ("traditional-html", "report.html"),
                )
            ],
        ],
    }
    return json.dumps(plan, indent=2)  # JSON is valid YAML for ZAP's plan loader


def _session(role: str = "DEVELOPER") -> tuple[str, str, dict[str, str]]:
    proc = subprocess.run(
        [
            *COMPOSE,
            "run",
            "--rm",
            "-T",
            "tests",
            "python",
            "scripts/zap_session.py",
            "--role",
            role,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
    if proc.returncode != 0 or not lines:
        # stderr only: the session never travels through a log.
        sys.exit(f"zap: could not get a session ({proc.returncode}): {proc.stderr.strip()[-400:]}")
    session = json.loads(lines[-1])
    return str(session["cookie"]), str(session["user_id"]), dict(session.get("ids") or {})


def _ignored() -> dict[str, str]:
    """pluginid -> decision id, each one checked against DECISIONS.md."""
    if not IGNORE_FILE.exists():
        return {}
    entries = json.loads(IGNORE_FILE.read_text(encoding="utf-8"))
    decisions = DECISIONS.read_text(encoding="utf-8")
    out: dict[str, str] = {}
    for e in entries:
        decision = str(e["decision"])
        if not re.fullmatch(r"D\d+", decision) or f"**{decision} ·" not in decisions:
            sys.exit(f"zap: ignore entry {e} names no DECISIONS entry")
        out[str(e["pluginid"])] = decision
    return out


def _verdict(report: Path) -> tuple[bool, str]:
    data = json.loads(report.read_text(encoding="utf-8"))
    ignored = _ignored()
    counts = {"High": 0, "Medium": 0, "Low": 0, "Informational": 0}
    failing: list[str] = []
    for site in data.get("site", []):
        for alert in site.get("alerts", []):
            level = {"3": "High", "2": "Medium", "1": "Low", "0": "Informational"}.get(
                str(alert.get("riskcode")), "Informational"
            )
            counts[level] += 1
            pid = str(alert.get("pluginid"))
            if str(alert.get("riskcode")) in FAILING and pid not in ignored:
                urls = sorted({i.get("uri", "") for i in alert.get("instances", [])})[:3]
                failing.append(f"{level} {pid} {alert.get('name')}: {', '.join(urls)}")
    summary = (
        f"High {counts['High']}, Medium {counts['Medium']}, Low {counts['Low']}, "
        f"Informational {counts['Informational']}"
    )
    if ignored:
        summary += f"; ignored with decisions: {', '.join(sorted(set(ignored.values())))}"
    if failing:
        return False, summary + "\n" + "\n".join(failing)
    return True, summary


def _scan(role: str, out: Path, spec: dict[str, Any]) -> tuple[bool, str]:
    """One role's scan into `out`: its session, its plan, ZAP, the verdict."""
    out.mkdir(parents=True, exist_ok=True)
    out.chmod(0o777)  # ZAP runs as its own user in the container
    plan = out / "plan.yaml"
    cookie, user_id, ids = _session(role)
    paths = api_requests(spec, ids)
    plan.write_text(
        _plan(cookie, ids.get("project_id", str(uuid.uuid4())), user_id, role=role,
              api_paths=paths),
        encoding="utf-8",
    )  # fmt: skip
    plan.chmod(0o644)
    try:
        proc = subprocess.run(
            [
                "docker", "run", "--rm", "--network", f"container:{NGINX}",
                "-v", f"{out}:/zap/wrk:rw", IMAGE,
                # Its own proxy port: it shares Nginx's network, where 8080 is taken.
                "zap.sh", "-cmd", "-port", "8099", "-autorun", "/zap/wrk/plan.yaml",
            ],
            capture_output=True,
            text=True,
            timeout=1800,
            check=False,
        )  # fmt: skip
    finally:
        plan.unlink(missing_ok=True)  # it carried the session
    output = redact(proc.stdout + proc.stderr, cookie)
    (out / "zap-output.txt").write_text(output, encoding="utf-8")
    for name in ("report.json", "report.html"):  # belt and braces: no session in a report
        path = out / name
        if path.exists():
            path.write_text(redact(path.read_text(encoding="utf-8"), cookie), encoding="utf-8")
    report = out / "report.json"
    if f"Difference in response code values for message GET {TARGET}/api/v1/me" in output:
        return False, f"the {role} scan wasn't signed in (GET /api/v1/me); see zap-output.txt"
    if proc.returncode == 1:  # 0 = clean, 2 = plan warnings only; 1 = a job failed
        return False, f"the {role} scan plan failed; see zap-output.txt"
    if not report.exists():
        return False, f"no {role} report (exit {proc.returncode}); see zap-output.txt"
    ok, summary = _verdict(report)
    summary = f"{summary.splitlines()[0]}; API reads requested: {len(paths)}" + "".join(
        "\n" + line for line in summary.splitlines()[1:]
    )
    (out / "summary.txt").write_text(summary + "\n", encoding="utf-8")
    return ok, summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=None, help="report folder")
    parser.add_argument("--role", choices=(*ROLES, "all"), default="all")
    args = parser.parse_args()
    if not shutil.which("docker"):
        sys.exit("zap: docker is needed")
    running = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, check=True
    ).stdout.split()
    if NGINX not in running:
        sys.exit("zap: the test stack isn't running (make test-stack-up)")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    root = args.out or ROOT / "runs" / "zap" / stamp
    spec = json.loads(OPENAPI.read_text(encoding="utf-8"))
    roles = ROLES if args.role == "all" else (args.role,)
    verdicts = []
    for role in roles:
        ok, summary = _scan(role, root / role.lower(), spec)
        verdicts.append((role, ok, summary))
        print(f"zap: {role.lower()} {'PASS' if ok else 'FAIL'} — {summary.splitlines()[0]}")
        if not ok:
            print("\n".join(summary.splitlines()[1:]))
    rel = root.relative_to(ROOT) if root.is_relative_to(ROOT) else root
    passed = all(ok for _r, ok, _s in verdicts)
    roles_text = "; ".join(f"{r.lower()}: {s.splitlines()[0]}" for r, _ok, s in verdicts)
    print(f"zap: {'PASS' if passed else 'FAIL'} — {roles_text} (reports: {rel})")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
