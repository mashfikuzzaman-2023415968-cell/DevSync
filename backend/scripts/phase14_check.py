"""`scripts/phase14_check.py`: the Phase 14 gate's database check (spec §25.16; D395, D445).

    python scripts/phase14_check.py --tested   # after the tests and the E2E
    python scripts/phase14_check.py --seeded   # after the stage-3 seed is loaded

Both: the audit hash chain verifies; every decision and appeal record still matches its sealed
hash; every admin write of Phase 14 (decisions, appeal decisions, sanctions, policy drafts and
publications, handled reports) has its audit entry by that admin; nothing a report's target was
told names the reporter; the policy pages answer signed out; exactly one version of each policy
is in effect (no test published one that became current, §25.16 "Shared test database rule").
`--tested` also needs at least one decision and one decided appeal. `--seeded` also checks that
every seeded user has accepted the current versions, every project that started has an accepted
(or legacy) agreement, every client's stored payment counts equal the pure function's, and that
there is a case in each of the five stages.
Read-only, as SYSTEM. Prints `phase14-check: PASS …` or `phase14-check: FAIL …` (exit 1).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, or_, select

from app.algorithms import client_payments as cp
from app.core.audit import verify_chain
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.fair_work_types import PolicyKind
from app.core.money_types import DisputeStatus
from app.db.context import DbContext
from app.db.session import open_session
from app.main import create_app
from app.models.agreements import ProjectAgreement
from app.models.fair_work import Appeal, DisputeDecision, Report, UserSanction
from app.models.foundation import AuditLog
from app.models.identity import Notification, User, UserStatus
from app.models.money import Dispute, Escrow
from app.models.policies import PolicyDocument
from app.models.projects import Project, ProjectStatus
from app.models.reviews import ClientReputation
from app.services import case_records, client_trust, platform_settings, policies

RUNNING = (
    ProjectStatus.IN_PROGRESS,
    ProjectStatus.ON_HOLD,
    ProjectStatus.REVIEW_WINDOW,
    ProjectStatus.COMPLETED,
)
FIVE_STAGES = {
    DisputeStatus.NEGOTIATION,
    DisputeStatus.EVIDENCE,
    DisputeStatus.UNDER_REVIEW,
    DisputeStatus.APPEAL_WINDOW,
    DisputeStatus.APPEALED,
}
Q4 = Decimal("0.0001")


class CheckFailedError(Exception):
    """One check failed; the message says which and why."""


async def _sealed(db: Any) -> tuple[int, int]:
    """Every decision and appeal still matches its hash: (decisions, decided appeals)."""
    decisions = list(await db.scalars(select(DisputeDecision)))
    appeals = list(await db.scalars(select(Appeal)))
    for row in [*decisions, *appeals]:
        if case_records.verify(row) is False:
            raise CheckFailedError(
                f"{type(row).__name__} {row.id} no longer matches its sealed hash"
            )
    return len(decisions), sum(1 for a in appeals if a.decided_at is not None)


async def _audited(db: Any) -> int:
    """Each admin write of Phase 14 has its audit entry, written as that admin."""

    async def entry(action: str | tuple[str, ...], entity: Any, actor: Any) -> bool:
        names = (action,) if isinstance(action, str) else action
        found = await db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action.in_(names), AuditLog.entity_id == str(entity),
            AuditLog.actor_id == actor))  # fmt: skip
        return bool(found)

    checked = 0
    for d in await db.scalars(select(DisputeDecision)):
        if not await entry(
            ("dispute.decision", "dispute.appeal_decision"), d.dispute_id, d.decided_by
        ):
            raise CheckFailedError(f"decision {d.id} has no audit entry by the admin who made it")
        checked += 1
    for s in await db.scalars(select(UserSanction).where(UserSanction.decided_by.is_not(None))):
        if not await entry("user.sanction", s.user_id, s.decided_by):
            raise CheckFailedError(f"sanction {s.id} has no audit entry by the admin who issued it")
        checked += 1
    for doc in await db.scalars(
        select(PolicyDocument).where(PolicyDocument.created_by.is_not(None))
    ):
        names = ("policy.drafted", "policy.published")
        if not await entry(names, doc.id, doc.created_by):
            raise CheckFailedError(f"policy draft {doc.kind} v{doc.version} has no audit entry")
        checked += 1
    for r in await db.scalars(select(Report).where(Report.status.in_(("ACTIONED", "NO_ACTION")))):
        if not await db.scalar(select(func.count()).select_from(AuditLog).where(
                AuditLog.action == "report.handled", AuditLog.entity_id == str(r.id),
                AuditLog.actor_id.is_not(None))):  # fmt: skip
            raise CheckFailedError(f"report {r.id} was handled without an audit entry")
        checked += 1
    return checked


async def _anonymous(db: Any) -> int:
    """Nothing the target of a report was sent names or identifies the reporter (§25.8)."""
    reports = (await db.execute(select(Report.id, Report.reporter_id, Report.target_user_id))).all()
    for report_id, reporter_id, target_id in reports:
        reporter = await db.get(User, reporter_id)
        marks = [str(reporter_id), str(report_id)]
        if reporter is not None:
            marks += [reporter.email, reporter.display_name]
        told = (await db.execute(
            select(Notification.title, Notification.body, Notification.link_path)
            .where(Notification.user_id == target_id))).all()  # fmt: skip
        for title, body, link in told:
            text = f"{title}\n{body}\n{link or ''}"
            hit = next((m for m in marks if m and m in text), None)
            if hit is not None:
                raise CheckFailedError(
                    f"a notice to the target of report {report_id} names the reporter"
                )
    return len(reports)


async def _one_current(db: Any) -> str:
    """Exactly one version of each policy is in effect, and it is v1 unless a person published
    a later one outside the tests (a test only ever schedules versions years ahead)."""
    current = await policies.current_versions(db, get_clock().now())
    missing = sorted(k.value for k in PolicyKind if k not in current)
    if missing:
        raise CheckFailedError(f"no version in effect for {missing}")
    published = (await db.execute(
        select(PolicyDocument.kind, func.count()).where(
            PolicyDocument.status == "PUBLISHED", policies.in_force(get_clock().now()))
        .group_by(PolicyDocument.kind)
    )).all()  # fmt: skip
    later = {str(k.value if hasattr(k, "value") else k): n for k, n in published if n > 1}
    if later:
        raise CheckFailedError(f"more than one published version is in effect: {later}")
    return ", ".join(f"{k.value} v{v}" for k, v in sorted(current.items()))


def _public_pages() -> int:
    """The policy pages answer without a session (§25.2): list, each kind, each download."""
    paths = ["/api/v1/policies"]
    for kind in PolicyKind:
        paths += [f"/api/v1/policies/{kind.value}",
                  f"/api/v1/policies/{kind.value}/versions/1/download"]  # fmt: skip
    logging.disable(logging.INFO)  # the request log lines would bury the verdict
    with TestClient(create_app(get_settings()), raise_server_exceptions=False) as client:
        for path in paths:
            r = client.get(path)
            if r.status_code != 200:
                raise CheckFailedError(f"GET {path} signed out answered {r.status_code}")
    return len(paths)


async def _seed_only(db: Any) -> str:
    """Acceptances, agreements, client counts and the five stages on the stage-3 seed."""
    now = get_clock().now()
    users = list(await db.scalars(select(User.id).where(User.status == UserStatus.ACTIVE)))
    missing = [u for u in users if not await policies.is_satisfied(db, u, now)]
    if missing:
        raise CheckFailedError(
            f"{len(missing)} seeded user(s) haven't accepted the current policies"
        )
    started = list(await db.scalars(select(Project.id).where(or_(
        Project.status.in_(RUNNING),
        (Project.status == ProjectStatus.CANCELLED)
        & Project.id.in_(select(Escrow.project_id)),  # money moved: it had started
    ))))  # fmt: skip
    for pid in started:
        ok = await db.scalar(select(func.count()).select_from(ProjectAgreement).where(
            ProjectAgreement.project_id == pid, ProjectAgreement.status == "ACCEPTED"))  # fmt: skip
        if not ok:
            raise CheckFailedError(f"project {pid} started without an accepted agreement")
    _version, settings = await platform_settings.get_active(db)
    clients = list(await db.scalars(select(ClientReputation)))
    for row in clients:
        projects = list(await db.scalars(
            select(Project).where(Project.client_id == row.client_id,
                                  Project.status.in_(client_trust.STARTED))
            .order_by(Project.created_at, Project.id)))  # fmt: skip
        at = row.last_computed_at or now
        records = [r for rows in (await client_trust.records_of(db, row.client_id, projects, at))
                   .values() for _m, r in rows]  # fmt: skip
        c = cp.counts(records)
        rate = cp.reliability(c, settings.client.min_records_for_rate)
        want = (
            c.on_time,
            c.late,
            c.pending,
            c.disputed,
            c.resolved,
            (Decimal(rate.numerator) / rate.denominator).quantize(Q4) if rate else None,
        )
        have = (row.pay_on_time, row.pay_late, row.pay_pending, row.pay_disputed,
                row.pay_resolved, row.on_time_approval_rate)  # fmt: skip
        if want != have:
            raise CheckFailedError(
                f"client {row.client_id}: stored {have}, the pure function gives {want}"
            )
    stages = set(await db.scalars(select(Dispute.status).where(Dispute.process_version == 2)))
    if not stages >= FIVE_STAGES:
        missing_stages = sorted(s.value for s in FIVE_STAGES - stages)
        raise CheckFailedError(f"the seed has no case in {missing_stages}")
    return (f"{len(users)} users accepted; {len(started)} started projects agreed; "
            f"{len(clients)} client summaries match; a case in each stage")  # fmt: skip


async def check(*, seeded: bool) -> str:
    async with open_session(DbContext.system(), job=True) as db:
        broken = await verify_chain(db)
        if broken is not None:
            raise CheckFailedError(f"the audit chain breaks at entry {broken}")
        rows = int(await db.scalar(select(func.count()).select_from(AuditLog)) or 0)
        decisions, decided_appeals = await _sealed(db)
        if not seeded and (decisions == 0 or decided_appeals == 0):
            raise CheckFailedError(
                "no decision or no decided appeal: run after the tests and the E2E"
            )
        audited = await _audited(db)
        reports = await _anonymous(db)
        current = await _one_current(db)
        extra = await _seed_only(db) if seeded else ""
    pages = _public_pages()
    parts = [f"audit chain intact ({rows} rows)", f"{decisions} decisions and {decided_appeals} "
             f"appeals sealed", f"{audited} admin writes audited", f"{reports} reports anonymous",
             f"in effect: {current}", f"{pages} policy pages public"]  # fmt: skip
    return "; ".join([*parts, *([extra] if extra else [])])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--tested", action="store_true")
    mode.add_argument("--seeded", action="store_true")
    args = parser.parse_args()
    try:
        what = asyncio.run(check(seeded=args.seeded))
    except CheckFailedError as e:
        print(f"phase14-check: FAIL {e}")
        return 1
    print(f"phase14-check: PASS {what}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
