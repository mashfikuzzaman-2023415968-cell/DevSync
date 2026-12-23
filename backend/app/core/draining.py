"""Whether this API worker process has begun shutting down (spec §15.3 graceful shutdown).

Gunicorn recycles a worker after `max_requests`; the draining worker stops accepting and waits up
to `graceful_timeout` (20 s) for open connections. Event streams (notifications, jobs) would hold
it for all of that, and when both workers recycle together no worker answers (Phase 13 gate, run
p13e). `app.core.gunicorn_worker` calls `begin()` when shutdown starts; streams check
`is_draining()` each loop and end, and the browser reconnects to a live worker after `retry`.
One flag per process: each Gunicorn worker is its own process.
"""

from __future__ import annotations

import threading

_draining = threading.Event()


def begin() -> None:
    """Mark this process as shutting down (idempotent)."""
    _draining.set()


def is_draining() -> bool:
    """Whether this process has begun shutting down."""
    return _draining.is_set()


def reset() -> None:
    """For tests only: forget a `begin()`."""
    _draining.clear()
