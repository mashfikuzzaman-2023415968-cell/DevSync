"""The Gunicorn worker marks its process as draining when shutdown starts (Phase 13 gate p13e)."""

from __future__ import annotations

import ast
import inspect
import runpy
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest
from uvicorn.config import Config

from app.core import draining
from app.core.gunicorn_worker import DrainingServer, DrainingUvicornWorker, UvicornWorker

pytestmark = pytest.mark.unit
BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    draining.reset()
    yield
    draining.reset()


async def test_shutdown_marks_the_process_as_draining() -> None:
    server = DrainingServer(Config(app=lambda *a: None))
    server.servers = []  # nothing was started: no listeners, connections or lifespan
    server.force_exit = True
    assert draining.is_draining() is False
    await server.shutdown()
    assert draining.is_draining() is True


def _body(source: str) -> str:
    func = ast.parse(textwrap.dedent(source)).body[0]
    assert isinstance(func, ast.AsyncFunctionDef)
    return "\n".join(ast.dump(statement) for statement in func.body)


def test_serve_is_uvicorns_with_only_the_server_swapped() -> None:
    """If an upgrade changes Uvicorn's `_serve`, this fails so ours is reviewed, not left stale."""
    theirs = inspect.getsource(UvicornWorker._serve).replace("Server(", "DrainingServer(")
    ours = inspect.getsource(DrainingUvicornWorker._serve)
    assert _body(ours) == _body(theirs)
    assert issubclass(DrainingUvicornWorker, UvicornWorker)


def test_gunicorn_uses_the_draining_worker() -> None:
    conf = runpy.run_path(str(BACKEND / "gunicorn.conf.py"))
    assert conf["worker_class"] == "app.core.gunicorn_worker.DrainingUvicornWorker"
    assert conf["graceful_timeout"] == 20  # spec §15.3, unchanged
    assert conf["max_requests_jitter"] == 100


def test_gunicorn_opens_no_control_socket() -> None:
    """A management socket nobody uses stays closed (Gunicorn opens one by default, D496)."""
    conf = runpy.run_path(str(BACKEND / "gunicorn.conf.py"))
    assert conf["control_socket_disable"] is True
