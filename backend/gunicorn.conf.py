"""Gunicorn settings (spec §15.3): Uvicorn workers, timeouts, worker recycling.

Metrics from several workers (D458): with `PROMETHEUS_MULTIPROC_DIR` set, the master empties it
before any worker starts, and a worker that exits has its live gauges removed.
"""

import glob
import multiprocessing
import os
from typing import Any

bind = "0.0.0.0:8000"
worker_class = "app.core.gunicorn_worker.DrainingUvicornWorker"  # ends event streams on drain
_configured = int(os.environ.get("GUNICORN_WORKERS", "0") or 0)
workers = _configured or multiprocessing.cpu_count() * 2 + 1
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "30"))
graceful_timeout = 20
keepalive = 5
max_requests = int(os.environ.get("MAX_REQUESTS", "1000"))
max_requests_jitter = 100
forwarded_allow_ips = os.environ.get("TRUSTED_PROXY_IPS", "127.0.0.1")
accesslog = None  # request logging is structured, from the app
# No runtime control socket (Gunicorn ≥ 25.1 opens one by default): nothing here uses it, it
# would be a management interface inside the container, and on the read-only root it only
# logged an error at every start (D496).
control_socket_disable = True
# Heartbeat files on tmpfs: the root filesystem is read-only (spec §14.12).
worker_tmp_dir = "/dev/shm"  # noqa: S108 - private per-container tmpfs, not a shared temp dir


def on_starting(_server: Any) -> None:
    """Empty the metrics directory (values of a previous run would be added to this one's)."""
    directory = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    if directory:
        os.makedirs(directory, exist_ok=True)
        for path in glob.glob(os.path.join(directory, "*.db")):
            os.remove(path)


def child_exit(_server: Any, worker: Any) -> None:
    """A worker exited (recycled or crashed): drop its live gauges."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess  # noqa: PLC0415 - only in multiprocess mode

        multiprocess.mark_process_dead(worker.pid)
