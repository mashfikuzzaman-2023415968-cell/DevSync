"""`make chaos`: D457's failures played on the load stack (spec §16.1, §17 Phase 15; D461, D496).

    python3 backend/scripts/chaos.py [--profile smoke|full] [--scenario all|api-kill,...]
                                     [--keep] [--reuse]

A fresh `devsync-load` stack with the smoke load data (the light load needs no more), then per
scenario: new sessions → the stack goes quiet → a light k6 load (20 users, `infra/k6/chaos.js`)
→ 30 s steady → the failure is injected → it lasts the window (45 s smoke, 90 s full) → it is
restored and the stack's recovery is followed → k6 ends 30 s later. Every request comes from
k6's JSON output, so errors, signed-out answers (401) and latency are measured in the window, from
the injection to 30 s after the restore. Each scenario also checks its own outcome (the replica
serves again, the formation run ends, each release happens once, every email arrives). At the
end the ledger, the audit chain and "one team per project" are checked.

Everything goes to `runs/chaos/<UTC>/` (`report.md`, `report.json`, k6 logs); session files are
0600 and deleted. The stack and its volumes are removed at the end (`--keep` leaves it up;
`--reuse` runs on a load stack left up by `--keep`, which is how Demo 3's two-minute `api-kill`
runs). Only containers of project `devsync-load` are ever stopped. Host only, standard library.
Exit 0 only if every scenario passed.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import load_run as lr  # the load run's stack, seed and k6 helpers

STEADY = 30.0
AFTER = 30.0
WINDOW = {"smoke": 45.0, "full": 90.0}
ERROR_BUDGET = 0.01  # D457: under 1 % errors
FAST_503_P95_MS = 4000.0  # a database outage answers fast (connect timeout 3 s)
FAST_503_MAX_MS = 10000.0  # the route limit
FORMATION_LIMIT = 150.0  # D457: failed or retried within 2 minutes (D487: ≤ 100 s), plus slack
EMAILS = {"smoke": 60, "full": 200}
EMAIL_LIMIT = 600.0  # the 5-minute claim lease, then a send cycle
MONEY_PROJECTS = 3
# A killed expiry run may leave its re-run failing too (a lock the dead run held); the
# scheduler's next run (every 5 min) then pays out: one interval + the job's 60 s + margin.
MONEY_LIMIT = 5 * 60 + 60 + 60
HEALTH_LIMIT = 240.0


# --------------------------------------------------------------------------- pure helpers


@dataclass(frozen=True)
class Req:
    t: float  # epoch seconds at the end of the request
    status: int
    method: str
    name: str
    ms: float


def parse_requests(lines: Sequence[str]) -> list[Req]:
    """Requests from k6's JSON output (one `http_req_duration` point each)."""
    out = []
    for line in lines:
        if '"http_req_duration"' not in line:
            continue
        try:
            point = json.loads(line)
        except ValueError:
            continue
        if point.get("type") != "Point" or point.get("metric") != "http_req_duration":
            continue
        data = point["data"]
        tags = data.get("tags") or {}
        out.append(
            Req(
                t=datetime.fromisoformat(data["time"]).timestamp(),
                status=int(tags.get("status") or 0),
                method=str(tags.get("method", "")),
                name=str(tags.get("name", "")),
                ms=float(data["value"]),
            )
        )
    return sorted(out, key=lambda r: r.t)


def is_error_default(r: Req) -> bool:
    return r.status == 0 or r.status >= 500


def is_error_writes_may_503(r: Req) -> bool:
    """Redis gone: writes that need a lock or an idempotency key fail closed with 503 (D457)."""
    return r.status == 0 or (r.status >= 500 and not (r.status == 503 and r.method != "GET"))


def is_error_outage(r: Req) -> bool:
    """The database gone: a 503 with the standard body is the right answer; anything else isn't."""
    return r.status == 0 or (r.status >= 500 and r.status != 503)


def percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = max(0, math.ceil(q * len(ordered)) - 1)
    return ordered[k]


def judge(
    reqs: Sequence[Req],
    inject: float,
    restore: float,
    is_error: Callable[[Req], bool],
    *,
    outage_503: bool = False,
) -> dict[str, Any]:
    """Errors and recovery in the window [injection, restore + 30 s] (D461)."""
    window = [r for r in reqs if inject <= r.t <= restore + AFTER]
    errors = [r for r in window if is_error(r)]
    signed_out = [r for r in reqs if r.status == 401]
    ok_after = [r for r in reqs if r.t >= restore and 200 <= r.status < 400]
    result: dict[str, Any] = {
        "requests": len(window),
        "errors": len(errors),
        "error_rate": round(len(errors) / len(window), 4) if window else None,
        "signed_out": len(signed_out),
        "first_error_s": round(errors[0].t - inject, 1) if errors else None,
        "last_error_s": round(errors[-1].t - inject, 1) if errors else None,
        "first_success_after_restore_s": round(ok_after[0].t - restore, 1) if ok_after else None,
        "p95_ms": round(percentile([r.ms for r in window], 0.95)),
        "error_samples": [f"{r.status} {r.method} {r.name} {r.ms:.0f} ms" for r in errors[:5]],
        "problems": [],
    }
    if not window:
        result["problems"].append("no requests in the window (k6 didn't run?)")
    elif len(errors) / len(window) >= ERROR_BUDGET:
        result["problems"].append(
            f"{len(errors)} errors of {len(window)} requests ({len(errors) / len(window):.1%}, "
            f"budget {ERROR_BUDGET:.0%})"
        )
    if signed_out:
        result["problems"].append(f"{len(signed_out)} answers signed someone out (401)")
    if not ok_after:
        result["problems"].append("no successful request after the restore")
    if outage_503:
        slow = [r.ms for r in window if r.status == 503]
        result["outage_503"] = len(slow)
        result["outage_503_p95_ms"] = round(percentile(slow, 0.95))
        result["outage_503_max_ms"] = round(max(slow)) if slow else 0
        if slow and percentile(slow, 0.95) >= FAST_503_P95_MS:
            result["problems"].append(f"503s weren't fast (p95 {percentile(slow, 0.95):.0f} ms)")
        if slow and max(slow) >= FAST_503_MAX_MS:
            result["problems"].append(f"a 503 took {max(slow):.0f} ms (route limit 10 s)")
    return result


def scenario_list(spec: str) -> list[str]:
    if spec in ("", "all"):
        return list(SCENARIOS)
    names = [s.strip() for s in spec.split(",") if s.strip()]
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown or not names:
        raise ValueError(f"unknown scenario(s): {', '.join(unknown) or spec}")
    return names


# --------------------------------------------------------------------------- the stack


def _compose(*args: str, check: bool = True, timeout: float = 300) -> str:
    return lr._run([*lr.COMPOSE, *args], env=lr.COMPOSE_ENV, check=check, timeout=timeout).stdout


def ids(service: str) -> list[str]:
    return str(_compose("ps", "-q", service, check=False)).split()


def health(cid: str) -> str:
    fmt = "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}"
    return lr._run(["docker", "inspect", "-f", fmt, cid], check=False).stdout.strip()


def wait_healthy(cids: Sequence[str], limit: float = HEALTH_LIMIT) -> float | None:
    """Seconds until every container is healthy (or running, without a health check)."""
    started = time.monotonic()
    while time.monotonic() - started < limit:
        if all(health(c) in ("healthy", "running") for c in cids):
            return round(time.monotonic() - started, 1)
        time.sleep(1)
    return None


def docker(*args: str) -> None:
    lr._run(["docker", *args], check=True, timeout=120)


def app_ip(cid: str) -> str:
    fmt = "{{range $k, $v := .NetworkSettings.Networks}}{{$k}}={{$v.IPAddress}} {{end}}"
    for pair in lr._run(["docker", "inspect", "-f", fmt, cid]).stdout.split():
        net, _, ip = pair.partition("=")
        if net == lr.APP:
            return ip
    return ""


class LogWatch(threading.Thread):
    """Follows the workers' logs and sets `seen` when a line contains `needle`."""

    def __init__(self, cids: Sequence[str], needle: str) -> None:
        super().__init__(daemon=True)
        self.needle = needle
        self.seen = threading.Event()
        self.procs = [
            subprocess.Popen(
                ["docker", "logs", "-f", "--since", "1s", c],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            for c in cids
        ]

    def run(self) -> None:
        def follow(proc: subprocess.Popen[str]) -> None:
            for line in proc.stdout or ():
                if self.needle in line:
                    self.seen.set()

        threads = [threading.Thread(target=follow, args=(p,), daemon=True) for p in self.procs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def stop(self) -> None:
        for p in self.procs:
            p.kill()


# --------------------------------------------------------------------------- a scenario


@dataclass
class Context:
    profile: str
    run_dir: Path
    window: float
    events: dict[str, float] = field(default_factory=dict)
    outcome: dict[str, Any] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    def helper(self, action: str, *, n: int = 0, ref: str = "") -> dict[str, Any]:
        args = ["chaos", action, "--manifest", "/out/manifest.json", "--n", str(n), "--ref", ref]
        proc = lr.seed_load(args, self.run_dir, 300)
        lines = [x for x in proc.stdout.splitlines() if x.startswith("{")]
        if proc.returncode != 0 or not lines:
            raise RuntimeError(f"seed_load chaos {action} failed: {proc.stderr[-400:]}")
        return dict(json.loads(lines[-1]))

    def mark(self, name: str) -> None:
        self.events[name] = time.time()


def _outage(ctx: Context, stop: Callable[[], object], start: Callable[[], object]) -> None:
    ctx.mark("inject")
    stop()
    time.sleep(ctx.window)
    ctx.mark("restore")
    start()


def s_api_kill(ctx: Context) -> None:
    """One API replica killed (SIGKILL), started again after the window; Nginx uses it again."""
    victim = ids("api")[0]
    ip = app_ip(victim)
    _outage(ctx, lambda: docker("kill", victim), lambda: docker("start", victim))
    took = wait_healthy([victim])
    ctx.outcome["replica_healthy_after_s"] = took
    if took is None:
        ctx.problems.append("the killed replica didn't become healthy again")
        return
    healthy_at = datetime.now(UTC).isoformat()
    time.sleep(20)
    logs = _compose("logs", "--no-color", "--since", healthy_at, "nginx", check=False)
    served = sum(1 for line in logs.splitlines() if f'"upstream":"{ip}:' in line)
    ctx.outcome["requests_to_the_replica_after_restart"] = served
    if served == 0:
        ctx.problems.append("Nginx didn't send requests to the restarted replica")


def s_redis_restart(ctx: Context) -> None:
    """Redis restarted with its data (append-only file)."""
    (redis,) = ids("redis")
    ctx.mark("inject")
    docker("restart", "-t", "10", redis)
    ctx.mark("restore")
    ctx.outcome["redis_healthy_after_s"] = wait_healthy([redis])


def s_redis_wipe(ctx: Context) -> None:
    """Redis loses its data (FLUSHALL, then a restart): sessions come from the database."""
    (redis,) = ids("redis")
    ctx.mark("inject")
    lr._run(["docker", "exec", redis, "sh", "-c",
             'redis-cli -a "$REDIS_PASSWORD" --no-auth-warning FLUSHALL'])  # fmt: skip
    docker("restart", "-t", "10", redis)
    ctx.mark("restore")
    ctx.outcome["redis_healthy_after_s"] = wait_healthy([redis])


def s_redis_down(ctx: Context) -> None:
    """Redis unreachable (its network cut) for the window: reads go on, writes fail closed."""
    (redis,) = ids("redis")
    _outage(
        ctx,
        lambda: docker("network", "disconnect", lr.APP, redis),
        lambda: docker("network", "connect", "--alias", "redis", lr.APP, redis),
    )


def s_cache_down(ctx: Context) -> None:
    (cache,) = ids("redis-cache")
    _outage(ctx, lambda: docker("stop", "-t", "5", cache), lambda: docker("start", cache))
    ctx.outcome["cache_healthy_after_s"] = wait_healthy([cache])


def s_postgres_restart(ctx: Context) -> None:
    (pg,) = ids("postgres")
    _outage(ctx, lambda: docker("stop", "-t", "10", pg), lambda: docker("start", pg))
    ctx.outcome["postgres_healthy_after_s"] = wait_healthy([pg])


def s_pgbouncer_restart(ctx: Context) -> None:
    (pgb,) = ids("pgbouncer")
    _outage(ctx, lambda: docker("stop", "-t", "5", pgb), lambda: docker("start", pgb))
    ctx.outcome["pgbouncer_healthy_after_s"] = wait_healthy([pgb])


def _kill_workers_when(ctx: Context, needle: str, trigger: Callable[[], object]) -> list[str]:
    """Start the job (`trigger`), kill every worker as soon as one logs `needle`, start them
    again 5 s later. Returns the workers' ids."""
    workers = ids("worker")
    watch = LogWatch(workers, needle)
    watch.start()
    try:
        trigger()
        if not watch.seen.wait(60):
            ctx.problems.append(f"no worker started the job ({needle}) within 60 s")
        ctx.mark("inject")
        for w in workers:
            docker("kill", w)
    finally:
        watch.stop()
    time.sleep(5)
    ctx.mark("restore")
    for w in workers:
        docker("start", w)
    ctx.outcome["workers_healthy_after_s"] = wait_healthy(workers)
    return workers


def s_worker_kill_formation(ctx: Context) -> None:
    """Every worker killed while a formation run executes: the run ends within 2 minutes (D487)
    and the project never gets a second team."""
    started: dict[str, Any] = {}

    def trigger() -> None:
        started.update(ctx.helper("formation-start", n=0))

    _kill_workers_when(ctx, "formation_run", trigger)
    run_id = started.get("run_id", "")
    deadline = ctx.events.get("inject", time.time()) + FORMATION_LIMIT
    state: dict[str, Any] = {}
    while time.time() < deadline:
        state = ctx.helper("formation-state", ref=run_id)
        if state.get("status") in ("SUCCEEDED", "INFEASIBLE", "FAILED"):
            break
        time.sleep(5)
    ctx.outcome["formation"] = {
        **state,
        "ended_after_kill_s": round(time.time() - ctx.events.get("inject", time.time()), 1),
    }
    if state.get("status") not in ("SUCCEEDED", "INFEASIBLE", "FAILED"):
        ctx.problems.append(f"the formation run was still {state.get('status')} after 150 s")
    if int(state.get("teams", 0)) > 1:
        ctx.problems.append("the project got more than one team")


def s_worker_kill_money(ctx: Context) -> None:
    """Every worker killed while automatic approvals pay out: each release happens once."""
    prepared = ctx.helper("money-prepare", n=MONEY_PROJECTS)
    milestones = prepared["milestones"]
    if not milestones:
        ctx.problems.append("no milestone could be submitted")
        return
    _kill_workers_when(
        ctx, "lifecycle_expire", lambda: ctx.helper("enqueue", ref="lifecycle.expire")
    )
    ctx.helper("enqueue", ref="lifecycle.expire")  # RQ's retry, as the scheduler would
    state: dict[str, Any] = {}
    deadline = time.time() + MONEY_LIMIT
    while time.time() < deadline:
        state = ctx.helper("money-state", ref=",".join(milestones))
        if len(state["releases"]) == len(milestones):
            break
        time.sleep(5)
    ctx.outcome["money"] = state
    twice = [m for m, n in state.get("releases", {}).items() if n != 1]
    missing = [m for m in milestones if m not in state.get("releases", {})]
    if twice:
        ctx.problems.append(f"{len(twice)} milestones released more than once")
    if missing:
        ctx.problems.append(
            f"{len(missing)} due milestones weren't released within {MONEY_LIMIT} s"
        )


def _emails_arrive(ctx: Context, tag: str, n: int) -> None:
    state: dict[str, Any] = {}
    started = time.time()
    while time.time() - started < EMAIL_LIMIT:
        state = ctx.helper("email-state", ref=tag)
        if state["outbox"].get("SENT", 0) == n:
            break
        ctx.helper("enqueue", ref="email.send")
        time.sleep(20)
    state["seconds"] = round(time.time() - started, 1)
    ctx.outcome["emails"] = state
    if state["outbox"].get("SENT", 0) != n:
        ctx.problems.append(f"{n - state['outbox'].get('SENT', 0)} of {n} emails weren't sent")
    if (state.get("mailpit") or 0) < n:
        ctx.problems.append(f"Mailpit holds {state.get('mailpit')} of the {n} emails")


def s_worker_kill_email(ctx: Context) -> None:
    """Every worker killed while emails are sent: none is lost (one may arrive twice)."""
    tag = f"k{int(time.time())}"
    n = EMAILS[ctx.profile]
    ctx.helper("email-burst", n=n, ref=tag)
    _kill_workers_when(ctx, "email_send", lambda: ctx.helper("enqueue", ref="email.send"))
    _emails_arrive(ctx, tag, n)


def s_mail_down(ctx: Context) -> None:
    """The mail service stopped for the window: pages stay fast, the emails wait and are sent."""
    (mail,) = ids("mailpit")
    tag = f"m{int(time.time())}"
    n = EMAILS[ctx.profile]

    def stop() -> None:
        docker("stop", "-t", "2", mail)
        ctx.helper("email-burst", n=n, ref=tag)  # queued while the mail service is gone

    _outage(ctx, stop, lambda: docker("start", mail))
    wait_healthy([mail])
    _emails_arrive(ctx, tag, n)


@dataclass(frozen=True)
class Scenario:
    run: Callable[[Context], None]
    is_error: Callable[[Req], bool] = is_error_default
    outage_503: bool = False


SCENARIOS: dict[str, Scenario] = {
    "api-kill": Scenario(s_api_kill),
    "redis-restart": Scenario(s_redis_restart, is_error_writes_may_503),
    "redis-wipe": Scenario(s_redis_wipe, is_error_writes_may_503),
    "redis-down": Scenario(s_redis_down, is_error_writes_may_503),
    "cache-down": Scenario(s_cache_down),
    "worker-kill-formation": Scenario(s_worker_kill_formation),
    "worker-kill-money": Scenario(s_worker_kill_money),
    "worker-kill-email": Scenario(s_worker_kill_email),
    "mail-down": Scenario(s_mail_down),
    "postgres-restart": Scenario(s_postgres_restart, is_error_outage, outage_503=True),
    "pgbouncer-restart": Scenario(s_pgbouncer_restart, is_error_outage, outage_503=True),
}


def run_k6(name: str, seconds: float, run_dir: Path) -> subprocess.Popen[bytes]:
    log = (run_dir / f"k6-{name}.log").open("wb")
    return subprocess.Popen(
        ["docker", "run", "--rm", "--name", f"devsync-load-k6-chaos-{name}",
         "--network", f"container:{lr.NETNS}", "--user", lr._ids(), "--cap-drop", "ALL",
         "--security-opt", "no-new-privileges:true", "--memory", "512m",
         "-v", f"{lr.ROOT / 'infra/k6'}:/scripts:ro", "-v", f"{run_dir}:/out",
         "-e", "SESSIONS=/out/sessions-chaos.json", "-e", "PROFILE=smoke",
         "-e", f"CHAOS_SECONDS={int(seconds)}",
         lr.K6_IMAGE, "run", "--quiet", "--out", f"json=/out/raw-{name}.json",
         "--local-ips", lr.K6_IPS, "/scripts/chaos.js"],
        cwd=lr.ROOT, stdout=log, stderr=subprocess.STDOUT,
    )  # fmt: skip


def play(name: str, profile: str, run_dir: Path) -> dict[str, Any]:
    spec = SCENARIOS[name]
    ctx = Context(profile=profile, run_dir=run_dir, window=WINDOW[profile])
    session_file = run_dir / "sessions-chaos.json"
    started = time.monotonic()
    result: dict[str, Any] = {"name": name}
    try:
        made = lr.seed_load(["sessions", "--scenario", "chaos", "--manifest", "/out/manifest.json",
                             "--out", "/out/sessions-chaos.json"], run_dir, 600)  # fmt: skip
        if made.returncode != 0:
            return {**result, "ok": False, "problems": ["sessions failed"]}
        k6 = run_k6(name, STEADY + ctx.window + AFTER + 15, run_dir)
        time.sleep(STEADY)
        try:
            spec.run(ctx)
        except (RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as exc:
            ctx.problems.append(f"the scenario broke: {type(exc).__name__}: {str(exc)[:300]}")
        ctx.events.setdefault("inject", time.time())
        ctx.events.setdefault("restore", time.time())
        try:
            k6.wait(timeout=STEADY + ctx.window + AFTER + 600)
        except subprocess.TimeoutExpired:
            k6.kill()
            ctx.problems.append("k6 didn't finish")
    finally:
        session_file.unlink(missing_ok=True)
    raw = run_dir / f"raw-{name}.json"
    reqs = parse_requests(raw.read_text("utf-8").splitlines()) if raw.exists() else []
    verdict = judge(
        reqs,
        ctx.events["inject"],
        ctx.events["restore"],
        spec.is_error,
        outage_503=spec.outage_503,
    )
    raw.unlink(missing_ok=True)  # large; the verdict keeps what matters
    problems = [*ctx.problems, *verdict.pop("problems")]
    return {
        **result,
        "ok": not problems,
        "seconds": round(time.monotonic() - started, 1),
        "window_s": round(ctx.events["restore"] - ctx.events["inject"], 1),
        "http": verdict,
        "outcome": ctx.outcome,
        "problems": problems,
    }


def report(info: dict[str, Any], results: list[dict[str, Any]], check: dict[str, Any]) -> str:
    lines = [
        f"# Chaos run {info['started_at']}",
        "",
        f"- **Machine:** {info['label']} ({info['cpus']} CPUs, {info['memory_gib']} GiB, "
        f"Docker {info['docker']})",
        f"- **Commit:** `{info['commit']}`{' with uncommitted changes' if info['dirty'] else ''}",
        f"- **Profile:** {info['profile']} (window {WINDOW[info['profile']]:g} s; light load: 20 "
        "users)" + ("" if info["profile"] == "full" else "; a smoke run, not the result (D474)"),
        "",
        "| Scenario | Result | Window | Requests | Errors | 401 | First / last error | "
        "Back after restore | p95 | Problems |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        h = r.get("http", {})
        first, last = h.get("first_error_s"), h.get("last_error_s")
        errors = "—" if first is None else f"{first} s / {last} s"
        lines.append(
            f"| {r['name']} | {'PASS' if r['ok'] else 'FAIL'} | {r.get('window_s', '—')} s | "
            f"{h.get('requests', 0)} | {h.get('errors', 0)} ({(h.get('error_rate') or 0):.1%}) | "
            f"{h.get('signed_out', 0)} | {errors} | {h.get('first_success_after_restore_s')} s | "
            f"{h.get('p95_ms', 0)} ms | {'; '.join(r['problems']) or 'none'} |"
        )
    lines += ["", "**Outcomes**", ""]
    lines += [f"- {r['name']}: `{json.dumps(r.get('outcome', {}))}`" for r in results]
    status = "ok" if check.get("ok") else "; ".join(check.get("problems", ["failed"]))
    lines += ["", f"**Ledger, audit chain, one team per project:** {status}", ""]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="DevSync chaos run (load stack only)")
    p.add_argument("--profile", choices=("smoke", "full"), default="smoke")
    p.add_argument("--scenario", default="all")
    p.add_argument("--keep", action="store_true", help="leave the load stack up afterwards")
    p.add_argument("--reuse", action="store_true", help="use the load stack left up by --keep")
    p.add_argument(
        "--label", default=os.environ.get("LOAD_MACHINE", platform.node() or "this laptop")
    )
    a = p.parse_args(argv)
    try:
        names = scenario_list(a.scenario)
    except ValueError as exc:
        p.error(str(exc))
    if shutil.which("docker") is None:
        print("chaos: docker is not available", file=sys.stderr)
        return 2
    base = lr.ROOT / "runs" / "chaos"
    run_dir = base / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir.mkdir(parents=True, mode=0o700)
    info = lr.machine(a.profile, a.label)
    print(f"chaos: {a.profile} {','.join(names)} → {run_dir.relative_to(lr.ROOT)}", flush=True)
    results: list[dict[str, Any]] = []
    check: dict[str, Any] = {"ok": False}
    namespace = None
    try:
        manifest = base / "manifest.json"
        if not (a.reuse and ids("nginx") and manifest.exists()):
            if a.reuse:
                print("chaos: no load stack to reuse; starting a fresh one", flush=True)
            lr._run(["make", "load-stack-down"], check=False)
            up = lr._run(["make", "load-stack-up"], check=False, timeout=1800)
            (run_dir / "stack-up.log").write_text(up.stdout + up.stderr, encoding="utf-8")
            if up.returncode != 0:
                print("chaos: the load stack didn't start (see stack-up.log)", file=sys.stderr)
                return 1
            seeded = lr.seed_load(["seed", "--profile", "smoke", "--out", "/out/manifest.json"],
                                  run_dir, 1800)  # fmt: skip
            if seeded.returncode != 0:
                (run_dir / "seed.log").write_text(seeded.stdout + seeded.stderr, "utf-8")
                print("chaos: the seed failed (see seed.log)", file=sys.stderr)
                return 1
            shutil.copy2(run_dir / "manifest.json", manifest)  # ids only (for --reuse)
        else:
            shutil.copy2(manifest, run_dir / "manifest.json")
        namespace = lr.address_namespace()
        namespace.__enter__()
        for name in names:
            quiet = lr.wait_until_quiet(run_dir)
            print(f"chaos: quiet after {quiet} s, starting {name}", flush=True)
            result = play(name, a.profile, run_dir)
            results.append(result)
            print(f"chaos: {name} {'PASS' if result['ok'] else 'FAIL'} "
                  f"{'; '.join(result['problems'])}", flush=True)  # fmt: skip
        checked = lr.seed_load(["check"], run_dir, 600)
        last = checked.stdout.strip().splitlines()
        check = json.loads(last[-1]) if last and last[-1].startswith("{") else {"ok": False}
        text = report(info, results, check)
        (run_dir / "report.md").write_text(text, encoding="utf-8")
        (run_dir / "report.json").write_text(
            json.dumps({"machine": info, "results": results, "check": check}, indent=1),
            encoding="utf-8",
        )
        print(text)
    finally:
        if namespace is not None:
            namespace.__exit__(None, None, None)
        for f in run_dir.glob("sessions-*.json"):
            f.unlink(missing_ok=True)
        if not a.keep:
            lr._run(["make", "load-stack-down"], check=False, timeout=600)
            (base / "manifest.json").unlink(missing_ok=True)
    ok = len(results) == len(names) and all(r["ok"] for r in results) and bool(check.get("ok"))
    print(f"chaos: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
