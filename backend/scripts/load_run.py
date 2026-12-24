"""`make load`: one load run on a fresh load stack (spec §16.8; D450, D460, D475, D484, D489).

    python3 backend/scripts/load_run.py --profile smoke|full --scenario all|mixed,spike,soak,limits

Steps: a fresh `devsync-load` stack (`make load-stack-up`), the load seed, then per scenario:
new sessions → k6's network namespace with 400 source addresses → SSE holders (mixed, soak) →
k6 with the scenario's thresholds → the database's counts against k6's passed checks → the
ledger, audit-chain and one-team check. `docker stats` is sampled every 30 s and the API's and
workers' metrics are read before and after. Everything goes to `runs/load/<UTC>/` (machine,
commit, summaries, `report.md`); session files are 0600 and deleted after each scenario. The stack
and its volumes are removed at the end, also after a failure (`--keep` leaves it up).

Host only, standard library only. Exit 0 only if every scenario and every check passed. A smoke
run or a run on a laptop other than the gate's is labelled as such in the report.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "devsync-load"
COMPOSE = [
    "docker", "compose", "-p", PROJECT, "-f", "docker-compose.yml",
    "-f", "docker-compose.prod.yml", "-f", "docker-compose.load.yml",
]  # fmt: skip
COMPOSE_ENV = {"DEVSYNC_DB_NAME": "devsync_load"}
K6_IMAGE = "grafana/k6@sha256:d41bb79cd8de5a7ad619b53570e3712633e8bff0937010a5c6c57a4747e7a276"
BACKEND_IMAGE = "devsync/backend:local"
NETNS = "devsync-load-k6net"
EDGE = f"{PROJECT}_edge"
APP = f"{PROJECT}_app"
K6_ADDRESS = "172.28.0.3"
# 400 source addresses in load_edge 172.28.0.0/22 (D476, D489): k6 uses them all, the SSE
# holders the last 100.
ADDRESSES = [f"172.28.{a}.{b}" for a in (1, 2) for b in range(1, 255)][:400]
K6_IPS = f"{ADDRESSES[0]}-{ADDRESSES[-1]}"
SSE_IPS = f"{ADDRESSES[300]}-{ADDRESSES[-1]}"
SCENARIOS = ("mixed", "spike", "soak", "limits")
# Seconds each scenario runs (k6 holds the exact stages); the SSE holders stay this long.
SECONDS = {
    "full": {"mixed": 600, "spike": 190, "soak": 1800, "limits": 120},
    "smoke": {"mixed": 60, "spike": 190, "soak": 120, "limits": 60},
}
SSE_GROUP = {"mixed": "mixed", "soak": "soak"}
SSE_COUNT = {"full": 100, "smoke": 20}
# Database rows a scenario writes, against the k6 check that counts each success.
COUNTED = {
    "bids": "bid placed",
    "comments": "comment saved",
    "task_moves": "task moved to the asked column",
    "formation_runs": "formation run accepted",
}
SOAK_MEMORY_GROWTH_MB = 100.0
STATS_EVERY = 30.0
# Before each scenario the stack must be quiet (D489): no queued jobs and every worker under this
# CPU share, twice in a row. The seed and each scenario leave background work (monitoring,
# notifications, email) that would otherwise run during the next measurement.
QUIET_CPU_PERCENT = 25.0
QUIET_TIMEOUT = 900.0
QUIET_EVERY = 10.0
_UNITS = {"b": 1 / 2**20, "kib": 1 / 1024, "kb": 1 / 1024, "mib": 1.0, "mb": 1.0,
          "gib": 1024.0, "gb": 1024.0}  # fmt: skip


# --------------------------------------------------------------------------- pure helpers


def scenario_list(spec: str) -> list[str]:
    """`all` or a comma list → scenarios in the order they run; unknown names refused."""
    if spec == "all":
        return list(SCENARIOS)
    names = [s.strip() for s in spec.split(",") if s.strip()]
    unknown = sorted(set(names) - set(SCENARIOS))
    if unknown or not names:
        raise ValueError(f"unknown scenario: {', '.join(unknown) or '(none)'}")
    return [s for s in SCENARIOS if s in names]


def mebibytes(text: str) -> float:
    """`374.2MiB` (docker stats) → 374.2; `1.1GiB` → 1126.4; unknown units refused."""
    m = re.fullmatch(r"\s*([0-9.]+)\s*([A-Za-z]+)\s*", text)
    if not m or m.group(2).lower() not in _UNITS:
        raise ValueError(f"not a memory size: {text!r}")
    return float(m.group(1)) * _UNITS[m.group(2).lower()]


def memory_growth(samples: list[dict[str, Any]], skip_seconds: float = 60.0) -> dict[str, float]:
    """Per container: last memory sample minus the first one after warm-up (MiB)."""
    by_name: dict[str, list[tuple[float, float]]] = {}
    for s in samples:
        by_name.setdefault(s["name"], []).append((s["t"], s["mem_mib"]))
    growth: dict[str, float] = {}
    for name, points in by_name.items():
        points.sort()
        start = points[0][0]
        warm = [p for p in points if p[0] - start >= skip_seconds] or points
        growth[name] = round(warm[-1][1] - warm[0][1], 1)
    return growth


def check_passes(summary: dict[str, Any]) -> dict[str, int]:
    """k6 summary-export → passes per check name (all groups)."""
    out: dict[str, int] = {}

    def walk(group: dict[str, Any]) -> None:
        checks = group.get("checks", {})
        for c in checks.values() if isinstance(checks, dict) else checks:
            out[c["name"]] = out.get(c["name"], 0) + int(c.get("passes", 0))
        groups = group.get("groups", {})
        for g in groups.values() if isinstance(groups, dict) else groups:
            walk(g)

    walk(summary.get("root_group", {}))
    return out


def crossed_thresholds(summary: dict[str, Any]) -> list[str]:
    """Thresholds k6 marked as crossed (`true` in summary-export)."""
    return sorted(
        f"{metric}: {name}"
        for metric, values in summary.get("metrics", {}).items()
        for name, crossed in (values.get("thresholds") or {}).items()
        if crossed
    )


def count_mismatches(db: dict[str, int], passes: dict[str, int]) -> list[str]:
    """Rows written must equal the successes k6 saw, for every counted kind."""
    return [
        f"{kind}: database {db.get(kind, 0)} ≠ k6 {passes.get(check, 0)}"
        for kind, check in COUNTED.items()
        if db.get(kind, 0) != passes.get(check, 0)
    ]


def pending_jobs(metrics: dict[str, Any]) -> float:
    """Jobs waiting in the high, default and low queues (the failed registry doesn't count)."""
    return sum(
        float(value)
        for key, value in metrics.get("series", {}).items()
        if key.startswith("devsync_queue_depth{") and 'queue="failed"' not in key
    )


def cpu_percent(text: str) -> float:
    """`12.5%` (docker stats) → 12.5; `--` (a container that just stopped) → 0."""
    value = text.strip().rstrip("%")
    return 0.0 if value in {"", "--"} else float(value)


def distinct_clients(nginx_log: str) -> int:
    """Distinct load-network client addresses in Nginx's access log lines."""
    return len(set(re.findall(r"\b172\.28\.[12]\.\d{1,3}\b", nginx_log)))


# --------------------------------------------------------------------------- docker


def _run(
    cmd: Sequence[str],
    *,
    check: bool = True,
    timeout: float | None = None,
    env: dict[str, str] | None = None,
    capture: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(cmd), cwd=ROOT, check=check, timeout=timeout, text=True,
        capture_output=capture, env={**os.environ, **(env or {})},
    )  # fmt: skip


def _ids() -> str:
    return f"{os.getuid()}:{os.getgid()}"


def seed_load(
    args: Sequence[str], run_dir: Path, timeout: float
) -> subprocess.CompletedProcess[str]:
    return _run(
        [*COMPOSE, "run", "--rm", "--no-deps", "-T", "--user", _ids(),
         "-v", f"{ROOT / 'backend'}:/app:ro", "-v", f"{run_dir}:/out",
         "worker", "python", "scripts/seed_load.py", *args],
        env=COMPOSE_ENV, timeout=timeout, check=False,
    )  # fmt: skip


def containers() -> list[dict[str, Any]]:
    ids = _run(["docker", "ps", "-aq", "--filter",
                f"label=com.docker.compose.project={PROJECT}"]).stdout.split()  # fmt: skip
    if not ids:
        return []
    fmt = "{{json .Name}} {{.RestartCount}} {{.State.OOMKilled}} {{json .State.Status}}"
    rows = []
    for line in _run(["docker", "inspect", "-f", fmt, *ids]).stdout.splitlines():
        name, restarts, oom, status = line.split(" ", 3)
        rows.append({"name": json.loads(name).lstrip("/"), "restarts": int(restarts),
                     "oom_killed": oom == "true", "status": json.loads(status)})  # fmt: skip
    return rows


@contextlib.contextmanager
def address_namespace() -> Iterator[None]:
    """k6's network namespace: root with NET_ADMIN only, adds the 400 addresses, then sleeps."""
    _run(["docker", "rm", "-f", NETNS], check=False)
    script = (
        "set -e; for a in " + " ".join(ADDRESSES) + "; do ip addr add $a/22 dev eth0; done; "
        "echo ready; exec sleep 86400"
    )
    _run(["docker", "run", "-d", "--rm", "--name", NETNS, "--network", EDGE, "--ip", K6_ADDRESS,
          "--user", "0", "--cap-drop", "ALL", "--cap-add", "NET_ADMIN",
          "--security-opt", "no-new-privileges:true", "--read-only", "--memory", "64m",
          "--entrypoint", "sh", K6_IMAGE, "-c", script])  # fmt: skip
    try:
        for _ in range(60):
            if "ready" in _run(["docker", "logs", NETNS], check=False).stdout:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("the k6 address namespace didn't come up")
        yield
    finally:
        _run(["docker", "rm", "-f", NETNS], check=False)


def start_sse_holders(scenario: str, profile: str, run_dir: Path) -> str | None:
    group = SSE_GROUP.get(scenario)
    if group is None:
        return None
    name = f"devsync-load-sse-{scenario}"
    _run(["docker", "rm", "-f", name], check=False)
    _run(["docker", "run", "-d", "--name", name, "--network", f"container:{NETNS}",
          "--user", _ids(), "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
          "--read-only", "--memory", "256m",
          "-v", f"{ROOT / 'infra/k6'}:/scripts:ro", "-v", f"{run_dir}:/out",
          "--entrypoint", "python", BACKEND_IMAGE, "/scripts/sse_holders.py",
          "--sessions", f"/out/sessions-{scenario}.json", "--group", group,
          "--count", str(SSE_COUNT[profile]), "--seconds", str(SECONDS[profile][scenario]),
          "--ips", SSE_IPS, "--out", f"/out/sse-{scenario}.json"])  # fmt: skip
    return name


def finish_sse_holders(name: str | None, timeout: float) -> dict[str, Any] | None:
    if name is None:
        return None
    try:
        _run(["docker", "wait", name], timeout=timeout, check=False)
        log = _run(["docker", "logs", name], check=False)
        line = [x for x in (log.stdout + log.stderr).splitlines() if x.startswith("sse_holders:")]
        return (
            json.loads(line[-1].split(":", 1)[1]) if line else {"ok": False, "error": "no report"}
        )
    finally:
        _run(["docker", "rm", "-f", name], check=False)


def raw_output(scenario: str) -> list[str]:
    """`LOAD_RAW=1`: also every request as gzipped JSON lines, for a timeline (large files)."""
    if os.environ.get("LOAD_RAW") != "1":
        return []
    return ["--out", f"json=/out/raw-{scenario}.json.gz"]


def run_k6(scenario: str, profile: str, run_dir: Path, timeout: float) -> int:
    with (run_dir / f"k6-{scenario}.log").open("w", encoding="utf-8") as log:
        proc = subprocess.run(
            ["docker", "run", "--rm", "--name", f"devsync-load-k6-{scenario}",
             "--network", f"container:{NETNS}", "--user", _ids(), "--cap-drop", "ALL",
             "--security-opt", "no-new-privileges:true", "--memory", "1g",
             "-v", f"{ROOT / 'infra/k6'}:/scripts:ro", "-v", f"{run_dir}:/out",
             "-e", f"SESSIONS=/out/sessions-{scenario}.json", "-e", f"PROFILE={profile}",
             K6_IMAGE, "run", "--quiet", *raw_output(scenario), "--local-ips", K6_IPS,
             "--summary-export", f"/out/summary-{scenario}.json", f"/scripts/{scenario}.js"],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=timeout, check=False,
        )  # fmt: skip
    return proc.returncode


class StatsSampler(threading.Thread):
    """`docker stats` of the load stack and k6 every 30 s, into a JSON-lines file."""

    def __init__(self, path: Path) -> None:
        super().__init__(daemon=True)
        self.path = path
        self.samples: list[dict[str, Any]] = []
        self._stop = threading.Event()
        self.started = time.monotonic()

    def run(self) -> None:
        while not self._stop.is_set():
            out = _run(["docker", "stats", "--no-stream", "--format", "{{json .}}"],
                       check=False, timeout=60)  # fmt: skip
            t = round(time.monotonic() - self.started, 1)
            with self.path.open("a", encoding="utf-8") as fh:
                for line in out.stdout.splitlines():
                    row = json.loads(line)
                    if not row.get("Name", "").startswith("devsync-load"):
                        continue
                    sample = {"t": t, "name": row["Name"], "cpu": row.get("CPUPerc"),
                              "mem_mib": mebibytes(row["MemUsage"].split("/")[0])}  # fmt: skip
                    self.samples.append(sample)
                    fh.write(json.dumps(sample) + "\n")
            self._stop.wait(STATS_EVERY)

    def stop(self) -> None:
        self._stop.set()
        if self.is_alive():
            self.join(90)


def metrics_snapshot(run_dir: Path, label: str) -> dict[str, Any]:
    proc = _run(
        ["docker", "run", "--rm", "--network", APP, "--user", _ids(), "--cap-drop", "ALL",
         "--read-only", "-v", f"{ROOT / 'backend'}:/app:ro", "-v", f"{run_dir}:/out",
         "--entrypoint", "python", BACKEND_IMAGE, "scripts/metrics_report.py",
         "--out", f"/out/metrics-{label}.json"],
        check=False, timeout=120,
    )  # fmt: skip
    if proc.returncode != 0:
        return {"error": (proc.stderr or proc.stdout)[-300:]}
    data: dict[str, Any] = json.loads((run_dir / f"metrics-{label}.json").read_text("utf-8"))
    return data


QUIET_SERVICES = ("worker", "postgres")


def worker_cpu() -> dict[str, float]:
    """CPU share of every worker and of Postgres (autovacuum and autoanalyze run there)."""
    out = _run(["docker", "stats", "--no-stream", "--format", "{{json .}}"],
               check=False, timeout=120)  # fmt: skip
    rows = [json.loads(line) for line in out.stdout.splitlines() if line.strip()]
    return {
        r["Name"]: cpu_percent(r.get("CPUPerc", ""))
        for r in rows
        if any(r.get("Name", "").startswith(f"{PROJECT}-{svc}-") for svc in QUIET_SERVICES)
    }


def analyze() -> bool:
    """Statistics for every table after the bulk seed, as the owner (D489): without them the
    first queries plan blind until autoanalyze runs, which would be measured as the app."""
    proc = _run(
        [*COMPOSE, "exec", "-T", "postgres", "psql", "-v", "ON_ERROR_STOP=1", "-q",
         "-U", "postgres", "-d", "devsync_load", "-c", "ANALYZE"],
        env=COMPOSE_ENV, check=False, timeout=900,
    )  # fmt: skip
    return proc.returncode == 0


def wait_until_quiet(run_dir: Path) -> float:
    """Seconds until no job is queued and the workers are idle twice in a row; -1 on timeout."""
    started = time.monotonic()
    calm = 0
    while time.monotonic() - started < QUIET_TIMEOUT:
        jobs = pending_jobs(metrics_snapshot(run_dir, "quiet"))
        cpu = worker_cpu()
        calm = calm + 1 if jobs == 0 and cpu and max(cpu.values()) < QUIET_CPU_PERCENT else 0
        if calm >= 2:
            return round(time.monotonic() - started, 1)
        time.sleep(QUIET_EVERY)
    return -1.0


# --------------------------------------------------------------------------- run


@dataclass
class ScenarioResult:
    name: str
    k6_rc: int = -1
    crossed: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    count_problems: list[str] = field(default_factory=list)
    sse: dict[str, Any] | None = None
    check: dict[str, Any] = field(default_factory=dict)
    extra: list[str] = field(default_factory=list)
    seconds: float = 0.0
    quiet_seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return (self.k6_rc == 0 and not self.crossed and not self.count_problems
                and (self.sse is None or bool(self.sse.get("ok")))
                and bool(self.check.get("ok")) and not self.extra)  # fmt: skip


def machine(profile: str, label: str) -> dict[str, Any]:
    commit = _run(["git", "rev-parse", "HEAD"]).stdout.strip()
    dirty = bool(_run(["git", "status", "--porcelain", "--untracked-files=no"]).stdout.strip())
    mem_kib = 0
    with contextlib.suppress(OSError):
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                mem_kib = int(line.split()[1])
    return {
        "label": label,
        "profile": profile,
        "commit": commit,
        "dirty": dirty,
        "cpus": os.cpu_count(),
        "memory_gib": round(mem_kib / 2**20, 1),
        "kernel": platform.release(),
        "docker": _run(
            ["docker", "version", "-f", "{{.Server.Version}}"], check=False
        ).stdout.strip(),
        "k6_image": K6_IMAGE,
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def run_scenario(
    name: str, profile: str, run_dir: Path, before: list[dict[str, Any]]
) -> ScenarioResult:
    res = ScenarioResult(name)
    started = time.monotonic()
    since = datetime.now(UTC).isoformat()
    session_file = run_dir / f"sessions-{name}.json"
    seconds = SECONDS[profile][name]
    try:
        made = seed_load(["sessions", "--scenario", name, "--manifest", "/out/manifest.json",
                          "--out", f"/out/sessions-{name}.json"], run_dir, 600)  # fmt: skip
        if made.returncode != 0:
            res.extra.append(f"sessions failed: {made.stdout[-300:]}{made.stderr[-300:]}")
            return res
        holder = start_sse_holders(name, profile, run_dir)
        time.sleep(3 if holder else 0)
        res.k6_rc = run_k6(name, profile, run_dir, timeout=seconds * 2 + 600)
        res.sse = finish_sse_holders(holder, timeout=seconds + 120)
    finally:
        session_file.unlink(missing_ok=True)
    summary_path = run_dir / f"summary-{name}.json"
    if summary_path.exists():
        summary = json.loads(summary_path.read_text("utf-8"))
        res.crossed = crossed_thresholds(summary)
        passes = check_passes(summary)
        counted = seed_load(["counts", "--since", since], run_dir, 300)
        if counted.returncode == 0:
            res.counts = json.loads(counted.stdout.strip().splitlines()[-1])
            res.count_problems = count_mismatches(res.counts, passes)
        else:
            res.extra.append("counts failed")
    else:
        res.extra.append("k6 wrote no summary")
    checked = seed_load(["check"], run_dir, 600)
    lines = checked.stdout.strip().splitlines()
    res.check = json.loads(lines[-1]) if lines and lines[-1].startswith("{") else {"ok": False}
    after = {c["name"]: c for c in containers()}
    for c in before:
        now = after.get(c["name"])
        if now is None or now["restarts"] > c["restarts"] or now["oom_killed"]:
            res.extra.append(f"container {c['name']} restarted, was OOM-killed or is gone")
    res.seconds = round(time.monotonic() - started, 1)
    return res


def report(
    run_dir: Path,
    info: dict[str, Any],
    results: list[ScenarioResult],
    *,
    growth: dict[str, float],
    metrics: dict[str, Any],
    clients: int,
) -> str:
    lines = [
        f"# Load run {run_dir.name}",
        "",
        f"- **Machine:** {info['label']} ({info['cpus']} CPUs, {info['memory_gib']} GiB, "
        f"kernel {info['kernel']}, Docker {info['docker']})",
        f"- **Commit:** `{info['commit']}`{' with uncommitted changes' if info['dirty'] else ''}",
        f"- **Profile:** {info['profile']}"
        + ("" if info["profile"] == "full" else " (a smoke run: not the result, D474)"),
        f"- **Distinct client addresses seen by Nginx:** {clients}",
        "",
        "| Scenario | Result | Quiet after | k6 | Crossed thresholds | Rows vs k6 | SSE "
        "| Ledger, audit, teams |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        sse = (
            "—"
            if r.sse is None
            else (
                f"{r.sse.get('opened')}/{r.sse.get('streams')} open, "
                f"{r.sse.get('with_heartbeat')} with heartbeats, {r.sse.get('with_errors')} errors"
            )
        )
        checked = "ok" if r.check.get("ok") else "; ".join(r.check.get("problems", ["failed"]))
        lines.append(
            f"| {r.name} | {'PASS' if r.ok else 'FAIL'} | {r.quiet_seconds:g} s | rc {r.k6_rc} | "
            f"{'; '.join(r.crossed) or 'none'} | {'; '.join(r.count_problems) or 'equal'} "
            f"| {sse} | {checked} |"
        )
    extra = [f"- {r.name}: {e}" for r in results for e in r.extra]
    if extra:
        lines += ["", "**Other problems**", "", *extra]
    lines += ["", "**Memory growth after warm-up (docker stats, MiB)**", ""]
    lines += [f"- {name}: {mib:+.1f}" for name, mib in sorted(growth.items())]
    totals = json.dumps(metrics.get("totals", metrics), indent=1)[:4000]
    lines += ["", "**Metrics after the run** (summed over replicas and workers)", ""]
    lines += ["```", totals, "```"]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="DevSync load run (load stack only)")
    p.add_argument("--profile", choices=("smoke", "full"), default="smoke")
    p.add_argument("--scenario", default="all")
    p.add_argument("--keep", action="store_true", help="leave the load stack up afterwards")
    p.add_argument(
        "--label", default=os.environ.get("LOAD_MACHINE", platform.node() or "this laptop")
    )
    a = p.parse_args(argv)
    try:
        scenarios = scenario_list(a.scenario)
    except ValueError as exc:
        p.error(str(exc))
    if shutil.which("docker") is None:
        print("load_run: docker is not available", file=sys.stderr)
        return 2
    run_dir = ROOT / "runs" / "load" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir.mkdir(parents=True, mode=0o700)
    info = machine(a.profile, a.label)
    (run_dir / "machine.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(f"load_run: {a.profile} {','.join(scenarios)} → {run_dir.relative_to(ROOT)}", flush=True)
    results: list[ScenarioResult] = []
    sampler = StatsSampler(run_dir / "stats.jsonl")
    started_at = datetime.now(UTC).isoformat()
    try:
        _run(["make", "load-stack-down"], check=False, capture=True)
        up = _run(["make", "load-stack-up"], check=False, timeout=1800)
        (run_dir / "stack-up.log").write_text(up.stdout + up.stderr, encoding="utf-8")
        if up.returncode != 0:
            print("load_run: the load stack didn't start (see stack-up.log)", file=sys.stderr)
            return 1
        seeded = seed_load(["seed", "--profile", a.profile, "--out", "/out/manifest.json"],
                           run_dir, 1800)  # fmt: skip
        print(seeded.stdout.strip().splitlines()[-1] if seeded.stdout.strip() else "", flush=True)
        if seeded.returncode != 0:
            (run_dir / "seed.log").write_text(seeded.stdout + seeded.stderr, encoding="utf-8")
            print("load_run: the seed failed (see seed.log)", file=sys.stderr)
            return 1
        analyzed = analyze()
        print(f"load_run: ANALYZE {'done' if analyzed else 'FAILED'}", flush=True)
        if not analyzed:
            return 1
        metrics_snapshot(run_dir, "before")
        sampler.start()
        # One address namespace for the whole run: a new one per scenario reused the addresses
        # with a new MAC, and Nginx's stale ARP entries dropped the first connections (D489).
        namespace = address_namespace()
        namespace.__enter__()
        for name in scenarios:
            quiet = wait_until_quiet(run_dir)
            print(f"load_run: quiet after {quiet} s, starting {name}", flush=True)
            before = containers()
            result = run_scenario(name, a.profile, run_dir, before)
            result.quiet_seconds = quiet
            if quiet < 0:
                result.extra.append(f"the stack never went quiet within {QUIET_TIMEOUT:.0f} s")
            results.append(result)
            print(f"load_run: {name} {'PASS' if result.ok else 'FAIL'} in {result.seconds} s",
                  flush=True)  # fmt: skip
        sampler.stop()
        namespace.__exit__(None, None, None)
        growth = memory_growth(sampler.samples)
        metrics = metrics_snapshot(run_dir, "after")
        timeouts = metrics.get("totals", {}).get("devsync_db_pool_timeouts_total", 0)
        soak = next((r for r in results if r.name == "soak"), None)
        if soak is not None:
            if any(m >= SOAK_MEMORY_GROWTH_MB for n, m in growth.items() if "-api-" in n):
                soak.extra.append(f"an API replica grew by {SOAK_MEMORY_GROWTH_MB:.0f} MiB or more")
            if timeouts:
                soak.extra.append(f"{timeouts} database pool timeouts")
        logs = _run([*COMPOSE, "logs", "--no-color", "--since", started_at, "nginx"],
                    env=COMPOSE_ENV, check=False, timeout=120)  # fmt: skip
        clients = distinct_clients(logs.stdout)
        text = report(run_dir, info, results, growth=growth, metrics=metrics, clients=clients)
        (run_dir / "report.md").write_text(text, encoding="utf-8")
        (run_dir / "report.json").write_text(json.dumps(
            {"machine": info, "results": [r.__dict__ | {"ok": r.ok} for r in results],
             "memory_growth_mib": growth}, indent=1, default=str), encoding="utf-8")  # fmt: skip
        print(text)
    finally:
        sampler.stop()
        _run(["docker", "rm", "-f", NETNS], check=False)
        for f in run_dir.glob("sessions-*.json"):
            f.unlink(missing_ok=True)
        if not a.keep:
            _run(["make", "load-stack-down"], check=False, timeout=600)
    ok = bool(results) and len(results) == len(scenarios) and all(r.ok for r in results)
    print(f"load_run: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
