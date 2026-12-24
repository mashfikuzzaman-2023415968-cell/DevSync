"""A real RQ worker records job durations, outcomes and failures, and queue depth (D458, D480).

The worker runs in a subprocess with `PROMETHEUS_MULTIPROC_DIR` set, as in production, so its
work-horses (one fork per job) write through the shared identity; the scrape is read back from
the same directory."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import uuid
from pathlib import Path

import pytest

from app.jobs.queues import get_sync_redis
from app.jobs.worker import QueueDepthCollector
from tests.helpers import stack_available

pytestmark = pytest.mark.jobs
BACKEND = Path(__file__).resolve().parents[2]


def ok_job() -> str:
    return "done"


def failing_job() -> None:
    raise ValueError("contains user@example.com")  # the message must never become a label


_SCRIPT = textwrap.dedent(
    """
    import os, sys
    from app.core import metrics
    metrics.share_process_identity(f"worker_{os.getpid()}")
    from prometheus_client import generate_latest
    from rq import Queue
    from app.jobs.queues import get_sync_redis
    from app.jobs.worker import MeteredWorker, QueueDepthCollector, record_failure
    redis = get_sync_redis()
    queue = Queue(sys.argv[1], connection=redis)
    queue.enqueue("tests.jobs.test_worker_metrics.ok_job")
    queue.enqueue("tests.jobs.test_worker_metrics.failing_job")
    worker = MeteredWorker([queue], connection=redis, exception_handlers=[record_failure])
    worker.work(burst=True)
    print(generate_latest(metrics.registry([QueueDepthCollector(redis)])).decode())
    """
)


@pytest.fixture(autouse=True)
def _stack(migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")


def test_a_worker_records_its_jobs(tmp_path: Path) -> None:
    queue = f"metrics-test-{uuid.uuid4().hex[:8]}"
    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path), "PYTHONPATH": str(BACKEND)}
    out = subprocess.run(  # noqa: S603 - our own interpreter and code
        [sys.executable, "-c", _SCRIPT, queue],
        env=env, cwd=BACKEND, check=True, capture_output=True, text=True, timeout=120,
    ).stdout  # fmt: skip
    ok = 'devsync_job_duration_seconds_count{outcome="success",task="tests.jobs.test_worker_metrics.ok_job"} 1.0'  # noqa: E501
    failed = 'devsync_job_duration_seconds_count{outcome="failure",task="tests.jobs.test_worker_metrics.failing_job"} 1.0'  # noqa: E501
    error = 'devsync_job_failures_total{error="ValueError",task="tests.jobs.test_worker_metrics.failing_job"} 1.0'  # noqa: E501
    assert ok in out, out[-2000:]
    assert failed in out
    assert error in out
    assert "example.com" not in out
    assert 'devsync_queue_depth{queue="high"}' in out
    files = [p.name for p in tmp_path.iterdir()]
    assert files, "no metrics written"
    assert len({f.rsplit("_", 1)[-1] for f in files}) == 1, files  # one identity: no per-job files


def test_queue_depth_counts_waiting_jobs() -> None:
    from rq import Queue  # noqa: PLC0415

    redis = get_sync_redis()
    Queue("low", connection=redis).enqueue("tests.jobs.test_worker_metrics.ok_job")
    families = list(QueueDepthCollector(redis).collect())
    samples = {s.labels["queue"]: s.value for s in families[0].samples}
    assert samples["low"] >= 1
    assert set(samples) == {"high", "default", "low", "failed"}


def test_queue_depth_skips_a_scrape_while_redis_is_down() -> None:
    from redis import Redis  # noqa: PLC0415

    dead = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    assert list(QueueDepthCollector(dead).collect()) == []
