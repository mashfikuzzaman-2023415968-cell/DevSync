"""A formation run whose worker died is shown as failed within 2 minutes (spec §15.6, D457, D477).

Written before the fix. On `ba32ab7` nothing closed such a run: `formation.run` has no retries,
RQ looks for abandoned jobs only every 10 minutes, and DevSync closed the `jobs` row after an
hour but never the `FormationRun`. The client saw "running" and could not start again until
`STALE_RUN` (5 minutes) passed, while the old run still showed as running.

A killed worker is simulated by moving the run's clock back (the test stack has no worker); a
Redis that lost its data by deleting the queued RQ job.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.task_queue import sync_redis
from tests.helpers import Api
from tests.security.formation_world import BASE, _code, _job, _sql

pytestmark = [pytest.mark.jobs, pytest.mark.api]


def _start(api: Api, pid: str) -> Any:
    assert api.get(f"{BASE}/__test__/ratelimits/reset").status_code == 204
    return api.post(f"{BASE}/projects/{pid}/formation-runs", json={})


def _recover() -> set[str]:
    """The ids of the runs `formation.recover` closed (the shared test database may hold other
    tests' runs, so each test looks only at its own)."""
    from app.services.formation_runner import recover_lost_runs  # noqa: PLC0415 - new in D477

    return {str(i) for i in _job(recover_lost_runs())}


def _age(url: str, run_id: str, *, seconds: int, running: bool) -> None:
    """Pretend the run was queued (and, if `running`, picked up) `seconds` ago."""
    _sql(
        url,
        "UPDATE formation_runs SET created_at = now() - make_interval(secs => :s),"
        " status = CAST(:st AS run_status),"
        " started_at = CASE WHEN :r THEN now() - make_interval(secs => :s) ELSE NULL END"
        " WHERE id = :id",
        s=seconds, st="RUNNING" if running else "QUEUED", r=running, id=run_id,
    )  # fmt: skip


def _run(api: Api, run_id: str) -> dict[str, Any]:
    r = api.get(f"{BASE}/formation-runs/{run_id}")
    assert r.status_code == 200, r.text
    return dict(r.json())


def test_a_run_whose_worker_died_fails_and_a_new_one_may_start(
    api: Api, world: dict[str, Any], migration_url: str
) -> None:
    pid = world["pid"]
    first = _start(api, pid)
    assert first.status_code == 202, first.text
    run_id, job_id = first.json()["run_id"], first.json()["job_id"]
    _age(migration_url, run_id, seconds=150, running=True)  # its worker died 150 s ago
    busy = _start(api, pid)
    assert (busy.status_code, _code(busy)) == (409, "LIMIT_REACHED")  # stuck behind it

    assert run_id in _recover()
    run = _run(api, run_id)
    assert run["status"] == "FAILED"
    assert run["error_code"] == "WORKER_LOST"
    job = _sql(migration_url, "SELECT status, error_code FROM jobs WHERE id = :j", j=job_id)[0]
    assert (str(job[0]), job[1]) == ("FAILED", "WORKER_LOST")
    confirm = api.post(f"{BASE}/formation-runs/{run_id}/confirm", json={})
    assert confirm.status_code == 409, confirm.text  # a failed run never forms a team
    again = _start(api, pid)
    assert again.status_code == 202  # the client starts again
    lost = _recover()
    assert again.json()["run_id"] not in lost  # the new run is fresh
    assert run_id not in lost  # and the old one is closed only once


def test_a_live_run_is_left_alone(api: Api, world: dict[str, Any], migration_url: str) -> None:
    r = _start(api, world["pid"])
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    _age(migration_url, run_id, seconds=30, running=True)  # within RQ's 60 s limit
    assert run_id not in _recover()
    assert _run(api, run_id)["status"] == "RUNNING"


def test_a_queued_run_waits_while_rq_has_it_and_fails_once_redis_lost_it(
    api: Api, world: dict[str, Any], migration_url: str
) -> None:
    """Under load a run may wait in the queue longer than 90 s: that is no reason to fail it.
    Once Redis has lost the queued job (restarted without its data), nothing will ever run it."""
    r = _start(api, world["pid"])
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    _age(migration_url, run_id, seconds=300, running=False)
    assert run_id not in _recover()
    assert _run(api, run_id)["status"] == "QUEUED"
    sync_redis().flushdb()  # Redis restarted with its data lost
    assert run_id in _recover()
    run = _run(api, run_id)
    assert (run["status"], run["error_code"]) == ("FAILED", "WORKER_LOST")
