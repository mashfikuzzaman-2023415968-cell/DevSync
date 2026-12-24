"""RQ worker entrypoint: `python -m app.jobs.worker`.

Listens on high → default → low, restarts after 500 jobs, and finishes the
current job on SIGTERM (RQ's warm shutdown) before exiting.

Metrics (D458, D480): every job's duration and outcome, and failures by exception class, are
recorded by `MeteredWorker` in the work-horse that ran it; queue depth is read from Redis when
scraped. With `PROMETHEUS_MULTIPROC_DIR` set, the worker serves them on `WORKER_METRICS_PORT`
(internal network only; Nginx never proxies it).
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from types import TracebackType
from typing import Any

from prometheus_client import start_http_server
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from redis import Redis
from rq import Queue, Worker
from rq.job import Job
from rq.registry import FailedJobRegistry

from app.core import metrics
from app.core.config import get_settings, validate_production
from app.core.logging import configure_logging, get_logger
from app.jobs.queues import MAX_JOBS_PER_WORKER, QUEUE_NAMES, get_queue, get_sync_redis

log = get_logger(__name__)


class MeteredWorker(Worker):
    """An RQ worker that records each job's duration and outcome (runs in the work-horse)."""

    def perform_job(self, job: Job, queue: Queue) -> bool:
        started = time.perf_counter()
        ok = False
        try:
            ok = bool(super().perform_job(job, queue))
            return ok
        finally:
            metrics.record_job(job.func_name, ok=ok, seconds=time.perf_counter() - started)


def record_failure(
    job: Job, exc_type: type[BaseException], _exc: BaseException, _tb: TracebackType | None
) -> None:
    """RQ exception handler: count the failure by class; the next handler (RQ's own) runs too."""
    metrics.record_job_failure(job.func_name, exc_type.__name__)


class QueueDepthCollector(Collector):
    """Jobs waiting per queue, and failed jobs kept, read from Redis at scrape time."""

    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    def collect(self) -> Iterator[GaugeMetricFamily]:
        family = GaugeMetricFamily(
            "devsync_queue_depth", "Jobs waiting per queue", labels=["queue"]
        )
        failed = 0
        try:
            for name in QUEUE_NAMES:
                queue = Queue(name, connection=self.redis)
                family.add_metric([name], float(queue.count))
                failed += FailedJobRegistry(queue=queue).count
            family.add_metric(["failed"], float(failed))
        except Exception as exc:  # a scrape never fails because Redis is down
            log.warning("queue_depth_unavailable", error=type(exc).__name__)
            return
        yield family


def start_metrics_server(redis: Redis) -> Any:
    """Serve this worker's metrics (multiprocess mode only)."""
    if metrics.multiprocess_dir() is None:
        return None
    port = get_settings().WORKER_METRICS_PORT
    return start_http_server(port, registry=metrics.registry([QueueDepthCollector(redis)]))


def main() -> None:
    """Start a worker on all queues in priority order."""
    validate_production(get_settings())  # same fail-closed checks as the API (§14.18)
    configure_logging(get_settings().LOG_LEVEL)
    metrics.share_process_identity(f"worker_{os.getpid()}")
    metrics.clear_multiprocess_dir()
    get_logger(__name__).info("worker_starting", queues=list(QUEUE_NAMES))
    redis = get_sync_redis()
    start_metrics_server(redis)
    worker = MeteredWorker(
        [get_queue(n) for n in QUEUE_NAMES], connection=redis, exception_handlers=[record_failure]
    )
    worker.work(max_jobs=MAX_JOBS_PER_WORKER, with_scheduler=False)


if __name__ == "__main__":
    main()
