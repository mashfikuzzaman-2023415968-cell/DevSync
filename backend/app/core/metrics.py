"""Prometheus metrics (spec §15.7, D458, D480). `/metrics` is served on the app but blocked by
Nginx; workers serve theirs on `WORKER_METRICS_PORT` on the internal network only.

Labels never hold ids, emails or raw paths: HTTP metrics use the route *template* (e.g.
`/api/v1/projects/{id}`); every other label goes through :func:`_label`, which keeps only short
code names and turns anything else into "other".

**Several processes.** With `PROMETHEUS_MULTIPROC_DIR` set (production overlay, a tmpfs),
`prometheus_client` keeps each process's values in files there and `/metrics` adds them up, so
the answer covers every Gunicorn worker, not the one that happened to serve the scrape. Gunicorn
empties the directory when it starts and marks a dead worker's gauges (`gunicorn.conf.py`). RQ
forks a work-horse per job: the horses share their worker's identity
(:func:`share_process_identity`), so their values land in one file per worker instead of one per
job; a worker runs one job at a time, so the file never has two writers.
"""

from __future__ import annotations

import glob
import os
import re
import time
from collections.abc import Iterable

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
    values,
)
from prometheus_client.registry import Collector
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def ensure_multiprocess_dir() -> None:
    """Create the shared directory if it is missing. Gunicorn and the worker empty it at start,
    but a one-off command on a production-style stack (`seed_demo.py`, `ledger_report.py`, the
    load seed) runs in its own container with the same setting and no such directory, and
    `prometheus_client` would fail its first database checkout. Called before any metric exists."""
    directory = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    if directory:
        os.makedirs(directory, exist_ok=True)


ensure_multiprocess_dir()

REQUEST_LATENCY = Histogram(
    "devsync_http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route", "status"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10),
)
REQUEST_ERRORS = Counter(
    "devsync_http_errors_total", "HTTP responses with status >= 500", ["method", "route"]
)
JOB_DURATION = Histogram(
    "devsync_job_duration_seconds",
    "Background job duration",
    ["task", "outcome"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120, 300, 600, 1800),
)
JOB_FAILURES = Counter("devsync_job_failures_total", "Failed job runs", ["task", "error"])
CACHE_REQUESTS = Counter(
    "devsync_cache_requests_total", "Cache-aside reads by cache and result", ["cache", "result"]
)
DB_POOL_CHECKED_OUT = Gauge(
    "devsync_db_pool_checked_out",
    "Database connections in use",
    ["engine"],
    multiprocess_mode="livesum",
)
DB_POOL_OVERFLOW = Gauge(
    "devsync_db_pool_overflow",
    "Connections opened beyond the pool size",
    ["engine"],
    multiprocess_mode="livesum",
)
DB_POOL_TIMEOUTS = Counter(
    "devsync_db_pool_timeouts_total", "Waits for a pooled connection that timed out", ["engine"]
)
RATE_LIMITED = Counter(
    "devsync_rate_limited_total", "Requests refused by an application rate limit", ["scope"]
)
CACHE_RESULTS = frozenset({"hit", "miss", "error"})
ENGINES = frozenset({"web", "job"})
_SAFE_LABEL = re.compile(r"^[A-Za-z][A-Za-z0-9_.]{0,63}$")
DEPENDENCIES = ("redis", "database")
DEPENDENCY_UNAVAILABLE = Counter(
    "devsync_dependency_unavailable_total",
    "Requests answered 503 because Redis or the database was unavailable",
    ["dependency"],
)


def _label(value: str, allowed: Iterable[str] | None = None) -> str:
    """A label value that can't carry data: one of `allowed`, or a short code name."""
    if allowed is not None:
        return value if value in allowed else "other"
    return value if _SAFE_LABEL.match(value) else "other"


def record_dependency_unavailable(dependency: str) -> None:
    """Count one 503 caused by an outage; the label is one of `DEPENDENCIES`."""
    DEPENDENCY_UNAVAILABLE.labels(_label(dependency, DEPENDENCIES)).inc()


def task_label(func_name: str | None) -> str:
    """`app.jobs.formation_jobs.formation_run` → `formation_jobs.formation_run`."""
    return _label((func_name or "").removeprefix("app.jobs."))


def record_job(func_name: str | None, *, ok: bool, seconds: float) -> None:
    """One finished job run."""
    JOB_DURATION.labels(task_label(func_name), "success" if ok else "failure").observe(seconds)


def record_job_failure(func_name: str | None, error: str) -> None:
    """One failed job run, by exception class (never its message)."""
    JOB_FAILURES.labels(task_label(func_name), _label(error)).inc()


def record_cache(cache: str, result: str) -> None:
    """One cache-aside read: hit, miss or error (the cache was unreachable)."""
    CACHE_REQUESTS.labels(_label(cache), _label(result, CACHE_RESULTS)).inc()


def record_rate_limited(scope: str) -> None:
    """One request refused by an application rate limit (Nginx's own 429s are not counted)."""
    RATE_LIMITED.labels(_label(scope)).inc()


def record_pool_timeout(engine: str) -> None:
    """A request or job waited the whole `pool_timeout` for a connection."""
    DB_POOL_TIMEOUTS.labels(_label(engine, ENGINES)).inc()


def pool_checked_out(engine: str, delta: int) -> None:
    DB_POOL_CHECKED_OUT.labels(_label(engine, ENGINES)).inc(delta)


def pool_overflow(engine: str, overflow: int) -> None:
    DB_POOL_OVERFLOW.labels(_label(engine, ENGINES)).set(max(0, overflow))


# ------------------------------------------------------------------- several processes


def multiprocess_dir() -> str | None:
    """The directory shared by this container's processes, if multiprocess mode is on."""
    return os.environ.get("PROMETHEUS_MULTIPROC_DIR") or None


def clear_multiprocess_dir() -> None:
    """Start empty (a process that starts the container's metrics: Gunicorn's master, a worker)."""
    directory = multiprocess_dir()
    if directory is None:
        return
    os.makedirs(directory, exist_ok=True)
    for path in glob.glob(os.path.join(directory, "*.db")):
        os.remove(path)


def share_process_identity(identity: str) -> None:
    """Make this process and every process it forks write under `identity` (RQ's work-horses,
    one at a time per worker). Call before any labelled value exists."""
    if multiprocess_dir() is not None:
        values.ValueClass = values.MultiProcessValue(lambda: identity)  # type: ignore[no-untyped-call]


def registry(extra: Iterable[Collector] = ()) -> CollectorRegistry:
    """What a scrape reads: every process's files in multiprocess mode (plus `extra`), else
    this process's default registry."""
    if multiprocess_dir() is None:
        return REGISTRY
    reg = CollectorRegistry()
    multiprocess.MultiProcessCollector(reg)  # type: ignore[no-untyped-call]
    for collector in extra:
        reg.register(collector)
    return reg


def route_template(scope: Scope) -> str:
    """Full route template after matching, else "unmatched".

    FastAPI includes routers without rewriting their paths, so the matched
    route's template (`/health`, `/projects/{id}`) is relative to the include
    prefix. The prefix is recovered by rendering the template with the request's
    path parameters and stripping it from the end of the real path.
    """
    route = scope.get("route")
    template = getattr(route, "path_format", None)
    if not isinstance(template, str):
        return "unmatched"
    params = {k: str(v) for k, v in scope.get("path_params", {}).items()}
    try:
        rendered = template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template
    path = str(scope.get("path", ""))
    prefix = path[: -len(rendered)] if rendered and path.endswith(rendered) else ""
    return prefix + template


class MetricsMiddleware:
    """Records latency and 5xx counts per route template."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status = {"code": 500}

        async def recording_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, recording_send)
        finally:
            route = route_template(scope)
            method = scope.get("method", "GET")
            REQUEST_LATENCY.labels(method, route, str(status["code"])).observe(
                time.perf_counter() - start
            )
            if status["code"] >= 500:  # noqa: PLR2004
                REQUEST_ERRORS.labels(method, route).inc()


async def metrics_endpoint(_request: Request) -> Response:
    """Prometheus text exposition (all of this container's API processes)."""
    return Response(generate_latest(registry()), media_type=CONTENT_TYPE_LATEST)
