"""The Gunicorn worker class (`gunicorn.conf.py`): Uvicorn's worker, telling the app when it drains.

Identical to `uvicorn.workers.UvicornWorker` except that its server calls `draining.begin()` as
shutdown starts (a `max_requests` recycle or SIGTERM/SIGQUIT), so open event streams end at once
instead of holding the worker for `graceful_timeout` (see `app.core.draining`).
"""

from __future__ import annotations

import socket
import sys
import warnings

from gunicorn.arbiter import Arbiter
from uvicorn.server import Server

from app.core import draining

with warnings.catch_warnings():
    # Uvicorn points at the separate `uvicorn-worker` package; the class is the same and the
    # project adds no dependency for it (CLAUDE.md).
    warnings.simplefilter("ignore", DeprecationWarning)
    from uvicorn.workers import UvicornWorker


class DrainingServer(Server):
    """A Uvicorn server that marks the process as draining before it waits for connections."""

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        draining.begin()
        await super().shutdown(sockets)


class DrainingUvicornWorker(UvicornWorker):
    """`UvicornWorker` with `DrainingServer`: uvicorn 0.54's `_serve`, the server swapped."""

    async def _serve(self) -> None:
        self.config.app = self.wsgi
        server = DrainingServer(config=self.config)
        self._install_sigquit_handler()
        await server.serve(sockets=self.sockets)
        if not server.started:
            sys.exit(Arbiter.WORKER_BOOT_ERROR)
