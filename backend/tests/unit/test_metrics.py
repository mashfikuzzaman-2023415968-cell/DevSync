"""Metrics (D458): labels that can't carry data, several processes added up, Gunicorn's hooks."""

from __future__ import annotations

import glob
import os
import pathlib
import runpy
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest
from prometheus_client import REGISTRY, generate_latest

from app.core import metrics

pytestmark = pytest.mark.unit
BACKEND = Path(__file__).resolve().parents[2]


def _value(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("login", "login"),
        ("api_authenticated", "api_authenticated"),
        ("user@example.com", "other"),
        ("3f2b1c4d-0000-4000-8000-000000000000", "other"),
        ("/api/v1/projects/123", "other"),
        ("x" * 80, "other"),
        ("", "other"),
    ],
)
def test_rate_limit_scope_labels_hold_no_data(given: str, kept: str) -> None:
    before = _value("devsync_rate_limited_total", scope=kept)
    metrics.record_rate_limited(given)
    assert _value("devsync_rate_limited_total", scope=kept) == before + 1


def test_fixed_label_sets() -> None:
    before = _value("devsync_cache_requests_total", cache="dashboard", result="other")
    metrics.record_cache("dashboard", "stolen")
    assert _value("devsync_cache_requests_total", cache="dashboard", result="other") == before + 1
    before = _value("devsync_db_pool_timeouts_total", engine="other")
    metrics.record_pool_timeout("postgres://user:pw@host/db")
    assert _value("devsync_db_pool_timeouts_total", engine="other") == before + 1
    before = _value("devsync_dependency_unavailable_total", dependency="other")
    metrics.record_dependency_unavailable("redis://:secret@redis:6379")
    assert _value("devsync_dependency_unavailable_total", dependency="other") == before + 1


def test_job_labels() -> None:
    assert metrics.task_label("app.jobs.formation_jobs.formation_run") == (
        "formation_jobs.formation_run"
    )
    assert metrics.task_label(None) == "other"
    before = _value("devsync_job_failures_total", task="email_jobs.email_send", error="other")
    metrics.record_job_failure("app.jobs.email_jobs.email_send", "Error: user@example.com")
    assert _value("devsync_job_failures_total", task="email_jobs.email_send", error="other") == (
        before + 1
    )


def test_pool_overflow_never_negative() -> None:
    metrics.pool_overflow("web", -7)  # SQLAlchemy reports "room left" as a negative overflow
    assert _value("devsync_db_pool_overflow", engine="web") == 0


def test_single_process_mode_uses_the_default_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    assert metrics.registry() is REGISTRY


_WRITER = textwrap.dedent(
    """
    import sys
    from app.core import metrics
    if sys.argv[1] != "-":
        metrics.share_process_identity(sys.argv[1])
    metrics.record_rate_limited("login")
    metrics.pool_checked_out("web", 1)
    """
)


def _write(directory: Path, identity: str = "-") -> None:
    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(directory), "PYTHONPATH": str(BACKEND)}
    subprocess.run(  # noqa: S603 - our own interpreter and code
        [sys.executable, "-c", _WRITER, identity], env=env, check=True, cwd=BACKEND, timeout=60
    )


def test_values_of_several_processes_are_added_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path)
    _write(tmp_path)
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
    text = generate_latest(metrics.registry()).decode()
    assert 'devsync_rate_limited_total{scope="login"} 2.0' in text


def test_forked_processes_with_one_identity_share_one_file(tmp_path: Path) -> None:
    """RQ's work-horses: one file per worker, not one per job."""
    for _ in range(3):
        _write(tmp_path, "worker_7")
    files = sorted(Path(p).name for p in glob.glob(str(tmp_path / "*.db")))
    assert all("worker_7" in f for f in files), files
    assert len([f for f in files if f.startswith("counter_")]) == 1


def test_gunicorn_hooks_empty_the_directory_and_drop_a_dead_workers_gauges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conf = runpy.run_path(str(BACKEND / "gunicorn.conf.py"))
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path / "prom"))
    (tmp_path / "prom").mkdir()
    (tmp_path / "prom" / "counter_1.db").write_bytes(b"old")
    conf["on_starting"](None)
    assert list((tmp_path / "prom").iterdir()) == []
    (tmp_path / "prom" / "gauge_livesum_4242.db").write_bytes(b"")
    (tmp_path / "prom" / "counter_4242.db").write_bytes(b"")
    conf["child_exit"](None, SimpleNamespace(pid=4242))
    left = sorted(p.name for p in (tmp_path / "prom").iterdir())
    assert left == ["counter_4242.db"]  # counters of a dead worker still count


def test_gunicorn_hooks_do_nothing_without_the_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    conf = runpy.run_path(str(BACKEND / "gunicorn.conf.py"))
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    conf["on_starting"](None)
    conf["child_exit"](None, SimpleNamespace(pid=1))


def test_clear_multiprocess_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path / "w"))
    metrics.clear_multiprocess_dir()  # creates it
    (tmp_path / "w" / "histogram_worker_1.db").write_bytes(b"")
    metrics.clear_multiprocess_dir()
    assert list((tmp_path / "w").iterdir()) == []


def test_a_missing_multiprocess_directory_is_created(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A one-off command on a production-style stack has the setting but no directory (found on
    # the load stack: the seed crashed at its first database checkout).
    target = tmp_path / "prometheus" / "nested"
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(target))
    metrics.ensure_multiprocess_dir()
    assert target.is_dir()


def test_without_the_setting_nothing_is_created(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    metrics.ensure_multiprocess_dir()
    assert list(tmp_path.iterdir()) == []
