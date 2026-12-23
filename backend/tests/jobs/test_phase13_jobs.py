"""Phase 13's jobs (spec §11; D312, D319, D327, D331) under RQ's SimpleWorker: `coding.verify`,
`coding.judge`, `coding.similarity` and `github.sync` are registered with their limits, do their
work from the arguments that are really queued, and change nothing when a retry runs them again.

Modules driven: `app/jobs/coding_jobs.py`, `app/jobs/github_jobs.py`, `app/core/task_queue.py`.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.task_queue import TASKS
from tests.helpers import Api
from tests.security.coding_world import (
    ADMIN,
    case_list,
    new_challenge,
    new_skill,
    queued,
    skills_turned_off,
)
from tests.security.formation_world import BASE, _sql

pytestmark = pytest.mark.jobs
__all__ = ["queued", "skills_turned_off"]


def _work(name: str, *args: str) -> Any:
    """Queue a task by the path the app queues, and let a real worker run it."""
    from rq import Queue, SimpleWorker  # noqa: PLC0415

    from app.jobs.queues import get_sync_redis  # noqa: PLC0415

    queue = Queue(f"test-p13-{uuid.uuid4().hex}", connection=get_sync_redis())
    job = queue.enqueue(TASKS[name].path, *args, job_timeout=TASKS[name].timeout)
    SimpleWorker([queue], connection=get_sync_redis()).work(burst=True)
    job.refresh()
    assert job.is_finished, job.exc_info
    return job.return_value()


def test_the_jobs_have_their_limits() -> None:
    limits = {n: (TASKS[n].timeout, TASKS[n].retries) for n in TASKS if n.startswith("coding.")}
    assert limits == {"coding.judge": (30, 1), "coding.verify": (30, 1),
                      "coding.similarity": (60, 1)}  # fmt: skip
    assert (TASKS["github.sync"].timeout, TASKS["github.sync"].retries) == (120, 3)


def test_verify_judge_and_compare_run_once_each(
    api: Api, api2: Api, migration_url: str, queued: list[tuple[str, ...]]
) -> None:
    api2.sign_in_as("ADMIN")
    cid = new_challenge(api2, new_skill(api2))
    assert api2.put(f"{ADMIN}/{cid}/tests", json={"tests": case_list("jobs")}).is_success
    assert api2.put(f"{ADMIN}/{cid}/solution", json={"source": "print(input())"}).is_success
    assert api2.post(f"{ADMIN}/{cid}/verify").status_code == 202
    verify = queued.pop()
    assert verify[0] == "coding.verify"
    assert _work(*verify) is True
    assert api2.post(f"{ADMIN}/{cid}/activate").status_code == 200

    api.sign_in_as("DEVELOPER")
    run = api.post(f"{BASE}/coding-challenges/{cid}/runs", json={"source": "print(input())"})
    assert run.status_code == 202, run.text
    judge = queued.pop()
    assert judge[0] == "coding.judge"
    assert _work(*judge) is True
    query = "SELECT to_jsonb(a) FROM coding_attempts a WHERE id = :i"
    first = _sql(migration_url, query, i=judge[2])
    assert first[0][0]["status"] == "PASSED"
    assert _work(*judge) is False  # a retry after the answer was stored
    assert _sql(migration_url, query, i=judge[2]) == first
    # A practice run is never compared with anybody's code.
    assert not _work("coding.similarity", judge[1], judge[2])


def test_unknown_objects_end_quietly(migration_url: str) -> None:
    """What a job is about may be gone when its turn comes: an account was deleted, say."""
    for name in ("coding.judge", "coding.verify", "coding.similarity", "github.sync"):
        [[job]] = _sql(migration_url, "INSERT INTO jobs (type, status, progress) VALUES "
                                      "(:t, 'QUEUED', 0) RETURNING id", t=name)  # fmt: skip
        _work(name, str(job), str(uuid.uuid4()))
        status = _sql(migration_url, "SELECT status::text FROM jobs WHERE id = :j", j=job)
        assert status[0][0] == "SUCCEEDED", name
