"""Queue a background task by name from the service layer (spec §15.2).

Services may not import `app.jobs` (layering), so they queue a task by its dotted path; RQ
imports it in the worker. Only the names listed here can be queued, each with its §11 limits.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from redis import Redis
from rq import Callback, Queue, Retry

from app.core.config import get_settings


@dataclass(frozen=True)
class TaskSpec:
    path: str
    queue: str
    timeout: int
    retries: int


TASKS: dict[str, TaskSpec] = {
    "formation.run": TaskSpec("app.jobs.formation_jobs.formation_run", "high", 60, 0),
    "formation.explanations": TaskSpec(
        "app.jobs.formation_jobs.formation_explanations", "default", 120, 1
    ),
    "formation.verify": TaskSpec("app.jobs.formation_jobs.formation_verify", "default", 120, 0),
    # §11: decline/expiry/leave; 60 s, one retry (D128).
    "formation.repair": TaskSpec("app.jobs.formation_jobs.formation_repair", "default", 60, 1),
    # §11: every 15 min + 30 s after changes (D165); 60 s, one retry.
    "monitoring.evaluate": TaskSpec(
        "app.jobs.workspace_jobs.monitoring_evaluate", "default", 60, 1
    ),
    # D190: the nightly reconciliation, 10 minutes, one retry.
    "ledger.verify": TaskSpec("app.jobs.money_jobs.ledger_verify_job", "low", 600, 1),
    # D214: tell the admins of a new dispute after it committed; 2 minutes, one retry.
    # D274: a sign-in lockout raises `auth.failed_logins` after the login answered.
    "auth.failed_logins": TaskSpec("app.jobs.money_jobs.failed_logins_job", "default", 30, 1),
    "dispute.notify_admins": TaskSpec("app.jobs.money_jobs.dispute_admins_job", "default", 120, 1),
    # Phase 11 (§11): idempotent per project (D232, D234); nightly and on review submit (D230).
    "reputation.update_project": TaskSpec(
        "app.jobs.reputation_jobs.update_project_job", "default", 60, 3
    ),
    # D279: the admin's recalculation of one developer (no automatic retry; an admin re-runs).
    "reputation.recalculate_one": TaskSpec(
        "app.jobs.reputation_jobs.recalculate_one_job", "default", 120, 0
    ),
    # D282: a user's data export (5 minutes, one retry).
    "export.user_data": TaskSpec("app.jobs.data_jobs.export_job", "low", 300, 1),
    # §25.9 (D389): a lawful-request export of one case; a retry rebuilds the same ZIP.
    "case.export": TaskSpec("app.jobs.evidence_jobs.export_job", "low", 600, 1),
    # D280: §19 E3 on simulated jobs (10 minutes, no retry; an admin re-runs).
    "analytics.simulate": TaskSpec("app.jobs.data_jobs.simulate_job", "low", 600, 0),
    # Phase 13 (§11; D312, D327, D331): idempotent by attempt or challenge id.
    "coding.judge": TaskSpec("app.jobs.coding_jobs.judge_job", "high", 30, 1),
    "coding.verify": TaskSpec("app.jobs.coding_jobs.verify_job", "default", 30, 1),
    "coding.similarity": TaskSpec("app.jobs.coding_jobs.similarity_job", "low", 60, 1),
    # D319: idempotent per project. The client itself waits and retries when GitHub is slow (D358);
    # these retries are for a crash of our own.
    "github.sync": TaskSpec("app.jobs.github_jobs.sync_job", "default", 120, 3),
    # Phase 14 (§25.4.4): idempotent per user and version.
    "client_trust.refresh": TaskSpec("app.jobs.client_trust_jobs.refresh_job", "default", 60, 3),
    "policy.notify": TaskSpec("app.jobs.policy_jobs.notify_job", "low", 600, 1),
    "integrity.scan": TaskSpec("app.jobs.reputation_jobs.integrity_scan_job", "low", 600, 1),
    # D263: tell the admins of a new contest after it committed, like D214's disputes.
    "review.contest_admins": TaskSpec(
        "app.jobs.reputation_jobs.contest_admins_job", "default", 120, 1
    ),
}


@lru_cache(maxsize=1)
def sync_redis() -> Redis:
    """The synchronous Redis client (RQ and the formation progress events)."""
    return Redis.from_url(get_settings().REDIS_URL, socket_connect_timeout=1, socket_timeout=5)


# §11's long jobs (D305): longer than any request-triggered task may take (TASKS caps those at
# 10 minutes), so they have their own list. Low priority, no automatic retry.
LONG_TASKS: dict[str, TaskSpec] = {
    "reputation.recalculate_all": TaskSpec(
        "app.jobs.reputation_jobs.recalculate_all_job", "low", 1800, 0
    ),
}
LONG_TASK_LIMIT_SECONDS = 1800

# D274: a job that fails after its retries raises a `job.failed` platform alert.
ON_FAILURE = Callback("app.jobs.failures.alert_on_final_failure")


def rq_job_id(name: str, *args: str) -> str:
    """A predictable RQ job id, so a recovery sweep can ask RQ whether it still holds the job
    (D477). Only for tasks queued at most once per argument (a formation run). RQ accepts only
    letters, digits, `_` and `-` in an id."""
    return "-".join((name.replace(".", "_"), *args))


def enqueue(name: str, *args: str, job_id: str | None = None) -> str:
    """Queue task `name` (from TASKS, or LONG_TASKS) with string arguments; returns the RQ id."""
    spec = TASKS[name] if name in TASKS else LONG_TASKS[name]
    job = Queue(spec.queue, connection=sync_redis()).enqueue(
        spec.path,
        *args,
        job_id=job_id,
        job_timeout=spec.timeout,
        result_ttl=3600,
        retry=Retry(max=spec.retries) if spec.retries else None,
        on_failure=ON_FAILURE,
    )
    return str(job.id)
