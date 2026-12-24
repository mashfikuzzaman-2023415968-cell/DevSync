"""Offers, decisions, held results and appeals over real ledger money (§25.6.3; D381–D385, D406,
D407, D413, D414, D419, D425): what each result does, that it does it once, and who may order it."""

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
    DisputeStatus,
    EscrowStatus,
    SplitStatus,
    SubmissionDecision,
)
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import DisputeDecision, DisputeInfoRequest, SettlementOffer
from app.models.formation import MemberStatus, TeamMember
from app.models.identity import Notification, User
from app.models.money import (
    ChangesReason,
    ContributionSplit,
    Dispute,
    Escrow,
    MilestoneSubmission,
    PlatformAlert,
)
from app.models.projects import Milestone, MilestoneStatus, Project, ProjectStatus
from app.schemas.dispute_opening import CaseIn
from app.schemas.dispute_process import (
    CHECKS,
    AppealDecisionIn,
    AppealIn,
    CaseDecisionIn,
    InfoRequestIn,
    MisconductIn,
    OfferIn,
)
from app.schemas.disputes import OutcomeIn
from app.services import appeals, disputes
from app.services import dispute_decisions as decisions
from app.services import dispute_investigation as cases
from app.services import dispute_offers as offers
from app.services import dispute_opening as opening
from app.services import dispute_stages as stages
from app.services.context import Ctx
from tests.helpers import stack_available
from tests.integration.test_ledger_db import (
    assert_ledger_invariants,
    balance_of,
    escrow,
    funded_world,
    user,
)
from tests.integration.test_rls_bids import make_user
from tests.security.sanction_world import sanction

pytestmark = pytest.mark.integration
S = DisputeStatus
NOW = datetime(2026, 11, 2, 4, tzinfo=UTC)  # Monday 10:00 in Dhaka
HOUR, DAY, SECOND = timedelta(hours=1), timedelta(days=1), timedelta(seconds=1)
HELD = 2_280_000  # M2's escrow (§9.12.1)
TEXT = "The import screen misses the two file types the agreement lists for this milestone."
WHY = "The records show what was agreed, what was delivered and what is still missing from it."
STARTED: list[uuid.UUID] = []


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def system() -> Any:
    return open_session(DbContext.system(), job=True)


@pytest.fixture(autouse=True)
async def _leave_nothing_running() -> Any:
    """No case of a test is due for another test's clock, and no project of one is still open."""
    yield
    async with system() as db:
        mine = Dispute.project_id.in_(list(STARTED))
        await db.execute(update(Dispute).where(mine, Dispute.stage_deadline.is_not(None)).values(
            stage_deadline=datetime(2099, 1, 1, tzinfo=UTC)))  # fmt: skip
        await db.execute(
            update(Project).where(Project.id.in_(list(STARTED)), Project.cancelled_at.is_(None))
            .values(status=ProjectStatus.CANCELLED, cancelled_at=NOW, on_hold_since=None,
                    cancel_reason="Test clean-up.")
        )  # fmt: skip
        await db.commit()
    STARTED.clear()


# --------------------------------------------------------------------------- the world


def ctx(uid: uuid.UUID, role: str, now: datetime = NOW) -> Ctx:
    principal = Principal(
        user_id=uid, role=role, status="ACTIVE", session_id=uuid.uuid4(),
        totp_verified=role == "ADMIN", step_up_until=now + HOUR if role == "ADMIN" else None,
    )  # fmt: skip
    return Ctx(db=None, settings=get_settings(), principal=principal, now=now)  # type: ignore[arg-type]


async def senior_admin() -> uuid.UUID:
    uid = await make_user("ADMIN")
    async with system() as db:
        await db.execute(update(User).where(User.id == uid).values(admin_senior=True))
        await db.commit()
    return uid


async def world(*, answered: bool = False, proposed: bool = False) -> dict[str, Any]:
    """§9.12.1's M2 with its money, handed in; `answered`: the client asked for changes;
    `proposed`: the split is still a proposal (objectable)."""
    w = await funded_world(with_bonus=False)
    STARTED.append(w["pid"])
    async with system() as db:
        await db.execute(update(Project).where(Project.id == w["pid"]).values(
            status=ProjectStatus.IN_PROGRESS))  # fmt: skip
        for member, lead in ((w["member_a"], True), (w["member_b"], False)):
            await db.execute(update(TeamMember).where(TeamMember.id == member).values(
                status=MemberStatus.ACTIVE, is_lead=lead, joined_at=NOW - 30 * DAY))  # fmt: skip
        db.add(Escrow(project_id=w["pid"], milestone_id=w["m2"], gross_paisa=2_400_000,
                      fee_paisa=120_000, amount_paisa=HELD, status=EscrowStatus.FUNDED,
                      funded_at=NOW - 9 * DAY))  # fmt: skip
        db.add(ContributionSplit(
            project_id=w["pid"], milestone_id=w["m2"], proposed_by=w["dev_a"],
            members=[w["member_a"], w["member_b"]],
            status=SplitStatus.PROPOSED if proposed else SplitStatus.AGREED,
            deadline_at=NOW + DAY if proposed else None,
            shares={str(w["member_a"]): 6000, str(w["member_b"]): 4000}))  # fmt: skip
        state = MilestoneStatus.CHANGES_REQUESTED if answered else MilestoneStatus.SUBMITTED
        await db.execute(update(Milestone).where(Milestone.id == w["m2"]).values(
            status=state, revision_count=int(answered),
            auto_approve_at=None if answered else NOW + 4 * DAY))  # fmt: skip
        db.add(MilestoneSubmission(
            project_id=w["pid"], milestone_id=w["m2"], round=1, submitted_by=w["dev_a"],
            description="Round one.", submitted_at=NOW - DAY, auto_approve_at=NOW + 4 * DAY,
            decision=SubmissionDecision.CHANGES if answered else SubmissionDecision.PENDING,
            decided_at=NOW - HOUR if answered else None,
            decided_by=w["client"] if answered else None,
            reason=ChangesReason.INCOMPLETE if answered else None,
            comment="Two file types are missing." if answered else None))  # fmt: skip
        await db.commit()
    return w


async def opened(w: dict[str, Any], category: str = "MILESTONE_QUALITY", **extra: Any) -> uuid.UUID:
    lead = category in ("PAYMENT", "SCOPE")
    form = CaseIn.model_validate({
        "category": category, "project_id": w["pid"], "milestone_id": w["m2"], "description": TEXT,
        "events": [{"date": date(2026, 11, 1), "text": "The work arrived"}],
        "requested_outcome": "OTHER", "requested_text": "A fair result", **extra,
    })  # fmt: skip
    who = ctx(w["dev_a"], "DEVELOPER") if lead else ctx(w["client"], "CLIENT")
    return await opening.open_case(who, form)


async def get(model: Any, row_id: uuid.UUID) -> Any:
    async with system() as db:
        row = await db.get(model, row_id)
        assert row is not None
        db.expunge(row)
        return row


async def money(w: dict[str, Any]) -> tuple[int, int, int, int]:
    """(client, lead, member, escrow)."""
    return (await balance_of(user(w["client"])), await balance_of(user(w["dev_a"])),
            await balance_of(user(w["dev_b"])), await balance_of(escrow(w["m2"])))  # fmt: skip


async def in_review(w: dict[str, Any], category: str = "MILESTONE_QUALITY", **extra: Any) -> Any:
    """A case under investigation, claimed by an admin: (case id, the admin's context)."""
    return await claimed(await opened(w, category, **extra))


async def claimed(did: uuid.UUID) -> Any:
    """An opened case moved to investigation and claimed by a new admin."""
    async with system() as db:
        _v, settings = 0, await decisions._settings(db)
        d = await stages.load(db, did, lock=True)
        if d.status is S.NEGOTIATION:
            await stages.enter(db, d, S.EVIDENCE, now=NOW, settings=settings, cause="TEST")
        await stages.enter(db, d, S.UNDER_REVIEW, now=NOW, settings=settings, cause="TEST")
        await db.commit()
    admin = ctx(await make_user("ADMIN"), "ADMIN")
    await cases.claim(admin, did)
    return did, admin


def record(w: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {
        "summary": "The delivery misses two agreed file types.",
        "evidence_considered": [{"kind": "SNAPSHOT", "ref": "SUBMISSIONS"}],
        "policy_sections": ["9.5"], "checklist": dict.fromkeys(CHECKS, True),
        "findings": "Two of the agreed file types are missing from the delivery.",
        "finding_against": "DEVELOPER", "finding_subjects": [w["dev_a"]], "explanation": WHY,
        **changes,
    }  # fmt: skip


async def decide(
    w: dict[str, Any], did: uuid.UUID, admin: Ctx, *, sanctions: Any = (), **outcome: Any
) -> None:
    order = OutcomeIn.model_validate(outcome)
    shown = await decisions.preview(admin, did, order)
    form = CaseDecisionIn.model_validate(
        record(w, outcome=outcome, preview_hash=shown.preview_hash, sanctions=list(sanctions),
               **({"finding_against": "NONE", "finding_subjects": []}
                  if outcome["kind"] in ("NO_ACTION", "RELEASE_FULL") else {}))
    )  # fmt: skip
    await decisions.decide(admin, did, form, str(uuid.uuid4()))


# --------------------------------------------------------------------------- offers


async def offered(did: uuid.UUID, by: Ctx, **outcome: Any) -> uuid.UUID:
    shown = await offers.preview(by, did, OutcomeIn.model_validate(outcome))
    return await offers.make(by, did, OfferIn.model_validate(
        {"outcome": outcome, "message": "", "preview_hash": shown.preview_hash}))  # fmt: skip


async def test_an_accepted_offer_pays_once_and_ends_the_case() -> None:
    w = await world()
    did = await opened(w)
    client, lead = ctx(w["client"], "CLIENT"), ctx(w["dev_a"], "DEVELOPER")
    offer = await offered(did, client, kind="PARTIAL", release_bp=5000)
    with pytest.raises(InvalidStateTransition, match="other side"):
        await offers.accept(client, offer)
    with pytest.raises(NotFoundError):  # a teammate isn't a party
        await offers.accept(ctx(w["dev_b"], "DEVELOPER"), offer)
    results = await asyncio.gather(
        *(offers.accept(lead, offer) for _ in range(2)), return_exceptions=True
    )
    assert sorted(type(r).__name__ for r in results) == ["InvalidStateTransition", "UUID"], results
    assert await money(w) == (1_140_000, 684_000, 456_000, 0)
    d = await get(Dispute, did)
    assert (d.status, d.outcome["kind"], d.resolved_at) == (S.SETTLED, "PARTIAL", NOW)
    assert (await get(Milestone, w["m2"])).status is MilestoneStatus.PAID
    await assert_ledger_invariants()


async def test_a_person_sees_their_own_part_of_an_offer_only() -> None:
    w = await world()
    did = await opened(w)
    shown = await offers.preview(ctx(w["dev_a"], "DEVELOPER"), did, OutcomeIn(kind="RELEASE_FULL"))
    members = {p.user_id: p.amount_paisa for p in shown.postings if p.account == "MEMBER"}
    assert members == {w["dev_a"]: 1_368_000, None: 912_000}
    assert await money(w) == (0, 0, 0, HELD)  # a preview moves nothing


async def test_one_open_offer_and_none_an_admin_must_decide() -> None:
    w = await world()
    did, client = await opened(w), ctx(w["client"], "CLIENT")
    first = await offered(did, client, kind="REFUND")
    with pytest.raises(DomainError, match="open offer first"):
        await offered(did, ctx(w["dev_a"], "DEVELOPER"), kind="RELEASE_FULL")
    await offers.decline(ctx(w["dev_a"], "DEVELOPER"), first)
    second = await offered(did, client, kind="REFUND")
    await offers.take_back(client, second)
    assert (await get(SettlementOffer, second)).status == "WITHDRAWN"
    with pytest.raises(DomainError, match="Only an admin"):
        await offers.preview(client, did, OutcomeIn(kind="CLAIM_REJECTED"))


async def test_an_offer_whose_effect_changed_is_refused() -> None:
    w = await world()
    did = await opened(w)
    offer = await offered(did, ctx(w["client"], "CLIENT"), kind="RELEASE_FULL")
    async with system() as db:
        # The names in the preview are part of what was shown.
        await db.execute(update(User).where(User.id == w["dev_b"]).values(display_name="Other"))
        await db.commit()
    with pytest.raises(DomainError) as stale:
        await offers.accept(ctx(w["dev_a"], "DEVELOPER"), offer)
    assert stale.value.code is ErrorCode.PREVIEW_STALE
    assert await money(w) == (0, 0, 0, HELD)


# --------------------------------------------------------------------------- withdrawal


async def test_withdrawing_gives_back_what_the_case_held() -> None:
    w = await world()
    did = await opened(w)
    await disputes.withdraw(ctx(w["client"], "CLIENT", NOW + HOUR), did, str(uuid.uuid4()))
    m = await get(Milestone, w["m2"])
    assert (m.status, m.auto_approve_at) == (MilestoneStatus.SUBMITTED, NOW + 4 * DAY + HOUR)
    assert (await get(Dispute, did)).status is S.WITHDRAWN


async def test_a_withdrawn_payment_case_finds_the_change_request_again() -> None:
    w = await world(answered=True)
    did = await opened(w, "PAYMENT")
    await disputes.withdraw(ctx(w["dev_a"], "DEVELOPER"), did, str(uuid.uuid4()))
    m = await get(Milestone, w["m2"])
    assert (m.status, m.revision_count) == (MilestoneStatus.CHANGES_REQUESTED, 1)


# --------------------------------------------------------------------------- decisions


async def test_money_waits_for_the_appeal_and_then_moves_once() -> None:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="PARTIAL", release_bp=5000)
    d = await get(Dispute, did)
    end = NOW + 7 * DAY
    assert (d.status, d.stage_deadline, d.held_until) == (S.APPEAL_WINDOW, end, end)
    assert d.outcome is None
    assert await money(w) == (0, 0, 0, HELD)

    await decisions.finish_due(end)  # the deadline itself still belongs to the parties
    assert (await get(Dispute, did)).status is S.APPEAL_WINDOW
    await asyncio.gather(*(decisions.finish_due(end + SECOND) for _ in range(2)))
    d = await get(Dispute, did)
    assert (d.status, d.held_outcome, d.outcome["release_bp"]) == (S.RESOLVED, None, 5000)
    assert await money(w) == (1_140_000, 684_000, 456_000, 0)
    await assert_ledger_invariants()


async def test_everyone_accepting_carries_it_out_at_once() -> None:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="REFUND")
    lead = ctx(w["dev_a"], "DEVELOPER", NOW + HOUR)
    await decisions.accept(lead, did)
    assert (await get(Dispute, did)).status is S.APPEAL_WINDOW
    with pytest.raises(DomainError, match="already accepted"):
        await decisions.accept(lead, did)
    with pytest.raises(InvalidStateTransition, match="accepted this decision"):
        await appeals.file(lead, did, AppealIn(parts=["OUTCOME"], grounds=WHY))
    await decisions.accept(ctx(w["client"], "CLIENT", NOW + HOUR), did)
    assert (await get(Dispute, did)).status is S.RESOLVED
    assert await money(w) == (HELD, 0, 0, 0)


async def test_a_revision_applies_at_once() -> None:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="REQUEST_REVISION", extra_days=3)
    d, m = await get(Dispute, did), await get(Milestone, w["m2"])
    assert (d.status, d.held_outcome, d.outcome["kind"]) == (S.APPEAL_WINDOW, None,
                                                             "REQUEST_REVISION")  # fmt: skip
    assert (m.status, m.revision_count) == (MilestoneStatus.ACTIVE, 1)
    assert await money(w) == (0, 0, 0, HELD)


async def test_an_upheld_change_request_counts_no_revision() -> None:
    w = await world(answered=True)
    did, admin = await in_review(w, "PAYMENT")
    before = (await get(Milestone, w["m2"])).duration_days
    await decide(w, did, admin, kind="UPHOLD_CHANGES", extra_days=2)
    m = await get(Milestone, w["m2"])
    assert (m.status, m.revision_count) == (MilestoneStatus.ACTIVE, 1)
    assert m.duration_days == before + 2
    async with system() as db:
        esc = await db.scalar(select(Escrow).where(Escrow.milestone_id == w["m2"]))
        assert esc is not None
        assert esc.status is EscrowStatus.FUNDED


async def test_ending_the_project_pauses_it_first_and_ends_it_after_the_window() -> None:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="TERMINATION", release_bp=0)
    assert (await get(Project, w["pid"])).status is ProjectStatus.ON_HOLD
    assert await money(w) == (0, 0, 0, HELD)
    await decisions.finish_due(NOW + 7 * DAY + SECOND)
    assert (await get(Dispute, did)).status is S.RESOLVED
    assert (await get(Project, w["pid"])).status is ProjectStatus.CANCELLED
    assert await money(w) == (HELD, 0, 0, 0)
    await assert_ledger_invariants()


async def test_a_rejected_claim_waits_for_the_appeal_then_restarts_the_review_once() -> None:
    w = await world()
    did, admin = await in_review(w)
    order = OutcomeIn(kind="CLAIM_REJECTED")
    shown = await decisions.preview(admin, did, order)
    form = CaseDecisionIn.model_validate(record(
        w, outcome={"kind": "CLAIM_REJECTED"}, preview_hash=shown.preview_hash,
        finding_against="CLIENT", finding_subjects=[w["client"]]))  # fmt: skip
    await decisions.decide(admin, did, form, str(uuid.uuid4()))
    end = NOW + 7 * DAY
    assert (await get(Dispute, did)).held_outcome["kind"] == "CLAIM_REJECTED"
    held = await get(Escrow, await escrow_id(w))
    assert ((await get(Milestone, w["m2"])).status, held.status) == (
        MilestoneStatus.DISPUTED, EscrowStatus.FROZEN)  # fmt: skip

    await asyncio.gather(*(decisions.finish_due(end + SECOND) for _ in range(2)))
    d = await get(Dispute, did)
    assert (d.status, d.held_outcome, d.outcome["kind"]) == (S.RESOLVED, None, "CLAIM_REJECTED")
    m = await get(Milestone, w["m2"])
    assert m.status is MilestoneStatus.SUBMITTED  # the review goes on where it stopped
    assert (await get(Escrow, await escrow_id(w))).status is EscrowStatus.FUNDED
    assert await money(w) == (0, 0, 0, HELD)  # nothing paid, nothing refunded
    await assert_ledger_invariants()


async def test_a_new_split_waits_for_the_appeal_then_is_set_once() -> None:
    w = await world(proposed=True)
    form = CaseIn.model_validate({
        "category": "PAYMENT_SPLIT", "project_id": w["pid"], "milestone_id": w["m2"],
        "description": TEXT, "events": [{"date": date(2026, 11, 1), "text": "The split arrived"}],
        "requested_outcome": "NEW_SPLIT", "requested_text": "Equal shares",
    })  # fmt: skip
    did, admin = await claimed(await opening.open_case(ctx(w["dev_b"], "DEVELOPER"), form))
    shares = [{"member_id": w["member_a"], "share_bp": 3000},
              {"member_id": w["member_b"], "share_bp": 7000}]  # fmt: skip
    shown = await decisions.preview(admin, did, OutcomeIn.model_validate(
        {"kind": "NEW_SPLIT", "shares": shares}))  # fmt: skip
    decided = CaseDecisionIn.model_validate(
        record(w, outcome={"kind": "NEW_SPLIT", "shares": shares}, preview_hash=shown.preview_hash)
    )
    await decisions.decide(admin, did, decided, str(uuid.uuid4()))

    async def split() -> ContributionSplit:
        async with system() as db:
            row = await db.scalar(select(ContributionSplit).where(
                ContributionSplit.milestone_id == w["m2"]))  # fmt: skip
            assert row is not None
            db.expunge(row)
            return row

    assert (await split()).status is SplitStatus.DISPUTED  # nothing changes in the window
    await asyncio.gather(*(decisions.finish_due(NOW + 7 * DAY + SECOND) for _ in range(2)))
    row = await split()
    assert (row.status, row.shares, row.version) == (SplitStatus.OVERRIDDEN, {
        str(w["member_a"]): 3000, str(w["member_b"]): 7000}, 3)  # fmt: skip
    # version 3: proposed, disputed at the opening, overridden once (two workers ran)
    d = await get(Dispute, did)
    assert (d.status, d.held_outcome) == (S.RESOLVED, None)
    assert (await get(Milestone, w["m2"])).status is MilestoneStatus.SUBMITTED  # not approved yet
    assert await money(w) == (0, 0, 0, HELD)
    await assert_ledger_invariants()


async def escrow_id(w: dict[str, Any]) -> uuid.UUID:
    async with system() as db:
        found = await db.scalar(select(Escrow.id).where(Escrow.milestone_id == w["m2"]))
        assert found is not None
        return found


async def test_a_result_that_cannot_run_stays_held_and_alerts_once() -> None:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="REFUND")
    async with system() as db:
        await db.execute(update(Milestone).where(Milestone.id == w["m2"]).values(
            status=MilestoneStatus.ACTIVE))  # fmt: skip
        await db.commit()
    for _ in range(2):
        await decisions.finish_due(NOW + 8 * DAY)
    d = await get(Dispute, did)
    assert (d.status, d.held_outcome["kind"]) == (S.APPEAL_WINDOW, "REFUND")
    assert await money(w) == (0, 0, 0, HELD)
    async with system() as db:
        alerts = await db.scalar(
            select(func.count())
            .select_from(PlatformAlert)
            .where(
                PlatformAlert.entity_id == did,
                PlatformAlert.type == "dispute.outcome_not_executed",
            )
        )
    assert alerts == 1


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"evidence_considered": [{"kind": "STATEMENT", "ref": str(uuid.uuid4())}]},
         "evidence_considered"),
        ({"evidence_considered": [{"kind": "SNAPSHOT", "ref": "SPELLS"}]}, "evidence_considered"),
        ({"policy_sections": ["99.9"]}, "policy_sections"),
        ({"terms_cited": ["made_up"]}, "terms_cited"),
        ({"finding_against": "CLIENT"}, "finding_subjects"),
        ({"template_key": "nothing"}, "template_key"),
    ],
)  # fmt: skip
async def test_a_record_names_only_what_exists(change: dict[str, Any], field: str) -> None:
    w = await world()
    did, admin = await in_review(w)
    shown = await decisions.preview(admin, did, OutcomeIn(kind="REFUND"))
    form = CaseDecisionIn.model_validate(
        record(w, outcome={"kind": "REFUND"}, preview_hash=shown.preview_hash, **change)
    )
    with pytest.raises(DomainError) as refused:
        await decisions.decide(admin, did, form, str(uuid.uuid4()))
    assert field in (refused.value.fields or {})


async def test_a_decision_needs_its_preview_a_claim_and_a_step_up() -> None:
    w = await world()
    did, admin = await in_review(w)
    form = CaseDecisionIn.model_validate(
        record(w, outcome={"kind": "REFUND"}, preview_hash="0" * 64)
    )
    with pytest.raises(DomainError) as stale:
        await decisions.decide(admin, did, form, str(uuid.uuid4()))
    assert stale.value.code is ErrorCode.PREVIEW_STALE
    other = ctx(await make_user("ADMIN"), "ADMIN")
    with pytest.raises(InvalidStateTransition, match="Claim"):
        await decisions.preview(other, did, OutcomeIn(kind="REFUND"))
    late = Ctx(db=admin.db, settings=admin.settings, principal=admin.principal, now=NOW + DAY)
    with pytest.raises(DomainError) as unproved:
        await decisions.decide(late, did, form, str(uuid.uuid4()))
    assert unproved.value.code is ErrorCode.STEP_UP_REQUIRED


# --------------------------------------------------------------------------- the investigation


async def test_who_stepped_back_cannot_take_the_case_again() -> None:
    w = await world()
    did, admin = await in_review(w)
    await cases.recuse(admin, did, "I know one of the people in this project.")
    with pytest.raises(DomainError) as refused:
        await cases.claim(admin, did)
    assert refused.value.code is ErrorCode.CONFLICT_OF_INTEREST
    senior = ctx(await senior_admin(), "ADMIN")
    with pytest.raises(ForbiddenError):
        await cases.assign(ctx(await make_user("ADMIN"), "ADMIN"), did, senior.uid)
    other = await make_user("ADMIN")
    await cases.assign(senior, did, other)
    assert (await get(Dispute, did)).assigned_to == other


async def test_a_referred_case_is_decided_by_a_senior_admin() -> None:
    w = await world()
    did, admin = await in_review(w)
    senior = ctx(await senior_admin(), "ADMIN")
    await cases.senior_review(admin, did, "The amount and the facts need a second look.")
    await cases.claim(admin, did)  # may still investigate, not decide
    with pytest.raises(DomainError) as refused:
        await decisions.preview(admin, did, OutcomeIn(kind="REFUND"))
    assert (refused.value.fields or {}) == {"conflict": "NOT_SENIOR"}
    await cases.assign(senior, did, senior.uid)
    await decide(w, did, senior, kind="REFUND")


async def test_a_question_goes_to_a_party_and_is_due_in_three_working_days() -> None:
    w = await world()
    did, admin = await in_review(w)
    ask = {"question": "Which file types did you test before you handed it in?"}
    rid = await cases.ask(admin, did, InfoRequestIn(addressed_to=w["dev_a"], **ask))
    assert (await get(DisputeInfoRequest, rid)).due_at == datetime(2026, 11, 5, 4, tzinfo=UTC)
    with pytest.raises(DomainError):
        await cases.ask(admin, did, InfoRequestIn(addressed_to=w["dev_b"], **ask))


async def test_a_fabricated_item_opens_a_separate_case_its_finder_cannot_judge() -> None:
    w = await world()
    file_id = uuid.uuid4()
    did, admin = await in_review(w)
    async with system() as db:
        await db.execute(update(Dispute).where(Dispute.id == did).values(file_ids=[file_id]))
        await db.commit()
    item = {"kind": "FILE", "ref": str(file_id)}
    with pytest.raises(DomainError):  # it was the client who attached it
        await cases.escalate_misconduct(admin, did, MisconductIn.model_validate(
            {"respondent_id": w["dev_a"], "item": item, "description": WHY}))  # fmt: skip
    new = await cases.escalate_misconduct(admin, did, MisconductIn.model_validate(
        {"respondent_id": w["client"], "item": item, "description": WHY}))  # fmt: skip
    case = await get(Dispute, new)
    assert (case.status, case.linked_dispute_id, stages.parties(case)) == (
        S.EVIDENCE, did, [w["client"]])  # fmt: skip
    with pytest.raises(DomainError) as refused:
        await cases.claim(admin, new)
    assert (refused.value.fields or {}) == {"conflict": "OPENED_IT"}


async def test_only_an_ended_case_is_closed_and_then_nothing_changes_it() -> None:
    w = await world()
    did, admin = await in_review(w)
    with pytest.raises(InvalidStateTransition):
        await cases.close(admin, did, "Done.")
    await decide(w, did, admin, kind="REFUND")
    await decisions.finish_due(NOW + 8 * DAY)
    await cases.close(admin, did, "Everything was carried out.")
    assert (await get(Dispute, did)).status is S.CLOSED
    with pytest.raises(InvalidStateTransition):
        await cases.note(admin, did, "One more thing")


# --------------------------------------------------------------------------- appeals


async def appealed(w: dict[str, Any], did: uuid.UUID, at: datetime = NOW + HOUR) -> uuid.UUID:
    return await appeals.file(ctx(w["dev_a"], "DEVELOPER", at), did,
                              AppealIn(parts=["OUTCOME"], grounds=WHY))  # fmt: skip


async def judge(
    w: dict[str, Any], aid: uuid.UUID, senior: Ctx, result: str, **outcome: Any
) -> None:
    extra: dict[str, Any] = {}
    if outcome:
        shown = await appeals.preview(senior, aid, OutcomeIn.model_validate(outcome))
        extra = {"outcome": outcome, "preview_hash": shown.preview_hash}
    form = AppealDecisionIn.model_validate(record(w, result=result, **extra))
    await appeals.decide(senior, aid, form, str(uuid.uuid4()))


async def test_an_appeal_stops_the_clock_and_a_confirmed_decision_runs() -> None:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="REFUND")
    aid = await appealed(w, did, NOW + 7 * DAY)  # the last moment
    await decisions.finish_due(NOW + 30 * DAY)
    assert await money(w) == (0, 0, 0, HELD)
    async with system() as db:
        await db.execute(update(User).where(User.id == admin.uid).values(admin_senior=True))
        await db.commit()
    with pytest.raises(DomainError) as own:  # senior now, but it is their own decision
        await appeals.claim(admin, aid)
    assert own.value.code is ErrorCode.CONFLICT_OF_INTEREST
    senior = ctx(await senior_admin(), "ADMIN")
    await appeals.claim(senior, aid)
    await judge(w, aid, senior, "CONFIRMED")
    assert (await get(Dispute, did)).status is S.RESOLVED
    assert await money(w) == (HELD, 0, 0, 0)


async def test_an_appeal_can_change_the_result() -> None:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="REFUND")
    aid, senior = await appealed(w, did), ctx(await senior_admin(), "ADMIN")
    await appeals.claim(senior, aid)
    await judge(w, aid, senior, "MODIFIED", kind="PARTIAL", release_bp=5000)
    assert await money(w) == (1_140_000, 684_000, 456_000, 0)
    async with system() as db:
        kinds = list(await db.scalars(select(DisputeDecision.kind).where(
            DisputeDecision.dispute_id == did).order_by(DisputeDecision.created_at,
                                                        DisputeDecision.kind.desc())))  # fmt: skip
    assert sorted(kinds) == ["APPEAL", "DECISION"]  # the first record stays as it was
    await assert_ledger_invariants()


async def test_a_returned_case_gets_a_new_investigator_and_a_final_decision() -> None:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="REFUND")
    aid, senior = await appealed(w, did), ctx(await senior_admin(), "ADMIN")
    await appeals.claim(senior, aid)
    await judge(w, aid, senior, "RETURNED")
    d = await get(Dispute, did)
    assert (d.status, d.assigned_to, d.held_outcome) == (S.UNDER_REVIEW, None, None)
    with pytest.raises(DomainError) as refused:
        await cases.claim(admin, did)
    assert refused.value.code is ErrorCode.CONFLICT_OF_INTEREST
    senior = ctx(senior.uid, "ADMIN", NOW + HOUR)
    await cases.claim(senior, did)  # the senior who sent it back may take it (D414)
    warning = {**sanction("FORMAL_WARNING"), "user_id": str(w["dev_a"])}
    await decide(w, did, senior, sanctions=[warning], kind="REFUND")
    assert (await get(Dispute, did)).status is S.RESOLVED  # no second appeal
    async with system() as db:
        told = await db.scalar(
            select(Notification.body).where(
                Notification.user_id == w["dev_a"], Notification.type == "SANCTION_ISSUED"
            )
        )
    assert told is not None
    assert "can't be appealed again" in told
    assert "appeal it with the decision" not in told
    assert await money(w) == (HELD, 0, 0, 0)


async def test_an_appeal_after_the_window_or_twice_is_refused() -> None:
    w = await world()
    did, admin = await in_review(w)
    await decide(w, did, admin, kind="REFUND")
    with pytest.raises(DomainError) as late:
        await appealed(w, did, NOW + 7 * DAY + SECOND)
    assert late.value.code is ErrorCode.APPEAL_WINDOW_CLOSED
    aid = await appealed(w, did)
    with pytest.raises(DomainError, match="already appealed"):
        await appealed(w, did)
    await appeals.take_back(ctx(w["dev_a"], "DEVELOPER", NOW + 2 * HOUR), aid)
    d = await get(Dispute, did)
    assert (d.status, d.stage_deadline) == (S.APPEAL_WINDOW, NOW + 7 * DAY)
