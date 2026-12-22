"""`services/dispute_opening.py` (§25.6.1–25.6.3; D379, D417, D419, D426): who may open what and
when, what a case holds, its first stage, who is told, and that two openings never both stand."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update

from app.core.authz import Principal
from app.core.config import Environment, get_settings
from app.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    InvalidStateTransition,
    NotFoundError,
)
from app.core.money_types import (
    DisputeCategory,
    DisputeStatus,
    EscrowStatus,
    SplitStatus,
    SubmissionDecision,
)
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, TeamMember
from app.models.identity import Notification
from app.models.money import (
    ChangesReason,
    ContributionSplit,
    Dispute,
    DisputeEvidence,
    Escrow,
    MilestoneSubmission,
    PlatformAlert,
)
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.models.workspace import ActivityEvent
from app.schemas.dispute_opening import CaseIn
from app.services import dispute_opening as opening
from app.services import dispute_stages as stages
from app.services.context import Ctx
from tests.helpers import stack_available
from tests.integration.test_ledger_db import PLATFORM, deposit, e, escrow, system_post, user
from tests.integration.test_rls_workspace import _workspace

pytestmark = pytest.mark.integration
C, S = DisputeCategory, DisputeStatus
NOW = datetime(2026, 11, 2, 4, tzinfo=UTC)  # Monday 10:00 in Dhaka
THURSDAY = datetime(2026, 11, 5, 4, tzinfo=UTC)
DAY = timedelta(days=1)
TEXT = "The stock export was agreed as CSV and the request now asks for a full PDF report."
STARTED: list[uuid.UUID] = []


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def system() -> Any:
    return open_session(DbContext.system(), job=True)


@pytest.fixture(autouse=True)
async def _end_started_projects() -> Any:
    """A project a test started never stays for the jobs of another test (its money is made by
    hand, so nothing may try to release it)."""
    yield
    async with system() as db:
        await db.execute(
            update(Project).where(Project.id.in_(list(STARTED))).values(
                status=ProjectStatus.CANCELLED, cancelled_at=NOW, on_hold_since=None,
                cancel_reason="Test clean-up.")
        )  # fmt: skip
        await db.commit()
    STARTED.clear()


async def _change(model: Any, where: Any, **values: Any) -> None:
    async with system() as db:
        await db.execute(update(model).where(where).values(**values))
        await db.commit()


async def world(
    *, milestone: MilestoneStatus = MilestoneStatus.SUBMITTED, funded: bool = True,
    sent: datetime | None = NOW - DAY, decision: SubmissionDecision = SubmissionDecision.PENDING,
    project: ProjectStatus = ProjectStatus.IN_PROGRESS, second_member: bool = False,
    ready_at: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """The workspace with its project started and `m2` in the given state."""
    w = await _workspace()
    STARTED.append(w["pid"])
    if funded:  # funded through the ledger, so the escrow row matches its posting (invariant 3)
        await deposit(w["client"], 2_400_000)
        await system_post("ESCROW_FUND", "milestone", w["m2"], [
            e(user(w["client"]), -2_400_000), e(PLATFORM, 120_000),
            e(escrow(w["m2"]), 2_280_000)], idem=f"fund:{w['m2']}")  # fmt: skip
    async with system() as db:
        await db.execute(update(Project).where(Project.id == w["pid"]).values(status=project))
        await db.execute(
            update(Milestone).where(Milestone.id == w["m2"]).values(
                status=milestone, ready_at=ready_at,
                auto_approve_at=sent + 5 * DAY if sent and milestone.value == "SUBMITTED" else None)
        )  # fmt: skip
        if second_member:
            await db.execute(
                update(TeamMember).where(TeamMember.team_id == w["team"],
                                         TeamMember.developer_id == w["dev_b"])
                .values(status=MemberStatus.ACTIVE, joined_at=NOW - 20 * DAY)
            )  # fmt: skip
        if funded:
            db.add(Escrow(project_id=w["pid"], milestone_id=w["m2"], gross_paisa=2_400_000,
                          fee_paisa=120_000, amount_paisa=2_280_000, status=EscrowStatus.FUNDED,
                          funded_at=NOW - 9 * DAY))  # fmt: skip
        if sent is not None:
            final = decision is not SubmissionDecision.PENDING
            db.add(MilestoneSubmission(
                project_id=w["pid"], milestone_id=w["m2"], round=1, submitted_by=w["dev_a"],
                description="Round one.", submitted_at=sent, auto_approve_at=sent + 5 * DAY,
                decision=decision, decided_at=sent + DAY if final else None,
                decided_by=w["client"] if final else None,
                reason=ChangesReason.INCOMPLETE if final else None,
                comment="The import is missing." if final else None))  # fmt: skip
        await db.commit()
    return w


def body(w: dict[str, Any], category: DisputeCategory, wish: str = "OTHER", **extra: Any) -> CaseIn:
    return CaseIn.model_validate({
        "category": category.value, "project_id": w["pid"], "description": TEXT,
        "events": [{"date": date(2026, 11, 1), "text": "The request arrived"}],
        "requested_outcome": wish,
        "requested_text": "Please look at it" if wish == "OTHER" else None, **extra,
    })  # fmt: skip


async def open_as(uid: uuid.UUID, form: CaseIn, *, role: str = "", now: datetime = NOW) -> Dispute:
    principal = Principal(
        user_id=uid, role=role or "DEVELOPER", status="ACTIVE", session_id=uuid.uuid4(),
        totp_verified=False, step_up_until=None,
    )  # fmt: skip
    async with system() as db:
        ctx = Ctx(db=db, settings=get_settings(), principal=principal, now=now)
        did = await opening.open_case(ctx, form)
        d = await stages.load(db, did)
        db.expunge(d)
        return d


async def _one(model: Any, *where: Any) -> Any:
    async with system() as db:
        row = await db.scalar(select(model).where(*where))
        if row is not None:
            db.expunge(row)
        return row


async def _count(model: Any, *where: Any) -> int:
    async with system() as db:
        return int(await db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


async def _held(w: dict[str, Any]) -> tuple[str, str, str | None]:
    m = await _one(Milestone, Milestone.id == w["m2"])
    e = await _one(Escrow, Escrow.milestone_id == w["m2"])
    s = await _one(MilestoneSubmission, MilestoneSubmission.milestone_id == w["m2"])
    return m.status.value, e.status.value, s.decision.value if s else None


# --------------------------------------------------------------------------- what opens


async def test_a_scope_case_starts_in_direct_resolution_and_holds_nothing() -> None:
    w = await world()
    form = body(w, C.SCOPE, "REVISED_SCOPE", milestone_id=w["m2"])
    d = await open_as(w["dev_a"], form)
    assert (d.status, d.stage_deadline, d.process_version) == (S.NEGOTIATION, THURSDAY, 2)
    assert (d.opened_by, d.respondent_id, d.claim) == (w["dev_a"], w["client"], TEXT)
    assert d.events == [{"date": "2026-11-01", "text": "The request arrived"}]
    assert d.sha256 is not None
    assert await _held(w) == ("SUBMITTED", "FUNDED", "PENDING")
    assert await _count(DisputeEvidence, DisputeEvidence.dispute_id == d.id) >= 5
    told = Notification.link_path == stages.link(d.id)
    assert await _count(Notification, told, Notification.user_id == w["client"]) == 1
    assert await _count(Notification, told, Notification.user_id == w["dev_a"]) == 0


async def test_a_deliverable_case_holds_the_milestone_and_its_money() -> None:
    w = await world(second_member=True)
    form = body(w, C.MILESTONE_QUALITY, "REFUND", milestone_id=w["m2"])
    d = await open_as(w["client"], form, role="CLIENT")
    assert (d.status, d.respondent_id) == (S.NEGOTIATION, w["dev_a"])
    assert await _held(w) == ("DISPUTED", "FROZEN", "DISPUTED")
    note = await _one(
        Notification, Notification.link_path == stages.link(d.id),
        Notification.user_id == w["dev_b"],
    )  # fmt: skip
    assert "waits until the dispute ends" in note.body


async def test_a_case_about_a_change_request_leaves_the_clients_answer_as_it_is() -> None:
    w = await world(
        milestone=MilestoneStatus.CHANGES_REQUESTED, decision=SubmissionDecision.CHANGES
    )
    form = body(w, C.PAYMENT, "RELEASE_FULL", milestone_id=w["m2"])
    await open_as(w["dev_a"], form)
    assert await _held(w) == ("DISPUTED", "FROZEN", "CHANGES")


async def test_a_late_review_can_be_disputed_only_after_its_period() -> None:
    w = await world(sent=NOW - 5 * DAY)
    form = body(w, C.PAYMENT, "RELEASE_FULL", milestone_id=w["m2"])
    with pytest.raises(InvalidStateTransition, match="has until"):
        await open_as(w["dev_a"], form)
    await open_as(w["dev_a"], form, now=NOW + timedelta(seconds=1))
    assert await _held(w) == ("DISPUTED", "FROZEN", "DISPUTED")


async def test_a_milestone_left_unfunded_can_be_disputed_and_nothing_is_held() -> None:
    w = await world(milestone=MilestoneStatus.PLANNED, funded=False, sent=None,
                    ready_at=NOW - 3 * DAY)  # fmt: skip
    form = body(w, C.PAYMENT, "FUND_BY", milestone_id=w["m2"])
    with pytest.raises(InvalidStateTransition, match="to fund it"):
        await open_as(w["dev_a"], form)
    d = await open_as(w["dev_a"], form, now=NOW + timedelta(seconds=1))
    assert d.status is S.NEGOTIATION
    assert (await _one(Milestone, Milestone.id == w["m2"])).status is MilestoneStatus.PLANNED


async def test_a_threat_skips_direct_resolution_and_alerts_the_admins() -> None:
    w = await world()
    d = await open_as(w["dev_a"], body(w, C.COMMUNICATION, "MEASURE", serious=True))
    assert d.status is S.EVIDENCE
    alert = await _one(PlatformAlert, PlatformAlert.entity_id == d.id)
    assert (alert.type, alert.severity.value) == ("dispute.serious", "HIGH")


async def test_a_member_left_case_pauses_the_project() -> None:
    w = await world()
    d = await open_as(w["client"], body(w, C.MEMBER_LEFT, respondent_id=w["dev_b"]), role="CLIENT")
    assert (d.status, d.subject_user_id, d.blocking) == (S.EVIDENCE, w["dev_b"], True)
    assert (await _one(Project, Project.id == w["pid"])).status is ProjectStatus.ON_HOLD


async def test_a_member_objects_to_the_proposed_split() -> None:
    w = await world(second_member=True)
    async with system() as db:
        active = TeamMember.status == MemberStatus.ACTIVE
        ids = list(
            await db.scalars(select(TeamMember.id).where(TeamMember.team_id == w["team"], active))
        )
        shares = {str(i): 10_000 // len(ids) for i in ids}
        db.add(ContributionSplit(project_id=w["pid"], milestone_id=w["m2"], proposed_by=w["dev_a"],
                                 members=ids, shares=shares, status=SplitStatus.PROPOSED,
                                 deadline_at=NOW + DAY))  # fmt: skip
        await db.commit()
    form = body(w, C.PAYMENT_SPLIT, "NEW_SPLIT", milestone_id=w["m2"])
    with pytest.raises(ForbiddenError):  # the lead proposes; it isn't theirs to object to
        await open_as(w["dev_a"], form)
    d = await open_as(w["dev_b"], form)
    assert d.respondent_id == w["dev_a"]
    assert await _held(w) == ("SUBMITTED", "FROZEN", "PENDING")  # the review goes on (D187)
    row = await _one(ContributionSplit, ContributionSplit.milestone_id == w["m2"])
    assert (row.status, row.deadline_at) == (SplitStatus.DISPUTED, None)


# --------------------------------------------------------------------------- what is refused


async def test_only_people_of_the_project_open_and_answer_a_case() -> None:
    w = await world()
    for stranger in (w["outsider"], w["dev_b"]):  # someone who left has no place in it any more
        with pytest.raises(NotFoundError):
            await open_as(stranger, body(w, C.COMMUNICATION, "MEASURE"))
    with pytest.raises(ForbiddenError):
        await open_as(w["dev_a"], body(w, C.DEADLINE, "EXTENSION"))
    with pytest.raises(DomainError) as refused:
        await open_as(w["dev_a"], body(w, C.SCOPE, "EXTENSION", respondent_id=w["outsider"]))
    assert "respondent_id" in (refused.value.fields or {})


async def test_the_form_asks_who_when_more_than_one_person_fits() -> None:
    w = await world(second_member=True)
    with pytest.raises(DomainError, match="Choose who"):
        await open_as(w["dev_a"], body(w, C.COMMUNICATION, "MEASURE"))
    d = await open_as(w["dev_a"], body(w, C.COMMUNICATION, "MEASURE", respondent_id=w["dev_b"]))
    assert d.respondent_id == w["dev_b"]


async def test_another_projects_milestone_task_and_file_are_not_found() -> None:
    w, other = await world(), await _workspace()
    for extra in ({"milestone_id": other["m1"]}, {"task_id": other["task"]}):
        with pytest.raises(NotFoundError):
            await open_as(w["dev_a"], body(w, C.SCOPE, "EXTENSION", **extra))
    with pytest.raises(DomainError, match="files of this project"):
        await open_as(w["dev_a"], body(w, C.SCOPE, "EXTENSION", file_ids=[uuid.uuid4()]))


async def test_an_event_cannot_be_in_the_future() -> None:
    w = await world()
    late = [{"date": date(2026, 11, 3), "text": "Tomorrow"}]
    with pytest.raises(DomainError, match="future"):
        await open_as(w["dev_a"], body(w, C.SCOPE, "EXTENSION", events=late))


async def test_a_paused_project_takes_no_deadline_case() -> None:
    w = await world(project=ProjectStatus.ON_HOLD)
    with pytest.raises(InvalidStateTransition, match="paused"):
        await open_as(w["client"], body(w, C.DEADLINE, "EXTENSION"), role="CLIENT")


# --------------------------------------------------------------------------- one at a time


async def test_a_case_that_holds_nothing_never_blocks_a_claim_on_the_money() -> None:
    """D426: otherwise the lead could open a scope case first and let the work approve itself."""
    w = await world()
    await open_as(w["dev_a"], body(w, C.SCOPE, "EXTENSION", milestone_id=w["m2"]))
    form = body(w, C.MILESTONE_QUALITY, "REFUND", milestone_id=w["m2"])
    await open_as(w["client"], form, role="CLIENT")
    assert await _held(w) == ("DISPUTED", "FROZEN", "DISPUTED")
    await open_as(w["dev_a"], body(w, C.SCOPE, "EXTENSION", milestone_id=w["m2"]))


async def test_two_openings_at_once_leave_one_case() -> None:
    w = await world()
    form = body(w, C.MILESTONE_QUALITY, "REFUND", milestone_id=w["m2"])
    results = await asyncio.gather(
        *(open_as(w["client"], form, role="CLIENT") for _ in range(2)), return_exceptions=True
    )
    assert sorted(isinstance(r, DomainError) for r in results) == [False, True]
    assert await _count(Dispute, Dispute.milestone_id == w["m2"]) == 1


# --------------------------------------------------------------------------- abandonment


async def _act(w: dict[str, Any], who: uuid.UUID, kind: str, at: datetime) -> None:
    async with system() as db:
        db.add(ActivityEvent(project_id=w["pid"], actor_id=who, type=kind, entity_type="TASK",
                             entity_id=w["task"], data={}, at=at))  # fmt: skip
        await db.commit()


LATER = NOW + 400 * DAY  # after every row the workspace fixture wrote with today's clock


async def test_a_silent_member_can_be_reported_after_seven_days_to_the_second() -> None:
    w = await world(second_member=True)
    await _act(w, w["dev_b"], "task.moved", LATER)
    form = body(w, C.ABANDONMENT, "HANDOVER", respondent_id=w["dev_b"])
    with pytest.raises(DomainError) as early:
        await open_as(w["dev_a"], form, now=LATER + 7 * DAY - timedelta(seconds=1))
    assert early.value.code is ErrorCode.NOT_INACTIVE
    assert (early.value.fields or {})["last_active_at"] == LATER.isoformat()
    d = await open_as(w["dev_a"], form, now=LATER + 7 * DAY)
    assert (d.status, d.respondent_id) == (S.EVIDENCE, w["dev_b"])


async def test_a_client_is_absent_only_while_something_waits_for_them() -> None:
    w = await world(milestone=MilestoneStatus.ACTIVE, sent=None)
    form = body(w, C.ABANDONMENT, "TERMINATION", respondent_id=w["client"])
    with pytest.raises(DomainError, match="Nothing in this project is waiting"):
        await open_as(w["dev_a"], form, now=LATER)
    await _change(Milestone, Milestone.id == w["m1"], status=MilestoneStatus.PLANNED,
                  ready_at=LATER)  # fmt: skip
    with pytest.raises(DomainError, match="active, or could last act"):
        await open_as(w["dev_a"], form, now=LATER + 6 * DAY)
    d = await open_as(w["dev_a"], form, now=LATER + 7 * DAY)
    assert d.respondent_id == w["client"]


async def test_time_in_a_paused_project_does_not_count_as_absence() -> None:
    w = await world(second_member=True)
    await _act(w, w["dev_b"], "task.moved", LATER)
    await _change(Project, Project.id == w["pid"], status=ProjectStatus.ON_HOLD,
                  on_hold_since=LATER + 2 * DAY)  # fmt: skip
    form = body(w, C.ABANDONMENT, "HANDOVER", respondent_id=w["dev_b"])
    with pytest.raises(DomainError) as paused:
        await open_as(w["dev_a"], form, now=LATER + 30 * DAY)
    assert paused.value.code is ErrorCode.NOT_INACTIVE
    await _act(w, w["client"], "project.resumed", LATER + 30 * DAY)
    await _change(Project, Project.id == w["pid"], status=ProjectStatus.IN_PROGRESS,
                  on_hold_since=None)  # fmt: skip
    with pytest.raises(DomainError):
        await open_as(w["dev_a"], form, now=LATER + 36 * DAY)
    await open_as(w["dev_a"], form, now=LATER + 37 * DAY)
