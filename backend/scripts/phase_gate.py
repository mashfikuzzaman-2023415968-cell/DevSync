"""Phase gate, run with `make gate PHASE=N` (spec §16.5).

Goes through the gate steps in order and stops at the first failure, unless you pass
`--keep-going`. At the end it prints a summary table, saves `runs/gates/phase-N.json`, adds a
line to PROGRESS.md and, if everything passed, writes `.phase`.

A step for something that isn't built yet reports N/A and says why, so the same gate keeps
working as the project grows. Don't loosen a step just to get a pass (spec §16.10).

The script itself uses only the standard library and runs on the host. Python tools run in the
`tests` container, and the scanners run from pinned images.

Usage:
  python3 backend/scripts/phase_gate.py --phase 0 [--keep-going] [--offline] [--only a,b]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
RUNS = ROOT / "runs" / "gates"
PROJECT = "devsync-test"
COMPOSE = [
    "docker",
    "compose",
    "-p",
    PROJECT,
    "-f",
    "docker-compose.yml",
    "-f",
    "docker-compose.test.yml",
]

# Scanner images are pinned; bump them on purpose, not by accident (spec §14.21).
SEMGREP_IMAGE = "semgrep/semgrep:1.95.0"
GITLEAKS_IMAGE = "zricethezav/gitleaks:v8.21.2"
TRIVY_IMAGE = "aquasec/trivy:0.57.1"
PLAYWRIGHT_IMAGE = "mcr.microsoft.com/playwright:v1.63.0-noble"


# Minimum coverage per phase as (backend, frontend), from spec §16.5.
def coverage_thresholds(phase: int) -> tuple[int, int]:
    """Return the backend and frontend coverage minimums for this phase."""
    if phase <= 3:
        return 75, 60
    if phase <= 9:
        return 85, 70
    return 90, 75


# These need at least 95% coverage from the phase they first appear in (spec §16.5, step 9).
CRITICAL_MODULES = (
    "app/core/security.py",
    "app/core/sessions.py",
    "app/core/csrf.py",
    "app/core/authz.py",
    "app/core/ratelimit.py",
    "app/core/redirects.py",
    "app/core/money.py",
    "app/core/idempotency.py",  # money endpoints' replay protection (Phase 10)
    "app/services/ledger",
    "app/uploads/",
    "app/algorithms/",
    # Phase 14 (§16.5): the calendar, the hashes, the content rules and the gates.
    "app/core/workdays.py",
    "app/core/canonical.py",
    "app/core/content_checks.py",
    "app/core/restricted.py",
)
INITIAL_JS_BUDGET_GZIP = 250 * 1024
ROUTE_CHUNK_BUDGET_GZIP = 150 * 1024  # spec §13.7
SCENE_CHUNK_BUDGET_GZIP = 220 * 1024  # spec §13.12 (lazy 3D chunk)
SCENE_MODULE = "src/components/three/TalentConstellation.tsx"
LANDING_MODULE = "src/features/landing/LandingPage.tsx"
DEV_TOOL_MARKERS = ("UiKitPage", "StillsPage", "__stillReady")


@dataclass
class StepResult:
    """One row of the gate table."""

    number: int
    name: str
    status: str  # PASS | FAIL | N/A | SKIP
    seconds: float
    notes: str = ""


@dataclass
class Gate:
    """Gate run state."""

    phase: int
    offline: bool
    keep_going: bool
    only: set[str] = field(default_factory=set)
    results: list[StepResult] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)


class StepFailed(Exception):  # noqa: N818 - reads as a verdict in step code
    """Raised by a step with a short reason."""


class NotApplicable(Exception):  # noqa: N818
    """Raised by a step that does not apply to this phase yet."""


ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _save_failed_output(cmd: list[str], output: str) -> str:
    """Save the full output of a failed command to a file. The last lines we show in the report
    often miss the real cause, because pytest prints each failure's details before its summary."""
    RUNS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = RUNS / f"failed-{stamp}.log"
    path.write_text(f"$ {shlex.join(cmd)}\n\n{output}", encoding="utf-8")
    return str(path.relative_to(ROOT))


def run(
    cmd: list[str],
    *,
    cwd: Path = ROOT,
    env: dict[str, str] | None = None,
    timeout: int = 1800,
    capture: bool = True,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a command. If it fails, raise StepFailed with the last lines of its output."""
    # No colours: the gate reads test counts from the output and colour codes get in the way.
    merged = {
        **os.environ,
        "HOST_UID_GID": f"{os.getuid()}:{os.getgid()}",
        "NO_COLOR": "1",
        "FORCE_COLOR": "0",
        **(env or {}),
    }
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        env=merged,
        timeout=timeout,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        check=False,
    )
    if proc.stdout:
        proc.stdout = ANSI_ESCAPE.sub("", proc.stdout)
    if check and proc.returncode != 0:
        tail = "\n".join((proc.stdout or "").strip().splitlines()[-25:])
        saved = _save_failed_output(cmd, proc.stdout or "")
        raise StepFailed(
            f"`{' '.join(cmd[:6])}…` exited {proc.returncode} (full output: {saved})\n{tail}"
        )
    return proc


def in_tests(
    args: list[str], *, timeout: int = 1800, no_deps: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run a command in the `tests` container (Python 3.12 plus the dev tools)."""
    base = [*COMPOSE, "run", "--rm", "-T"]
    if no_deps:
        base.append("--no-deps")
    return run([*base, "tests", *args], timeout=timeout)


# --------------------------------------------------------------------------- steps


def step_environment(g: Gate) -> str:
    notes = []
    for tool, args in (("docker", ["--version"]), ("node", ["--version"]), ("npm", ["--version"])):
        if not shutil.which(tool):
            raise StepFailed(f"{tool} not installed")
        notes.append(run([tool, *args]).stdout.strip().split("\n")[0])
    run(["docker", "info", "--format", "{{.ServerVersion}}"])
    untracked = run(["git", "ls-files", "--others", "--exclude-standard"]).stdout.split()
    suspicious = [f for f in untracked if re.search(r"(\.env$|\.pem$|\.key$|id_rsa|\.p12$)", f)]
    if suspicious:
        raise StepFailed(f"untracked secret-like files: {suspicious}")
    if not (ROOT / ".env").exists():
        run([sys.executable, "backend/scripts/gen_env.py"])
        notes.append("generated .env")
    if not (ROOT / "infra/nginx/certs/dev.crt").exists():
        run(["sh", "infra/nginx/make-certs.sh"])
        notes.append("generated dev cert")
    return "; ".join(notes)


def step_build(g: Gate) -> str:
    run([*COMPOSE, "--profile", "tools", "build"], timeout=3600)
    run(["npm", "ci", "--no-audit", "--no-fund"], cwd=FRONTEND, timeout=1800)
    run(["npm", "run", "build"], cwd=FRONTEND, timeout=900)
    notes = check_bundle_budget()
    if g.phase >= 2:
        notes += "; " + check_no_dev_tools()
        # Separate build with the dev tools (UI kit, stills) for the visual step; never deployed.
        run(
            ["npx", "vite", "build", "--outDir", "dist-kit", "--emptyOutDir"],
            cwd=FRONTEND,
            env={"VITE_DEV_TOOLS": "1"},
            timeout=900,
        )
    return notes


def _gzip_size(path: Path) -> int:
    import gzip  # noqa: PLC0415

    return len(gzip.compress(path.read_bytes()))


def _chunk_closure(manifest: dict[str, Any], key: str) -> set[str]:
    """Return the files a manifest entry needs on load: itself plus everything it imports."""
    files: set[str] = set()
    stack = [key]
    seen: set[str] = set()
    while stack:
        k = stack.pop()
        if k in seen or k not in manifest:
            continue
        seen.add(k)
        files.add(manifest[k]["file"])
        stack.extend(manifest[k].get("imports", []))
    return files


def check_bundle_budget() -> str:
    """Check the bundle sizes (all gzipped, spec §13.7 and §13.12): initial JS and the homepage
    up to 250 KB, route chunks up to 150 KB, the 3D chunk up to 220 KB."""
    dist = FRONTEND / "dist"
    manifest = json.loads((dist / ".vite" / "manifest.json").read_text(encoding="utf-8"))
    entry = next(k for k, v in manifest.items() if v.get("isEntry"))
    initial_files = _chunk_closure(manifest, entry)
    initial = sum(_gzip_size(dist / f) for f in initial_files)
    if initial > INITIAL_JS_BUDGET_GZIP:
        raise StepFailed(f"initial JS {initial / 1024:.1f} KB gzip > 250 KB budget")
    notes = [f"initial JS {initial / 1024:.1f} KB"]
    if LANDING_MODULE in manifest:
        home_files = initial_files | _chunk_closure(manifest, LANDING_MODULE)
        home = sum(_gzip_size(dist / f) for f in home_files)
        if home > INITIAL_JS_BUDGET_GZIP:
            raise StepFailed(f"homepage initial JS {home / 1024:.1f} KB gzip > 250 KB budget")
        notes.append(f"homepage {home / 1024:.1f} KB")
    too_big = []
    for key, chunk in manifest.items():
        if not chunk["file"].endswith(".js") or chunk["file"] in initial_files:
            continue
        size = _gzip_size(dist / chunk["file"])
        limit = SCENE_CHUNK_BUDGET_GZIP if key == SCENE_MODULE else ROUTE_CHUNK_BUDGET_GZIP
        if size > limit:
            too_big.append(f"{key} {size / 1024:.1f} KB > {limit // 1024} KB")
        if key == SCENE_MODULE:
            notes.append(f"3D chunk {size / 1024:.1f} KB")
    if too_big:
        raise StepFailed(f"chunk budgets exceeded: {too_big}")
    return ", ".join(notes) + " gzip (budgets 250/150/220 KB)"


def check_no_dev_tools() -> str:
    """The UI kit and the stills renderer must not be in the production build (spec §17)."""
    hits = [
        f.name
        for f in (FRONTEND / "dist" / "assets").glob("*.js")
        for marker in DEV_TOOL_MARKERS
        if marker in f.read_text(encoding="utf-8")
    ]
    if hits:
        raise StepFailed(f"development tools found in the production build: {sorted(set(hits))}")
    return "no dev tools in dist"


def step_lint(g: Gate) -> str:
    in_tests(["ruff", "format", "--check", "."], no_deps=True)
    in_tests(["ruff", "check", "."], no_deps=True)
    run(["npx", "eslint", ".", "--max-warnings", "0"], cwd=FRONTEND)
    run(["npx", "prettier", "--check", "."], cwd=FRONTEND)
    return "ruff, eslint, prettier clean"


def step_types(g: Gate) -> str:
    in_tests(["mypy"], no_deps=True)
    run(["npx", "tsc", "-b", "--noEmit"], cwd=FRONTEND)
    return "mypy (strict core) + tsc strict clean"


def step_static_security(g: Gate) -> str:
    in_tests(["bandit", "-q", "-c", "pyproject.toml", "-r", "app", "-ll"], no_deps=True)
    notes = ["bandit"]
    run(
        [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{ROOT}:/repo:ro",
            "-w",
            "/repo",
            GITLEAKS_IMAGE,
            "detect",
            "--no-git",
            "--source",
            "/repo",
            "--config",
            "/repo/.gitleaks.toml",
            "--no-banner",
            "--redact",
        ],
        timeout=600,
    )
    notes.append("gitleaks")
    if g.offline:
        notes.append("semgrep skipped (--offline: registry rules need network)")
    else:
        run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{ROOT}:/src",
                "-w",
                "/src",
                SEMGREP_IMAGE,
                "semgrep",
                "scan",
                "--error",
                "--metrics=off",
                "--quiet",
                "--config",
                "p/owasp-top-ten",
                "--config",
                "p/python",
                "--config",
                "p/react",
                "--config",
                "p/secrets",
                "--config",
                "infra/semgrep/devsync.yml",
                "--exclude",
                "node_modules",
                "--exclude",
                ".venv",
                "--exclude",
                "dist",
                "--exclude",
                "tests",
                "--exclude",
                "e2e",
            ],
            timeout=1800,
        )
        notes.append("semgrep")
    return ", ".join(notes) + " clean"


def step_structure(g: Gate) -> str:
    run([sys.executable, "backend/scripts/check_forbidden.py", str(ROOT)])
    in_tests(["python", "scripts/check_layers.py"], no_deps=True)
    # Every module has tests of its own (spec §16.1); the table in docs/TESTING.md is refreshed
    # after the test steps, when this run's coverage report exists.
    run([sys.executable, "backend/scripts/check_module_tests.py", str(ROOT)])
    notes = ["forbidden patterns", "layers", "module tests"]
    if g.phase >= 1:
        in_tests(["python", "scripts/check_rls.py"])
        notes.append("RLS coverage")
    else:
        notes.append("RLS coverage N/A (enforced from phase 1)")
    review = ROOT / "docs" / "security-reviews" / f"phase-{g.phase:02d}.md"
    if not review.exists():
        raise StepFailed(f"missing security review {review.relative_to(ROOT)} (spec §14.22)")
    text = review.read_text(encoding="utf-8")
    match = re.search(r"Unresolved high findings:\s*(\d+)", text)
    if not match:
        raise StepFailed("security review lacks an 'Unresolved high findings: N' line")
    if int(match.group(1)) != 0:
        raise StepFailed(f"security review lists {match.group(1)} unresolved high finding(s)")
    notes.append("security review present, 0 unresolved high")
    return ", ".join(notes)


# Advisories with no fixed release, approved one by one in DECISIONS.md (D51). Each is skipped only
# while that exact version is pinned, so the exception ends with the next upgrade.
AUDIT_EXCEPTIONS = {"CVE-2026-137940": "pillow==13.0.0"}


def audit_exceptions(lock: str) -> list[str]:
    """The approved advisories whose exact pinned version is in the lock file."""
    pins = {line.split()[0] for line in lock.splitlines() if line[:1].isalnum()}
    return [vuln for vuln, pin in AUDIT_EXCEPTIONS.items() if pin in pins]


def step_dependency_audit(g: Gate) -> str:
    if g.offline:
        raise NotApplicable("--offline: dependency databases need network (recorded)")
    skipped = audit_exceptions((ROOT / "backend/requirements.lock").read_text(encoding="utf-8"))
    pip_audit = [
        "pip-audit",
        "--strict",
        "--progress-spinner",
        "off",
        "-r",
        "requirements.lock",
        "-r",
        "requirements-dev.lock",
        "--require-hashes",
        "--disable-pip",
        *(arg for vuln in skipped for arg in ("--ignore-vuln", vuln)),
    ]
    try:
        in_tests(pip_audit, no_deps=True)
    except StepFailed as exc:
        # A timeout while reaching the advisory database is not a finding, so try once more. A real
        # vulnerability fails both attempts.
        if "Timeout" not in str(exc) and "timed out" not in str(exc):
            raise
        time.sleep(10)
        in_tests(pip_audit, no_deps=True)
    run(["npm", "audit", "--audit-level=high"], cwd=FRONTEND)
    for image in ("devsync/backend:local", "devsync/nginx:local"):
        run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                "/var/run/docker.sock:/var/run/docker.sock:ro",
                "-v",
                "devsync-trivy-cache:/root/.cache/trivy",  # reuse the DB between runs
                TRIVY_IMAGE,
                "image",
                "--quiet",
                # Some networks can't reach mirror.gcr.io, so use GitHub's registry instead.
                "--db-repository",
                "ghcr.io/aquasecurity/trivy-db:2",
                "--java-db-repository",
                "ghcr.io/aquasecurity/trivy-java-db:1",
                "--exit-code",
                "1",
                "--ignore-unfixed",
                "--severity",
                "HIGH,CRITICAL",
                image,
            ],
            timeout=1800,
        )
    noted = f"; approved exception (D51): {', '.join(skipped)}" if skipped else ""
    return f"pip-audit, npm audit, trivy (backend, nginx) clean{noted}"


def step_migrations(g: Gate) -> str:
    run([*COMPOSE, "down", "-v", "--remove-orphans"], timeout=300)
    run([*COMPOSE, "up", "-d", "--wait", "postgres", "redis"], timeout=600)
    in_tests(["alembic", "upgrade", "head"])
    in_tests(["alembic", "downgrade", "-1"])
    in_tests(["alembic", "upgrade", "head"])
    in_tests(["alembic", "check"])
    return "upgrade → downgrade -1 → upgrade on empty DB; no model drift"


def step_backend_tests(g: Gate) -> str:
    backend_min, _ = coverage_thresholds(g.phase)
    run([*COMPOSE, "up", "-d", "--wait", "postgres", "redis", "api", "nginx"], timeout=900)
    report = "/runs/gates/coverage-backend.json"
    in_tests(
        [
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-m",
            # The fuzz suite runs once, in the API-contract step; including it here would run
            # the gate's most expensive suite twice (coverage without it: 95.8%, floor 85%).
            "not perf and not chaos and not fuzz and not sandbox",
            "--cov=app",
            "--cov-branch",
            f"--cov-report=json:{report}",
            f"--cov-fail-under={backend_min}",
            "--junitxml=/runs/gates/junit-backend.xml",
        ],
        timeout=3600,
    )
    data = json.loads((RUNS / "coverage-backend.json").read_text(encoding="utf-8"))
    low = []
    for path, info in data["files"].items():
        if path.startswith(CRITICAL_MODULES) and info["summary"]["percent_covered"] < 95:
            low.append(f"{path} {info['summary']['percent_covered']:.1f}%")
    if low:
        raise StepFailed(f"security-critical modules below 95%: {low}")
    junit = (RUNS / "junit-backend.xml").read_text(encoding="utf-8")
    tests = int(re.search(r'tests="(\d+)"', junit).group(1))  # type: ignore[union-attr]
    skipped = int(re.search(r'skipped="(\d+)"', junit).group(1))  # type: ignore[union-attr]
    g.counts["backend_tests"] = tests - skipped
    total = data["totals"]["percent_covered"]
    return (
        f"{tests - skipped} passed, {skipped} skipped; coverage {total:.1f}% (min {backend_min}%)"
    )


def step_security_suite(g: Gate) -> str:
    if g.phase < 1:
        raise NotApplicable("security suite must be non-empty from phase 1")
    proc = in_tests(["pytest", "-q", "-p", "no:cacheprovider", "-m", "security"])
    if "no tests ran" in proc.stdout or " passed" not in proc.stdout:
        raise StepFailed("security suite is empty")
    return proc.stdout.strip().splitlines()[-1]


def step_api_contract(g: Gate) -> str:
    in_tests(["python", "scripts/check_openapi.py"], no_deps=True)
    if g.phase < 1:
        return "contract lint + committed openapi.json match; fuzzing from phase 1"
    proc = in_tests(["pytest", "-q", "-p", "no:cacheprovider", "-m", "fuzz"])
    if "no tests ran" in proc.stdout or " passed" not in proc.stdout:
        raise StepFailed("the fuzz (schemathesis) suite is empty")
    return (
        f"contract lint, openapi.json match, schemathesis: {proc.stdout.strip().splitlines()[-1]}"
    )


def step_frontend_tests(g: Gate) -> str:
    _, frontend_min = coverage_thresholds(g.phase)
    out = run(
        [
            "npx",
            "vitest",
            "run",
            "--coverage",
            "--coverage.reporter=json-summary",
            "--coverage.reporter=text-summary",
            f"--coverage.thresholds.lines={frontend_min}",
            f"--coverage.thresholds.branches={frontend_min}",
            f"--coverage.thresholds.functions={frontend_min}",
            f"--coverage.thresholds.statements={frontend_min}",
        ],
        cwd=FRONTEND,
    ).stdout
    passed = re.search(r"Tests\s+(\d+) passed", out)
    g.counts["frontend_tests"] = int(passed.group(1)) if passed else 0
    summary = json.loads((FRONTEND / "coverage/coverage-summary.json").read_text(encoding="utf-8"))
    lines = summary["total"]["lines"]["pct"]
    return f"{g.counts['frontend_tests']} passed; coverage {lines}% lines (min {frontend_min}%)"


def _playwright(
    g: Gate,
    grep: str,
    projects: list[str],
    *,
    env: dict[str, str] | None = None,
    before: str = "",
    command: str | None = None,
    image: str = PLAYWRIGHT_IMAGE,
    docker_args: tuple[str, ...] = (),
) -> str:
    """Run Playwright (or `command`) in the pinned image on the nginx container's network."""
    nginx = run([*COMPOSE, "ps", "-q", "nginx"]).stdout.strip()
    if not nginx:
        raise StepFailed("nginx container is not running")
    args = ["npx", "playwright", "test", "--grep", grep, "--reporter=list"]
    for p in projects:
        args += ["--project", p]
    script = f"{before}{command or shlex.join(args)}"
    env_args: list[str] = []
    # HOME inside the throwaway Playwright container (not a host temp file).
    container_env = {"E2E_BASE_URL": "https://localhost:8443", "HOME": "/tmp", **(env or {})}  # noqa: S108
    for key, value in container_env.items():
        env_args += ["-e", f"{key}={value}"]
    proc = run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            f"container:{nginx}",
            "-v",
            f"{FRONTEND}:/web",
            "-v",
            f"{RUNS}:/runs",
            "-w",
            "/web",
            *env_args,
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--ipc=host",
            *docker_args,
            image,
            "sh",
            "-c",
            script,
        ],
        timeout=3600,
    )
    last = [
        ln
        for ln in proc.stdout.splitlines()
        if "passed" in ln or "failed" in ln or "LIGHTHOUSE" in ln or "fps" in ln
    ]
    return last[-1].strip() if last else "ok"


DEMO_PHASES = {5, 12, 16}  # Demo 3 moved with the renumbering (D366)
# Demo phases whose E2E runs in Chromium only (D307 item 9: 480 tests across four browsers
# outrun the 3,600 s Playwright limit; the user chose Chromium over a longer limit).
CHROMIUM_ONLY_DEMO_PHASES = {12}

# Runs inside the test network; the dev certificate is self-signed.
HEALTH_PROBE = (
    "import httpx\n"
    "r = httpx.get('https://nginx:8443/api/v1/health',\n"
    "    verify=False,\n"  # forbidden-ok: self-signed dev cert, internal test network
    "    headers={'Host': 'localhost'})\n"
    "print(r.status_code, r.headers.get('content-security-policy'))"
)


def step_e2e(g: Gate) -> str:
    projects = (
        ["chromium", "firefox", "webkit", "mobile"]
        if g.phase in DEMO_PHASES - CHROMIUM_ONLY_DEMO_PHASES
        else ["chromium"]
    )
    repeats = 3 if g.phase in DEMO_PHASES else 1
    notes = []
    for n in range(1, repeats + 1):
        try:
            notes.append(_playwright(g, "@e2e", projects))
        except StepFailed:
            # Later steps run Playwright again and clear test-results; keep this pass's
            # screenshots and traces for diagnosis.
            keep = RUNS / "e2e-failures" / f"pass-{n}"
            shutil.rmtree(keep, ignore_errors=True)
            shutil.copytree(FRONTEND / "test-results", keep, dirs_exist_ok=True)
            raise
    # Edge behaviour (HTTPS redirect, headers, limits) is checked from inside the network.
    edge = in_tests(["pytest", "-q", "-p", "no:cacheprovider", "-m", "edge"])
    notes.append("edge: " + edge.stdout.strip().splitlines()[-1])
    return "; ".join(notes)


def step_a11y(g: Gate) -> str:
    return _playwright(g, "@a11y", ["chromium"])


GPU_IMAGE = "devsync-playwright-gpu:1.63.0"


# Mesa drivers by vendor: Intel (ANV) and AMD (RADV) are mature; NVIDIA's open NVK driver
# stalls the GPU process intermittently, so it is used only when nothing else exists.
PREFERRED_GPU_VENDORS = ("0x8086", "0x1002")


def _gpu_device_args() -> tuple[str, ...]:
    """Pass one GPU into the container (spec §13.12 measures 60 fps on real hardware)."""
    nodes = sorted(Path("/sys/class/drm").glob("renderD*"))
    if not nodes:
        raise StepFailed("the 3D frame-rate check needs a GPU (/dev/dri); run the gate on a laptop")

    def vendor(node: Path) -> str:
        try:
            return (node / "device" / "vendor").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    chosen = next((n for n in nodes if vendor(n) in PREFERRED_GPU_VENDORS), nodes[0])
    render = Path("/dev/dri") / chosen.name
    cards = [
        Path("/dev/dri") / c.name
        for c in (chosen / "device" / "drm").iterdir()
        if c.name.startswith("card")
    ]
    args: list[str] = []
    for dev in [render, *cards]:
        args += ["--device", str(dev), "--group-add", str(dev.stat().st_gid)]
    return tuple(args)


def _gpu_image() -> str:
    run(
        ["docker", "build", "-q", "-t", GPU_IMAGE, str(ROOT / "infra" / "playwright-gpu")],
        timeout=1800,
    )
    return GPU_IMAGE


KIT_SERVER = (
    "npx vite preview --outDir dist-kit --port 4173 --strictPort --host 127.0.0.1 "
    ">/tmp/kit.log 2>&1 & sleep 3; "
)


def step_visual(g: Gate) -> str:
    if g.phase < 2:
        raise NotApplicable("visual regression starts in phase 2")
    baselines = FRONTEND / "e2e" / "__screenshots__"
    if not baselines.exists() or not any(baselines.rglob("*.png")):
        raise StepFailed("no visual baselines committed (run `make visual-update`)")
    note = _playwright(
        g, "@visual", ["chromium"], env={"KIT_URL": "http://127.0.0.1:4173"}, before=KIT_SERVER
    )
    count = len(list(baselines.rglob("*.png")))
    return f"{note}; {count} baselines"


def step_performance(g: Gate) -> str:
    if g.phase < 2:
        raise NotApplicable("performance budgets start in phase 2")
    notes = []
    lighthouse = _playwright(
        g,
        "",
        [],
        env={
            "LH_URL": "https://localhost:8443/",
            "LH_OUT": "/runs/lighthouse.json",
            # From Phase 15 the signed-in developer and client dashboards too (D462, D481).
            "LH_SIGNED_IN": "1" if g.phase >= 15 else "0",
        },
        command="node scripts/lighthouse.mjs",
    )
    notes.append(lighthouse)
    # The frame-rate check and the live-3D hero tests need a real GPU: in step 13 Chromium renders
    # WebGL with SwiftShader, so the hero (correctly) shows its poster there (D54).
    fps = _playwright(
        g, "@perf|@gpu", ["chromium-gpu"], image=_gpu_image(), docker_args=_gpu_device_args()
    )
    notes.append(f"frame rate and live 3D on the GPU: {fps}")
    if g.phase >= 4:
        in_tests(["pytest", "-q", "-p", "no:cacheprovider", "-m", "perf"])
        notes.append("algorithm budgets met")
    summary = json.loads((RUNS / "lighthouse.json").read_text(encoding="utf-8"))
    scores = "; ".join(
        f"{r.get('page', 'home')} {r['profile']} {r['scores']['performance']}/"
        f"{r['scores']['accessibility']}/{r['scores']['best-practices']}"
        + (f"/{r['scores']['seo']}" if r.get("page", "home") == "home" else "")
        + f" LCP {r['lcpMs']}ms"
        for r in summary["results"]
    )
    return f"Lighthouse {scores}; " + "; ".join(notes[1:])


def step_dast(g: Gate) -> str:
    """ZAP's passive scan of the running test stack, signed in (D157, D171): any High or Medium
    alert fails unless `infra/zap/ignore.json` names it with a DECISIONS entry."""
    if g.phase < 9:
        raise NotApplicable("ZAP baseline starts in phase 9")
    if g.offline:
        raise NotApplicable(
            "--offline: the ZAP image and the scan need the full machine (recorded)"
        )
    run([*COMPOSE, "up", "-d", "--wait", "postgres", "redis", "api", "nginx"], timeout=600)
    proc = run(["python3", "backend/scripts/zap_scan.py"], timeout=2400, check=False)
    lines = (proc.stdout or "").strip().splitlines()
    verdict = next((ln for ln in reversed(lines) if ln.startswith("zap: ")), "")
    if proc.returncode != 0:
        tail = "\n".join(lines[-15:])
        raise StepFailed(f"ZAP found High/Medium alerts or could not run:\n{tail}")
    return verdict.removeprefix("zap: ") or "ZAP baseline passed"


def step_phase_checks(g: Gate) -> str:
    checks: dict[int, Callable[[Gate], str]] = {
        0: phase0_checks,
        1: phase1_checks,
        2: phase2_checks,
        3: phase3_checks,
        4: phase4_checks,
        5: phase5_checks,
        6: phase6_checks,
        7: phase7_checks,
        8: phase8_checks,
        9: phase9_checks,
        10: phase10_checks,
        11: phase11_checks,
        12: phase12_checks,
        13: phase13_checks,
        14: phase14_checks,
        15: phase15_checks,
    }
    if g.phase not in checks:
        raise StepFailed(f"no PHASE_CHECKS defined for phase {g.phase}")
    return checks[g.phase](g)


def phase0_checks(g: Gate) -> str:
    ps = run([*COMPOSE, "ps", "--format", "json"]).stdout.strip()
    services = [json.loads(line) for line in ps.splitlines() if line.strip()]
    unhealthy = [s["Service"] for s in services if s.get("Health") not in ("healthy", "")]
    if unhealthy:
        raise StepFailed(f"unhealthy services: {unhealthy}")
    probe = in_tests(["python", "-c", HEALTH_PROBE])
    # Compose prints some container status lines first, so the probe's answer is the last line.
    answer = probe.stdout.strip().splitlines()[-1] if probe.stdout.strip() else ""
    if not answer.startswith("200") or not answer.endswith("form-action 'none'"):
        raise StepFailed(f"health via nginx: {answer}")
    return f"{len(services)} services healthy; https health 200 with headers"


AUDIT_CHAIN_CHECK = (
    "import os\n"
    "from sqlalchemy import create_engine, text\n"
    "e = create_engine(os.environ['MIGRATION_DATABASE_URL'])\n"
    "with e.connect() as c:\n"
    "    broken = c.execute(text('SELECT audit_verify_chain()')).scalar()\n"
    "    rows = c.execute(text('SELECT count(*) FROM audit_log')).scalar()\n"
    "print(f'rows={rows} broken={broken}')\n"
    "raise SystemExit(0 if broken is None and rows > 0 else 1)\n"
)


def phase1_checks(g: Gate) -> str:
    """Spec §17 Phase 1 gate checks."""
    phase0_checks(g)
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/security/test_registration_verification.py::test_full_registration_and_verification",
            "tests/security/test_admin_totp.py::test_admin_totp_success_and_wrong_code",
            "tests/security/test_login_sessions.py::test_login_rate_limit",
        ]
    )  # fmt: skip
    audit = in_tests(["python", "-c", AUDIT_CHAIN_CHECK]).stdout.strip().splitlines()[-1]
    return f"register+verify+login, admin TOTP, login 429 observed; audit chain intact ({audit})"


STILLS = FRONTEND / "src" / "assets" / "stills"


def stills_hash(files: list[str]) -> str:
    """Same hash as scripts/render-stills.mjs: sha256 over the scene files and tokens."""
    digest = hashlib.sha256()
    for name in files:
        digest.update((FRONTEND / name).read_bytes())
    return digest.hexdigest()


def phase2_checks(g: Gate) -> str:
    """Spec §17 Phase 2 gate checks."""
    p1 = phase1_checks(g)
    manifest = json.loads((STILLS / "stills-manifest.json").read_text(encoding="utf-8"))
    if stills_hash(manifest["hashed"]) != manifest["hash"]:
        raise StepFailed("stills are out of date with the scene or tokens (run `make stills`)")
    missing = [f for f in manifest["files"] if not (STILLS / f).exists()]
    if missing or not (FRONTEND / "public" / "social-preview.png").exists():
        raise StepFailed(f"missing stills: {missing or ['public/social-preview.png']}")
    skill = ROOT / ".claude" / "skills" / "devsync-ui" / "SKILL.md"
    if not skill.exists():
        raise StepFailed("devsync-ui skill missing (.claude/skills/devsync-ui/SKILL.md)")
    plan = (ROOT / "docs" / "plans" / "phase-02.md").read_text(encoding="utf-8")
    if "devsync-ui" not in plan:
        raise StepFailed("devsync-ui skill not listed in docs/plans/phase-02.md")
    check_no_dev_tools()
    return (
        f"{p1}; stills current ({len(manifest['files'])} files, "
        f"hash {manifest['hash'][:12]}); devsync-ui skill present and listed; no dev tools in dist"
    )


def phase3_checks(g: Gate) -> str:
    """Phase 3 checks (spec §17): a crafted polyglot upload is rejected, a signed URL expires
    and a tampered one is refused, and no API response contains a test answer."""
    p2 = phase2_checks(g)
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/security/test_profiles_files.py::test_dangerous_uploads_are_rejected",
            "tests/unit/test_uploads.py::test_appended_archive_is_rejected",
            "tests/unit/test_uploads.py::test_jpeg_polyglot_ending_in_an_end_marker_is_still_rejected",
            "tests/security/test_profiles_files.py::test_signed_url_expires_and_tampering_is_refused",
            "tests/unit/test_uploads.py::test_signed_url_expires",
            "tests/security/test_skill_tests.py::test_response_schemas_have_no_answer_fields",
            "tests/security/test_skill_tests.py::test_full_lifecycle_scores_and_adds_evidence",
            "tests/unit/test_question_bank_seed.py",
        ]
    )  # fmt: skip
    plan = (ROOT / "docs" / "plans" / "phase-03.md").read_text(encoding="utf-8")
    if "devsync-ui" not in plan:
        raise StepFailed("devsync-ui skill not listed in docs/plans/phase-03.md")
    return (
        f"{p2}; polyglot uploads rejected; signed URL expiry and tamper refused; "
        "answers absent from test responses; question bank seed valid"
    )


def phase4_checks(g: Gate) -> str:
    """Phase 4 checks (spec §17): the "Online ordering system" plan from §18.2 gives the
    documented CPM result (24 days, the critical path, 4 days of slack on Frontend), a
    dependency cycle is rejected, the publish guards hold, and drafts stay private in the
    database."""
    p3 = phase3_checks(g)
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_cpm.py::test_ordering_system_matches_spec_18_2",
            "tests/algorithms/test_cpm.py::test_cycle_is_detected_and_reported_in_order",
            "tests/security/test_projects.py::test_preview_matches_spec_18_2",
            "tests/security/test_projects.py::test_dependency_cycle_rejected",
            "tests/security/test_projects.py::test_publish_requires_payment_then_succeeds",
            "tests/security/test_projects.py::test_editing_after_publish_is_rejected",
            "tests/integration/test_rls_projects.py::test_draft_is_private_but_bidding_is_public",
        ]
    )  # fmt: skip
    if not (ROOT / "docs" / "plans" / "phase-04.md").exists():
        raise StepFailed("docs/plans/phase-04.md is missing")
    if not (ROOT / "docs" / "design" / "erd.svg").exists():
        raise StepFailed("docs/design/erd.svg is missing (run `make erd`)")
    return (
        f"{p3}; §18.2 CPM golden values verified; dependency cycle rejected; publish guards "
        "hold; draft projects private in the DB; ERD generated"
    )


def phase5_checks(g: Gate) -> str:
    """Phase 5 checks (spec §17): the stage-1 seed from §18.4 gives the documented eligible and
    ineligible counts for "Online ordering system" (10 eligible, Shakib TOO_SLOW, Lamia
    NO_SKILL_EVIDENCE), the Algorithm 1 boundaries and the newcomer rule hold, bids stay sealed
    between developers, and the bidding-deadline job behaves."""
    p4 = phase4_checks(g)
    # The seed checks the §18.4 counts itself and exits with an error if they are off.
    in_tests(["python", "scripts/seed_demo.py", "--stage", "1"])
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_filtering.py::test_equal_to_every_threshold_passes",
            "tests/algorithms/test_filtering.py::test_newcomer_no_skill_evidence",
            "tests/algorithms/test_filtering.py::test_relaxation_reported_and_finds_candidates",
            "tests/security/test_bids.py::test_bids_are_sealed_between_developers",
            "tests/integration/test_rls_bids.py::test_a_bid_is_sealed_from_other_developers",
            "tests/jobs/test_bidding_deadline.py::test_too_few_bids_stays_bidding_notifies_once",
        ]
    )  # fmt: skip
    if not (ROOT / "docs" / "plans" / "phase-05.md").exists():
        raise StepFailed("docs/plans/phase-05.md is missing")
    ra = role_assessment_checks()
    return (
        f"{p4}; §18.4 stage-1 seed reproduces 10 eligible + TOO_SLOW/NO_SKILL_EVIDENCE; "
        f"Algorithm 1 boundaries + newcomer rule; bids sealed; bidding-deadline job verified; {ra}"
    )


def phase6_checks(g: Gate) -> str:
    """Phase 6 checks (spec §17): docs/PAPER_ALIGNMENT.md lists Eq. 1–12 with an existing
    function, and a test name carries every equation id (scripts/check_paper_alignment.py); the
    stage-2 seed computes reputations from simulated histories that match the golden fixture and
    still give the documented 10 eligible bids (D93); and the named Phase 6 checks hold: E5
    (reputation tracks true ability, D96), replication switches every extension off, the log is
    append-only and the web role can't write reputation."""
    p5 = phase5_checks(g)
    run([sys.executable, str(ROOT / "backend" / "scripts" / "check_paper_alignment.py"), str(ROOT)])
    # The stage-1 seed above created the demo accounts; clear user data, then load stage 2 (it
    # asserts the golden values and the eligibility counts itself and exits non-zero if off).
    in_tests(["python", "scripts/demo_reset.py"])
    in_tests(["python", "scripts/seed_demo.py", "--stage", "2"])
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_simulator.py::test_E5_reputation_tracks_true_ability",
            "tests/algorithms/test_simulator.py::test_same_seed_gives_byte_identical_output",
            "tests/algorithms/test_reputation_snapshot.py::test_worked_example_two_projects",
            "tests/algorithms/test_reputation_snapshot.py::test_replication_switches_off_the_change_cap",
            "tests/algorithms/test_reputation_snapshot.py::test_replication_switches_off_newcomer_starting_values",
            "tests/algorithms/test_reputation_snapshot.py::test_replication_switches_off_skill_competency",
            "tests/integration/test_rls_reputation.py::test_reputation_log_is_append_only_even_for_system",
            "tests/integration/test_rls_reputation.py::test_web_role_cannot_write_reputation_even_claiming_system",
        ]
    )  # fmt: skip
    for doc in ("docs/plans/phase-06.md", "docs/PAPER_ALIGNMENT.md", "docs/SIMULATOR.md"):
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return (
        f"{p5}; Eq. 1–12 aligned with functions and tests; stage-2 seed matches the golden "
        "reputations and keeps 10 eligible; E5, replication, append-only log and SYSTEM-only "
        "writes verified"
    )


def phase7_checks(g: Gate) -> str:
    """Phase 7 checks (spec §17): Eq. 13–19 aligned; on the stage-2 seed (FORMING, D116) the
    ordering project forms the documented team with a newcomer, exact-verified and reproducible
    (tests/fixtures/formation_expected_team.json); the homepage's fairness figures are that real
    run's (D21, D113); E1 smoke: PSO optimal on ≥ 95 % of 20 small instances with mean gap ≤ 2 %
    (D112); and the named Phase 7 security checks hold."""
    p6 = phase6_checks(g)  # leaves the stage-2 seed loaded
    proc = in_tests(["python", "scripts/formation_check.py"])
    line = next((x for x in proc.stdout.splitlines() if x.startswith("homepage-example: ")), "")
    if not line:
        raise StepFailed("formation_check printed no homepage example")
    homepage = ROOT / "frontend" / "src" / "content" / "homepage-example.json"
    if not homepage.exists() or json.loads(homepage.read_text(encoding="utf-8")) != json.loads(
        line.removeprefix("homepage-example: ")
    ):
        raise StepFailed(
            "frontend/src/content/homepage-example.json is stale: rebuild it with "
            "formation_check.py --homepage (D113)"
        )
    in_tests(["python", "scripts/e1_bpso_vs_exact.py", "--instances", "20"])
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_fitness.py", "tests/algorithms/test_bpso.py",
            "tests/algorithms/test_explain.py",
            "tests/integration/test_rls_formation.py",
            "tests/security/test_formation_api.py", "tests/security/test_jobs_api.py",
        ]
    )  # fmt: skip
    for doc in ("docs/plans/phase-07.md", "docs/ALGORITHMS.md", "docs/PAPER_ALIGNMENT.md"):
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return (
        f"{p6}; seeded project forms the documented team (newcomer, optimal, reproducible); "
        "homepage figures from that run; E1 smoke ≥ 95 % optimal; formation RLS and API checks"
    )


def phase8_checks(g: Gate) -> str:
    """Phase 8 checks (spec §17): everything of Phase 7 (which leaves the stage-2 seed loaded);
    the seeded repair demo is TEAM_PENDING with one decline and a READY repair, and a scripted
    run → confirm → decline on the ordering project ranks at least one replacement on the same
    slot (scripts/repair_check.py, D128); the named Phase 8 security and RLS tests hold."""
    p7 = phase7_checks(g)
    proc = in_tests(["python", "scripts/repair_check.py"])
    line = next((x for x in proc.stdout.splitlines() if x.startswith("repair-check: ")), "")
    if not line:
        raise StepFailed("repair_check printed no result")
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_lead.py", "tests/algorithms/test_repair.py",
            "tests/integration/test_rls_team_lifecycle.py",
            "tests/security/test_team_api.py",
        ]
    )  # fmt: skip
    for doc in (
        "docs/plans/phase-08.md",
        "docs/ALGORITHMS.md",
        "docs/security-reviews/phase-08.md",
    ):
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return f"{p7}; {line.removeprefix('repair-check: ')}; lead, repair, team RLS and API checks"


def phase9_checks(g: Gate) -> str:
    """Phase 9 checks (spec §17): everything of Phase 8 (which chains 7 and 6, so the D116 team,
    the homepage figures and the Clinic repair stay guarded); the seeded "Inventory dashboard"
    shows the documented risks and impact (scripts/monitoring_check.py, D154); the named Phase 9
    security, RLS and engine tests hold."""
    p8 = phase8_checks(g)
    proc = in_tests(["python", "scripts/monitoring_check.py"])
    line = next((x for x in proc.stdout.splitlines() if x.startswith("monitoring-check: ")), "")
    if not line:
        raise StepFailed("monitoring_check printed no result")
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_risks.py", "tests/algorithms/test_positions.py",
            "tests/algorithms/test_forecast.py", "tests/algorithms/test_weeks.py",
            "tests/unit/test_activity_schemas.py",
            "tests/integration/test_rls_workspace.py",
            "tests/security/test_tasks_api.py", "tests/security/test_checkins_api.py",
            "tests/security/test_comments_api.py", "tests/security/test_monitoring_api.py",
        ]
    )  # fmt: skip
    for doc in (
        "docs/plans/phase-09.md",
        "docs/ALGORITHMS.md",
        "docs/security-reviews/phase-09.md",
    ):
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return f"{p8}; {line.removeprefix('monitoring-check: ')}; workspace RLS, API and engine checks"


def _ledger_check(where: str) -> str:
    """`scripts/ledger_check.py` (D190): every funded milestone reconciles, payouts and rewards
    match their entries, ledger.verify's six invariants hold, and something was actually paid."""
    proc = in_tests(["python", "scripts/ledger_check.py"])
    lines = proc.stdout.splitlines()
    if not any(x == "ledger_check: PASS" for x in lines):
        raise StepFailed(f"ledger_check failed on {where}:\n" + "\n".join(lines[-20:]))
    summary = next((x for x in lines if "funded milestones" in x), "ledger_check: ?")
    return summary.removeprefix("ledger_check: ")


def phase10_checks(g: Gate) -> str:
    """Phase 10 checks (spec §17): the ledger the tests and the E2E left reconciles (checked
    before anything reloads it); everything of Phase 9 (which chains 8, 7 and 6 and loads the
    stage-2 seed); the seeded Inventory money reconciles too (one agreed and one default split,
    a reward, D194/D204/D219, asserted by the seed itself); the named Phase 10 tests hold."""
    tested = _ledger_check("the test database")
    p9 = phase9_checks(g)
    seeded = _ledger_check("the stage-2 seed")
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_payment_policy.py", "tests/algorithms/test_splits.py",
            "tests/algorithms/test_decimal_money.py",
            "tests/integration/test_ledger_db.py", "tests/integration/test_ledger_service.py",
            "tests/integration/test_payouts_service.py",
            "tests/jobs/test_ledger_verify.py",
            "tests/unit/test_money_text.py", "tests/unit/test_money_labels.py",
            "tests/security/test_wallet_api.py", "tests/security/test_funding_api.py",
            "tests/security/test_submissions_api.py", "tests/security/test_splits_api.py",
            "tests/security/test_auto_approval.py", "tests/security/test_money_flags.py",
            "tests/security/test_money_notifications.py", "tests/security/test_earnings_api.py",
            "tests/security/test_money_monitoring.py",
        ]
    )  # fmt: skip
    for doc in (
        "docs/plans/phase-10.md",
        "docs/PAPER_ALIGNMENT.md",
        "docs/security-reviews/phase-10.md",
    ):
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return f"{p9}; tests' ledger: {tested}; seeded ledger: {seeded}; money tests"


def _reputation_check(where: str, *, rerun: bool) -> str:
    """`scripts/reputation_check.py` (D237): every PLATFORM record rebuilt from the database and
    every snapshot recomputed by the pure engine equal what is stored; with `rerun`, a second
    `reputation.update_project` adds no log row. Fails when there is no PLATFORM row at all."""
    cmd = ["python", "scripts/reputation_check.py", *(["--rerun"] if rerun else [])]
    proc = in_tests(cmd)  # a non-zero exit is a StepFailed with the output's last lines
    lines = [x for x in proc.stdout.splitlines() if x.strip()]
    line = next((x for x in lines if x.startswith("reputation-check:")), "")
    if "PASS" not in line:
        raise StepFailed(f"reputation check failed on {where}:\n" + "\n".join(lines[-20:]))
    return line.removeprefix("reputation-check: ")


def phase11_checks(g: Gate) -> str:
    """Phase 11 checks (spec §17: "E4 smoke and the reputation consistency script pass"). The
    E2E's completed project is checked first, before anything reloads the database (phase 10's
    checks chain to phase 6's, which resets it, D222); then everything of Phase 10; the E4 smoke;
    the seeded stage 2's PLATFORM history; the named Phase 11 tests; the required documents."""
    tested = _reputation_check("the test database (the E2E's project)", rerun=True)
    p10 = phase10_checks(g)
    smoke = in_tests(["python", "scripts/e4_smoke.py"])
    smoke_lines = smoke.stdout.splitlines()
    if "e4-smoke: PASS" not in smoke_lines:
        raise StepFailed("E4 smoke failed:\n" + "\n".join(smoke_lines[-20:]))
    ratio = next((x for x in smoke_lines if "gain with defences on" in x), "e4-smoke: ?")
    seeded = _reputation_check("the stage-2 seed", rerun=True)
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_communication.py", "tests/algorithms/test_review_rules.py",
            "tests/algorithms/test_integrity.py", "tests/algorithms/test_simulator_attacks.py",
            "tests/unit/test_review_labels.py", "tests/unit/test_post_mortem_delays.py",
            "tests/unit/test_netutil.py",
            "tests/integration/test_reviews_db.py", "tests/jobs/test_phase11_jobs.py",
            "tests/security/test_reviews_api.py", "tests/security/test_reputation_update_api.py",
            "tests/security/test_contests_api.py", "tests/security/test_post_mortem_api.py",
            "tests/security/test_integrity_flags.py",
        ]
    )  # fmt: skip
    for doc in (
        "docs/plans/phase-11.md",
        "docs/PAPER_ALIGNMENT.md",
        "docs/security-reviews/phase-11.md",
    ):
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return (f"{p10}; E2E reputation: {tested}; {ratio.removeprefix('e4-smoke: ')}; "
            f"seeded reputation: {seeded}; review tests")  # fmt: skip


def _phase12_check(flag: str, where: str) -> str:
    """`scripts/phase12_check.py` (D287): the audit chain verifies; `--tested` also needs a
    dispute decision, `--seeded` the stage-2 seed's split dispute in EVIDENCE."""
    proc = in_tests(["python", "scripts/phase12_check.py", flag])
    line = next((x for x in proc.stdout.splitlines() if x.startswith("phase12-check:")), "")
    if "PASS" not in line:
        raise StepFailed(f"phase 12 check failed on {where}: {line or proc.stdout[-500:]}")
    return line.removeprefix("phase12-check: PASS ")


def phase12_checks(g: Gate) -> str:
    """Phase 12 checks (spec §17 Phase 12, D287): first what the tests and the E2E left (the
    audit chain after real dispute decisions, the ledger with DISPUTE_PARTIAL postings, the
    reputation records), before anything reloads the database; then everything of Phase 11
    (which chains back to Phase 6 and loads the stage-2 seed); the seed's split dispute; the
    named Phase 12 tests; the required documents."""
    audit = _phase12_check("--tested", "the test database")
    money = _ledger_check("the test database (disputes decided)")
    # rerun: the tests and the E2E confirm flags and decide contests, whose recalculation is a
    # queued job, and the test stack runs no worker; the first pass does that job (D307 item 12).
    reputation = _reputation_check("the test database", rerun=True)
    p11 = phase11_checks(g)
    seeded = _phase12_check("--seeded", "the stage-2 seed")
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/unit/test_dispute_rules.py", "tests/unit/test_gini.py", "tests/unit/test_e3.py",
            "tests/unit/test_dhaka_days.py",
            "tests/integration/test_disputes_db.py", "tests/integration/test_dispute_workflow.py",
            "tests/security/test_disputes_api.py", "tests/security/test_dispute_test_routes.py",
            "tests/security/test_admin_flags_api.py", "tests/security/test_self_dealing.py",
            "tests/security/test_flag_test_route.py", "tests/security/test_admin_users_api.py",
            "tests/security/test_last_admin.py", "tests/security/test_project_cancel_api.py",
            "tests/security/test_admin_dashboard_api.py", "tests/security/test_admin_alerts_api.py",
            "tests/security/test_alert_sources.py", "tests/security/test_admin_settings_api.py",
            "tests/security/test_admin_audit_api.py", "tests/security/test_admin_money_api.py",
            "tests/security/test_me_data_api.py", "tests/security/test_admin_analytics_api.py",
            "tests/security/test_admin_content_api.py",
        ]
    )  # fmt: skip
    for doc in (
        "docs/plans/phase-12.md",
        "docs/security-reviews/phase-12.md",
        "docs/API.md",
    ):
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return (f"{p11}; E2E: {audit}, ledger {money}, reputation {reputation}; "
            f"seed: {seeded}; Phase 12 tests")  # fmt: skip


def _real_judge0() -> str:
    """The real Judge0 (profile `sandbox`): it contains hostile programs, and every seeded
    reference solution passes its tests. It fails, never skips: a host where Judge0 can't run
    (cgroup v2, docs/TESTING.md) can't pass Phase 13's gate."""
    run([sys.executable, "backend/scripts/gen_env.py"])  # adds missing Judge0 secrets only (D336)
    judge0 = ["judge0-db", "judge0-redis", "judge0", "judge0-workers"]
    sandbox = [*COMPOSE, "--profile", "sandbox"]
    run([*sandbox, "up", "-d", "--wait", *judge0], timeout=1800)
    try:
        proc = in_tests(["python", "scripts/judge0_isolation_check.py",
                         "--url", "http://judge0:2358"])  # fmt: skip
        line = next((x for x in proc.stdout.splitlines() if "judge0-isolation: PASS" in x), "")
        if not line:
            raise StepFailed(f"Judge0 isolation check failed:\n{proc.stdout[-1500:]}")
        in_tests(["env", "JUDGE0_REQUIRED=1", "pytest", "-q", "-p", "no:cacheprovider",
                  "-m", "sandbox", "tests/sandbox"])  # fmt: skip
    finally:
        run([*sandbox, "rm", "-sf", *judge0], check=False)
    return line.removeprefix("judge0-isolation: ")


def phase13_checks(g: Gate) -> str:
    """Phase 13 checks (spec §17 Phase 13, D330): everything of Phase 12 first (it reads what the
    tests and the E2E left, then loads the stage-2 seed), the real Judge0, the named Phase 13
    tests, the required documents."""
    p12 = phase12_checks(g)
    judge0 = _real_judge0()
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_splits.py", "tests/unit/test_code_similarity.py",
            "tests/unit/test_coding_rules.py", "tests/unit/test_judge0_fake.py",
            "tests/unit/test_judge0_client.py", "tests/unit/test_github_rules.py",
            "tests/unit/test_github_client.py", "tests/unit/test_webhooks.py",
            "tests/unit/test_email_hardening.py", "tests/unit/test_export_fields.py",
            "tests/unit/test_seed_stage2.py",
            "tests/integration/test_rls_coding.py", "tests/integration/test_circuit_breaker.py",
            "tests/integration/test_github_evidence.py",
            "tests/security/test_coding_api.py", "tests/security/test_coding_sessions_api.py",
            "tests/security/test_coding_integrity_api.py", "tests/security/test_github_api.py",
            "tests/security/test_admin_challenges_api.py", "tests/jobs/test_email_jobs.py",
            "tests/jobs/test_phase13_jobs.py",
        ]
    )  # fmt: skip
    for doc in (
        "docs/plans/phase-13.md",
        "docs/security-reviews/phase-13.md",
        "docs/TESTING.md",
    ):
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return f"{p12}; {judge0}; Phase 13 tests"


def _phase14_check(flag: str, where: str) -> str:
    """`scripts/phase14_check.py` (D445): sealed records, audited admin writes, anonymous reports,
    public policy pages, one version in effect; `--seeded` adds acceptances, agreements, client
    counts and a case in each stage."""
    proc = in_tests(["python", "scripts/phase14_check.py", flag])
    line = next((x for x in proc.stdout.splitlines() if x.startswith("phase14-check:")), "")
    if "PASS" not in line:
        raise StepFailed(f"phase 14 check failed on {where}: {line or proc.stdout[-500:]}")
    return line.removeprefix("phase14-check: PASS ")


def phase14_checks(g: Gate) -> str:
    """Phase 14 checks (spec §17 Phase 14, §25.16, D395, D445): first what the tests and the E2E
    left (decisions and appeals sealed, admin writes audited, no reporter exposed), before anything
    reloads the database; then everything of Phase 13 (which loads the stage-2 seed); then the
    stage-3 seed with its own checks and its money; the named tests; the documents."""
    tested = _phase14_check("--tested", "the test database")
    p13 = phase13_checks(g)
    in_tests(["python", "scripts/demo_reset.py"])
    in_tests(["python", "scripts/seed_demo.py", "--stage", "3"])
    seeded = _phase14_check("--seeded", "the stage-3 seed")
    money = _ledger_check("the stage-3 seed")
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/unit/test_workdays.py", "tests/unit/test_canonical.py",
            "tests/unit/test_policy_texts.py", "tests/unit/test_fair_work_labels.py",
            "tests/integration/test_rls_fair_work.py", "tests/integration/test_phase14_check.py",
        ]
    )  # fmt: skip
    for doc in (
        "docs/plans/phase-14.md",
        "docs/security-reviews/phase-14.md",
        "docs/POLICY.md",
        "docs/policy/rights-policy-v1.json",
        "docs/policy/terms-of-use-v1.json",
        "docs/policy/privacy-notice-v1.json",
    ):
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return (f"{p13}; E2E: {tested}; stage 3: {seeded}, ledger {money}; "
            "Phase 14 tests")  # fmt: skip


# Each from the smoke runs on Sara's laptop plus the full profile's fixed lengths, × 1.5 (D498):
# load ≈ 3,600 s (mixed 600, spike ≈ 200, soak 1,800, limits ≈ 80, full seed and quiet waits),
# chaos ≈ 3,700 s (11 scenarios with 90 s windows, money up to 420 s, mail up to 600 s).
LOAD_FULL_TIMEOUT = 5400
CHAOS_FULL_TIMEOUT = 5400
PHASE15_DOCS = ("docs/plans/phase-15.md", "docs/security-reviews/phase-15.md", "docs/SECURITY.md")


def _newest_report(kind: str, since: float) -> Path:
    """The report a run in this step wrote (`runs/<kind>/<UTC>/report.md`), never an older one."""
    reports = [r for r in (ROOT / "runs" / kind).glob("*/report.md") if r.stat().st_mtime >= since]
    if not reports:
        raise StepFailed(f"no runs/{kind}/*/report.md was written by this gate run")
    return max(reports, key=lambda r: r.stat().st_mtime)


def phase15_checks(g: Gate) -> str:
    """Phase 15 checks (spec §17 Phase 15, D464): Phase 14's (they need the test database the tests
    and the E2E left); then the test stack stops, Judge0's sandbox included, to free memory
    (nothing after this needs it); then the full load run and the full chaos run, each on its own
    fresh load stack that it seeds, checks (counts against k6, ledger, audit chain, one team per
    project) and removes in a `finally`; then the documents."""
    p14 = phase14_checks(g)
    run([*COMPOSE, "--profile", "sandbox", "--profile", "tools", "down"], timeout=600)
    since = time.time()
    try:
        run([sys.executable, "backend/scripts/load_run.py", "--profile", "full"],
            timeout=LOAD_FULL_TIMEOUT)  # fmt: skip
        load = _newest_report("load", since)
        run([sys.executable, "backend/scripts/chaos.py", "--profile", "full", "--scenario", "all"],
            timeout=CHAOS_FULL_TIMEOUT)  # fmt: skip
        chaos = _newest_report("chaos", since)
    finally:  # a timeout kills the script before its own `finally`
        run(["make", "load-stack-down"], timeout=600, check=False)
    for doc in PHASE15_DOCS:
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    if "\n## OWASP Top 10 checklist" not in (ROOT / "docs/SECURITY.md").read_text(encoding="utf-8"):
        raise StepFailed("docs/SECURITY.md has no OWASP Top 10 checklist")
    return (
        f"{p14}; load (full) PASS, {load.parent.relative_to(ROOT)}; "
        f"chaos (full) PASS, {chaos.parent.relative_to(ROOT)}"
    )


def role_assessment_checks() -> str:
    """Role assessment checks (ROLE_ASSESSMENT_BUILD_SPEC.md §20): the question bank seed matches
    its YAML files and is valid, every code question's check runs and passes, the SQL and Python
    scoring give the same results on the shared vectors, and answers never leave the API."""
    in_tests(["python", "scripts/build_question_bank.py", "--check"])
    run(["make", "question-checks"], cwd=ROOT, timeout=1200)
    in_tests(
        [
            "pytest", "-q", "-p", "no:cacheprovider",
            "tests/algorithms/test_assessment_scoring.py",
            "tests/integration/test_role_assessment_db.py",
        ]
    )  # fmt: skip
    for doc in ("docs/plans/role-assessment.md", "docs/ROLE_ASSESSMENT.md",
                "docs/question-review/verification-report.md"):  # fmt: skip
        if not (ROOT / doc).exists():
            raise StepFailed(f"{doc} is missing")
    return "question bank valid; code questions execution-checked; SQL/Python scoring parity"


def refresh_testing_doc() -> str:
    """Rewrite the module → tests → coverage table of docs/TESTING.md (spec §16.1)."""
    proc = run(
        [sys.executable, "backend/scripts/check_module_tests.py", "--write-doc", str(ROOT)],
        check=False,
    )
    for line in (proc.stdout or "").splitlines():
        if "docs/TESTING.md" in line:
            return line.strip()
    return "docs/TESTING.md not refreshed"


def step_regression_guard(g: Gate) -> str:
    baseline_file = RUNS / "baseline.json"
    current = dict(g.counts)
    if not baseline_file.exists():
        return f"baseline created on PASS: {current}"
    baseline = json.loads(baseline_file.read_text(encoding="utf-8"))
    dropped = {
        k: (baseline[k], current.get(k, 0)) for k in baseline if current.get(k, 0) < baseline[k]
    }
    if dropped:
        raise StepFailed(
            f"test counts dropped (baseline → now): {dropped}; needs a DECISIONS.md entry"
        )
    # This run's coverage report is on disk by now, so the table in the docs gets today's numbers.
    doc = refresh_testing_doc()
    return f"no tests removed: {current} (baseline {baseline}); {doc}"


STEPS: list[tuple[str, str, Callable[[Gate], str]]] = [
    ("environment", "Environment", step_environment),
    ("build", "Build", step_build),
    ("lint", "Format & lint", step_lint),
    ("types", "Types", step_types),
    ("static-security", "Static security", step_static_security),
    ("forbidden", "Forbidden patterns / layers / RLS / review", step_structure),
    ("deps", "Dependency audit", step_dependency_audit),
    ("migrations", "Migrations", step_migrations),
    ("backend-tests", "Backend tests", step_backend_tests),
    ("security-suite", "Security suite", step_security_suite),
    ("api-contract", "API contract", step_api_contract),
    ("frontend-tests", "Frontend tests", step_frontend_tests),
    ("e2e", "E2E", step_e2e),
    ("a11y", "Accessibility", step_a11y),
    ("visual", "Visual regression", step_visual),
    ("perf", "Performance", step_performance),
    ("dast", "DAST", step_dast),
    ("phase-checks", "Phase-specific checks", step_phase_checks),
    ("regression", "Regression guard", step_regression_guard),
]


def print_table(results: list[StepResult]) -> None:
    print("\n step | status | time    | name                                       | notes")
    print("------+--------+---------+--------------------------------------------+------")
    for r in results:
        note = r.notes.splitlines()[0] if r.notes else ""
        print(f" {r.number:>4} | {r.status:<6} | {r.seconds:>6.1f}s | {r.name:<42} | {note}")


def write_report(g: Gate, passed: bool, failed_step: int | None) -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    report = {
        "phase": g.phase,
        "result": "PASS" if passed else "FAIL",
        "failed_step": failed_step,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "offline": g.offline,
        "counts": g.counts,
        "steps": [asdict(r) for r in g.results],
    }
    (RUNS / f"phase-{g.phase}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    progress = ROOT / "PROGRESS.md"
    if progress.exists() and not g.only:
        line = (
            f"| {report['finished_at']} | phase {g.phase} | {report['result']}"
            f"{f' (step {failed_step})' if failed_step else ''} | "
            f"backend {g.counts.get('backend_tests', '-')} / "
            f"frontend {g.counts.get('frontend_tests', '-')} tests |\n"
        )
        text = progress.read_text(encoding="utf-8")
        marker = "<!-- gate-log -->\n"
        if marker in text:
            text = text.replace(marker, marker + line, 1)
            progress.write_text(text, encoding="utf-8")
    if passed and not g.only:
        (ROOT / ".phase").write_text(f"{g.phase}\n", encoding="utf-8")
        baseline = RUNS / "baseline.json"
        old = json.loads(baseline.read_text(encoding="utf-8")) if baseline.exists() else {}
        merged = {k: max(old.get(k, 0), v) for k, v in {**old, **g.counts}.items()}
        baseline.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--phase", type=int, required=True)
    parser.add_argument("--keep-going", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--only", default="", help="comma-separated step keys")
    args = parser.parse_args(argv[1:])
    g = Gate(
        phase=args.phase,
        offline=args.offline,
        keep_going=args.keep_going,
        only={s for s in args.only.split(",") if s},
    )
    RUNS.mkdir(parents=True, exist_ok=True)
    failed_step: int | None = None
    for number, (key, name, fn) in enumerate(STEPS, start=1):
        if g.only and key not in g.only:
            continue
        start = time.monotonic()
        print(f"\n=== step {number}: {name} ===", flush=True)
        try:
            notes = fn(g)
            result = StepResult(number, name, "PASS", time.monotonic() - start, notes)
        except NotApplicable as exc:
            result = StepResult(number, name, "N/A", time.monotonic() - start, str(exc))
        except (StepFailed, subprocess.TimeoutExpired, OSError, KeyError, ValueError) as exc:
            result = StepResult(number, name, "FAIL", time.monotonic() - start, str(exc))
            print(str(exc))
            failed_step = failed_step or number
        g.results.append(result)
        first_note = result.notes.splitlines()[0] if result.notes else ""
        print(f"--> {result.status} ({result.seconds:.1f}s) {first_note}")
        if result.status == "FAIL" and not g.keep_going:
            break
    passed = failed_step is None
    g.results.append(
        StepResult(
            20, "Report", "PASS" if passed else "FAIL", 0.0, f"runs/gates/phase-{g.phase}.json"
        )
    )
    write_report(g, passed, failed_step)
    print_table(g.results)
    verdict = (
        f"PHASE {g.phase} GATE: PASS"
        if passed
        else f"PHASE {g.phase} GATE: FAIL (step {failed_step})"
    )
    if g.only:
        verdict += f"  [partial run: {','.join(sorted(g.only))}]"
    print(f"\n{verdict}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
