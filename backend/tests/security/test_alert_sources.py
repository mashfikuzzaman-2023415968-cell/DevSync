"""The two event-driven alert sources of D274.

- `job.failed`: the RQ `on_failure` callback raises nothing while the job still has retries (a
  retry that then succeeds stays quiet) and one HIGH alert once it has none; a later failure of
  the same job refreshes that alert; a broken alert path never raises in the worker;
- `auth.failed_logins`: the tenth wrong password locks the account and queues the alert job
  after the answer (the answer is still 401/423); the job opens one alert for the account.

Modules driven: `app/jobs/failures.py`, `app/services/admin_alerts.py`,
`app/services/auth/login.py`, `app/core/task_queue.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import task_queue
from app.jobs import failures
from app.services import admin_alerts
from tests.helpers import Api
from tests.security.formation_world import _job, _sql
from tests.security.test_login_sessions import clear_limits, login

pytestmark = [pytest.mark.security, pytest.mark.api]


def _open(url: str, type_: str, entity_type: str) -> int:
    return int(_sql(url, "SELECT count(*) FROM platform_alerts WHERE type = :t AND entity_type "
                         "= :e AND status = 'OPEN'", t=type_, e=entity_type)[0][0])  # fmt: skip


def test_a_job_alerts_only_after_its_last_retry(
    migration_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import alerts  # noqa: PLC0415

    async def quiet(n: int, now: datetime) -> int:
        return 0

    monkeypatch.setattr(alerts, "tell_admins", quiet)  # the admins' notice is tested elsewhere
    name = f"probe_{uuid.uuid4().hex[:8]}"
    job = SimpleNamespace(retries_left=1, func_name=f"app.jobs.x.{name}")
    failures.alert_on_final_failure(job, None, RuntimeError, RuntimeError("x"), None)
    assert _open(migration_url, "job.failed", f"job:{name}") == 0
    job.retries_left = 0
    failures.alert_on_final_failure(job, None, RuntimeError, RuntimeError("x"), None)
    assert _open(migration_url, "job.failed", f"job:{name}") == 1
    failures.alert_on_final_failure(job, None, ValueError, ValueError("y"), None)
    assert _open(migration_url, "job.failed", f"job:{name}") == 1  # refreshed, not duplicated

    def broken(*_a: Any) -> Any:
        raise RuntimeError("database down")

    monkeypatch.setattr(failures, "_raise", broken)
    failures.alert_on_final_failure(job, None, RuntimeError, RuntimeError("x"), None)  # no raise


def test_every_queued_task_carries_the_failure_callback(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class FakeQueue:
        def __init__(self, *_a: Any, **_k: Any) -> None: ...

        def enqueue(self, *_a: Any, **kw: Any) -> Any:
            seen.update(kw)
            return SimpleNamespace(id="j1")

    monkeypatch.setattr(task_queue, "Queue", FakeQueue)
    task_queue.enqueue("auth.failed_logins", str(uuid.uuid4()))
    assert seen["on_failure"] is task_queue.ON_FAILURE


def test_a_lockout_queues_one_failed_logins_alert(
    api: Api, migration_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    queued: list[tuple[str, tuple[str, ...]]] = []
    monkeypatch.setattr(task_queue, "enqueue", lambda n, *a: queued.append((n, a)) or "j")
    user = api.seed("CLIENT")
    for _ in range(10):
        clear_limits()
        r = login(api, user.email, "wrong password entirely 99", captcha="test-bypass")
        assert r.status_code in {401, 423}
    assert queued == [("auth.failed_logins", (user.user_id,))]

    from app.services import alerts  # noqa: PLC0415

    async def quiet(n: int, now: datetime) -> int:
        return 0

    monkeypatch.setattr(alerts, "tell_admins", quiet)
    uid = uuid.UUID(user.user_id)
    assert _job(admin_alerts.failed_logins(uid, datetime.now(UTC))) == 1
    assert _job(admin_alerts.failed_logins(uid, datetime.now(UTC))) == 0
    sql = "SELECT severity::text FROM platform_alerts WHERE type = 'auth.failed_logins' "
    rows = _sql(migration_url, sql + "AND entity_id = :u", u=user.user_id)
    assert [r[0] for r in rows] == ["MEDIUM"]
