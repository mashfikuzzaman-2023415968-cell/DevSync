"""`scripts/phase14_check.py` fails on what it guards (§25.16; D445): a decision changed after it
was sealed, a notice that names a reporter to the person reported, and a sanction with no audit
entry by its admin; and passes on the honest rows. Each change is put back, because the gate runs
the same check on this database after the suite."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, update

from app.core.config import Environment
from app.core.fair_work_types import SanctionKind, SanctionStatus
from app.models.fair_work import DisputeDecision, Report, UserSanction
from app.models.identity import Notification
from app.models.money import Dispute
from app.models.projects import Project, ProjectStatus
from scripts import phase14_check as check
from tests.helpers import stack_available
from tests.integration.test_dispute_process import (
    NOW,
    STARTED,
    decide,
    get,
    in_review,
    system,
    world,
)
from tests.integration.test_rls_bids import make_user
from tests.security.formation_world import _sql

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


@pytest.fixture(autouse=True)
async def _leave_nothing_running() -> Any:
    """As in test_dispute_process: no case here is due for another test's clock."""
    yield
    async with system() as db:
        mine = Dispute.project_id.in_(list(STARTED))
        far = datetime(2099, 1, 1, tzinfo=UTC)
        await db.execute(update(Dispute).where(mine, Dispute.stage_deadline.is_not(None))
                         .values(stage_deadline=far))  # fmt: skip
        await db.execute(
            update(Project).where(Project.id.in_(list(STARTED)), Project.cancelled_at.is_(None))
            .values(status=ProjectStatus.CANCELLED, cancelled_at=NOW, on_hold_since=None,
                    cancel_reason="Test clean-up.")
        )  # fmt: skip
        await db.commit()
    STARTED.clear()


async def _decided() -> DisputeDecision:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="PARTIAL", release_bp=5000)
    async with system() as db:
        row_id = await db.scalar(
            select(DisputeDecision.id).where(DisputeDecision.dispute_id == did)
        )
    assert row_id is not None
    decision: DisputeDecision = await get(DisputeDecision, row_id)
    return decision


async def test_a_decision_changed_after_sealing_fails(migration_url: str) -> None:
    row = await _decided()
    async with system() as db:
        await check._sealed(db)  # honest rows pass
        assert await check._audited(db) >= 1
    _sql(migration_url, "ALTER TABLE dispute_decisions DISABLE TRIGGER USER")
    try:
        _sql(migration_url, "UPDATE dispute_decisions SET findings = 'Nothing was missing.' "
                            "WHERE id = :i", i=row.id)  # fmt: skip
        async with system() as db:
            with pytest.raises(check.CheckFailedError, match="no longer matches its sealed hash"):
                await check._sealed(db)
    finally:
        _sql(migration_url, "UPDATE dispute_decisions SET findings = :f WHERE id = :i",
             f=row.findings, i=row.id)  # fmt: skip
        _sql(migration_url, "ALTER TABLE dispute_decisions ENABLE TRIGGER USER")
    async with system() as db:
        await check._sealed(db)  # back as it was


async def test_a_sanction_without_its_admins_audit_entry_fails(migration_url: str) -> None:
    """A sanction written around the service (no `user.sanction` entry) is caught. The audit log
    itself is never touched: switching its triggers off could break the hash chain."""
    admin, user = await make_user("ADMIN"), await make_user("DEVELOPER")
    row = uuid.uuid4()
    async with system() as db:
        db.add(UserSanction(
            id=row, user_id=user, kind=SanctionKind.FORMAL_WARNING, scopes=[], starts_at=NOW,
            reason="Written straight into the table, so no audit entry exists for it at all.",
            policy_sections=["10.4"], factors={}, source="DIRECT", decided_by=admin,
            status=SanctionStatus.ACTIVE, created_at=NOW,
        ))  # fmt: skip
        await db.commit()
    try:
        async with system() as db:
            with pytest.raises(check.CheckFailedError, match="no audit entry by the admin"):
                await check._audited(db)
    finally:  # the table is append-only: its guard is off only for this one delete
        _sql(migration_url, "ALTER TABLE user_sanctions DISABLE TRIGGER USER")
        try:
            _sql(migration_url, "DELETE FROM user_sanctions WHERE id = :i", i=row)
        finally:
            _sql(migration_url, "ALTER TABLE user_sanctions ENABLE TRIGGER USER")


async def test_a_notice_that_names_the_reporter_fails(migration_url: str) -> None:
    reporter, target = await make_user("DEVELOPER"), await make_user("CLIENT")
    names = _sql(migration_url, "SELECT display_name FROM users WHERE id = :u", u=reporter)
    async with system() as db:
        db.add(Report(reporter_id=reporter, target_type="USER", target_id=target,
                      target_user_id=target, category="OTHER",
                      description="Asked to be paid outside the platform."))  # fmt: skip
        await db.commit()
        assert await check._anonymous(db) >= 1  # a neutral record passes
    notice = uuid.uuid4()
    async with system() as db:
        db.add(Notification(id=notice, user_id=target, type="REPORT_OUTCOME", title="A report",
                            body=f"{names[0][0]} reported you."))  # fmt: skip
        await db.commit()
    try:
        async with system() as db:
            with pytest.raises(check.CheckFailedError, match="names the reporter"):
                await check._anonymous(db)
    finally:
        _sql(migration_url, "DELETE FROM notifications WHERE id = :i", i=notice)
    async with system() as db:
        await check._anonymous(db)


async def test_the_policy_pages_answer_signed_out() -> None:
    assert check._public_pages() == 7
