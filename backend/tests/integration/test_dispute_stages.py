"""`services/dispute_stages.py` (§25.2, §25.6.3; D380): the five stages' moves by the clock and by a
party, offers and questions that lapse, and who counts as a party. Times are in the past, so the
job never touches another test's case."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select

from app.core import dispute_cases as rules
from app.core.config import Environment
from app.core.errors import InvalidStateTransition
from app.core.money_types import DisputeCategory, DisputeStatus
from app.db.context import DbContext
from app.db.session import open_session
from app.models.fair_work import DisputeInfoRequest, SettlementOffer
from app.models.foundation import AuditLog
from app.models.identity import Notification
from app.models.money import Dispute, DisputeStatement
from app.services import dispute_stages as stages
from app.services import platform_settings
from tests.helpers import stack_available
from tests.integration.test_rls_workspace import _workspace

pytestmark = pytest.mark.integration
S = DisputeStatus
OPENED = datetime(2026, 11, 2, 4, tzinfo=UTC)  # Monday 10:00 in Dhaka
THURSDAY = datetime(2026, 11, 5, 4, tzinfo=UTC)  # three working days later
SECOND = timedelta(seconds=1)


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def system() -> Any:
    return open_session(DbContext.system(), job=True)


async def _case(
    w: dict[str, Any], *, category: DisputeCategory = DisputeCategory.SCOPE,
    serious: bool = False, origin: str = "PARTY",
) -> uuid.UUID:  # fmt: skip
    async with system() as db:
        _version, settings = await platform_settings.get_active(db)
        d = Dispute(
            project_id=w["pid"], opened_by=w["client"], respondent_id=w["dev_a"],
            category=category, origin=origin, claim="The export screen was never agreed. " * 2,
            requested_outcome="REVISED_SCOPE", process_version=2, created_at=OPENED,
        )  # fmt: skip
        db.add(d)
        await db.flush()
        await stages.enter(db, d, rules.first_stage(category, serious=serious), now=OPENED,
                           settings=settings, cause="OPENED")  # fmt: skip
        await db.commit()
        return d.id


async def _get(did: uuid.UUID) -> Dispute:
    async with system() as db:
        d = await stages.load(db, did)
        db.expunge(d)
        return d


async def _say(did: uuid.UUID, who: uuid.UUID, kind: str) -> bool:
    async with system() as db:
        db.add(DisputeStatement(dispute_id=did, author_id=who, body="My side.", kind=kind))
        await db.flush()
        done = await stages.everyone_answered(db, await stages.load(db, did))
        await db.commit()
        return done


async def _count(model: Any, *where: Any) -> int:
    async with system() as db:
        return int(await db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


async def test_the_clock_moves_a_case_through_the_first_two_stages() -> None:
    w = await _workspace()
    did = await _case(w)
    d = await _get(did)
    assert (d.status, d.stage_deadline) == (S.NEGOTIATION, THURSDAY)

    await stages.advance_due(THURSDAY - SECOND)
    assert (await _get(did)).status is S.NEGOTIATION
    await stages.advance_due(THURSDAY)
    d = await _get(did)
    tuesday = datetime(2026, 11, 10, 4, tzinfo=UTC)  # Friday and Saturday don't count
    assert (d.status, d.stage_deadline) == (S.EVIDENCE, tuesday)

    await stages.advance_due(THURSDAY)  # a repeat changes nothing
    assert (await _get(did)).status is S.EVIDENCE
    await stages.advance_due(tuesday)
    d = await _get(did)
    assert (d.status, d.stage_deadline) == (S.UNDER_REVIEW, None)
    assert await _count(AuditLog, AuditLog.entity_id == str(did)) == 3
    for kind, people in (("DISPUTE_FORMAL_STAGE", 2), ("DISPUTE_UNDER_REVIEW", 2)):
        found = await _count(
            Notification, Notification.type == kind, Notification.link_path == stages.link(did)
        )
        assert found == people


async def test_two_runs_at_once_move_a_case_one_stage() -> None:
    w = await _workspace()
    did = await _case(w)
    await asyncio.gather(stages.advance_due(THURSDAY), stages.advance_due(THURSDAY))
    assert (await _get(did)).status is S.EVIDENCE
    told = await _count(
        Notification,
        Notification.type == "DISPUTE_FORMAL_STAGE",
        Notification.link_path == stages.link(did),
    )
    assert told == 2


async def test_a_serious_case_skips_direct_resolution() -> None:
    w = await _workspace()
    assert (await _get(await _case(w, serious=True))).status is S.EVIDENCE


async def test_an_open_offer_lapses_with_direct_resolution() -> None:
    w = await _workspace()
    did = await _case(w)
    async with system() as db:
        db.add(SettlementOffer(dispute_id=did, offered_by=w["client"], preview_hash="0" * 64,
                               outcome={"outcome": "REVISED_SCOPE"}, sha256="0" * 64))  # fmt: skip
        await db.commit()
    await stages.advance_due(THURSDAY)
    async with system() as db:
        offer = await db.scalar(select(SettlementOffer).where(SettlementOffer.dispute_id == did))
        assert offer is not None
        assert (offer.status, offer.responded_at) == ("LAPSED", THURSDAY)


async def test_only_statements_made_in_the_formal_stage_end_it() -> None:
    w = await _workspace()
    did = await _case(w)
    assert not await _say(did, w["client"], "NEGOTIATION")
    assert not await _say(did, w["dev_a"], "NEGOTIATION")
    assert not await _say(did, w["client"], "STATEMENT")
    assert await _say(did, w["dev_a"], "STATEMENT")


async def test_a_question_lapses_and_the_case_stays_where_it_is() -> None:
    w = await _workspace()
    did = await _case(w, serious=True)
    async with system() as db:
        _version, settings = await platform_settings.get_active(db)
        d = await stages.load(db, did, lock=True)
        await stages.to_review(db, d, now=OPENED, settings=settings, cause="ALL_PARTIES")
        db.add(DisputeInfoRequest(dispute_id=did, asked_by=w["client"], addressed_to=w["dev_a"],
                                  question="When did you share the first version?",
                                  due_at=THURSDAY))  # fmt: skip
        await db.commit()
    open_ = (DisputeInfoRequest.dispute_id == did, DisputeInfoRequest.status == "OPEN")
    await stages.advance_due(THURSDAY - SECOND)
    assert await _count(DisputeInfoRequest, *open_) == 1
    await stages.advance_due(THURSDAY)
    assert await _count(DisputeInfoRequest, *open_) == 0
    assert (await _get(did)).status is S.UNDER_REVIEW


async def test_a_move_the_state_machine_does_not_have_is_refused() -> None:
    w = await _workspace()
    did = await _case(w)
    async with system() as db:
        _version, settings = await platform_settings.get_active(db)
        d = await stages.load(db, did, lock=True)
        for to in (S.APPEAL_WINDOW, S.RESOLVED, S.CLOSED, S.UNDER_REVIEW):
            with pytest.raises(InvalidStateTransition):
                await stages.enter(db, d, to, now=OPENED, settings=settings, cause="TEST")
        assert d.status is S.NEGOTIATION


async def test_an_admin_who_opened_a_case_is_not_a_party() -> None:
    w = await _workspace()
    d = await _get(await _case(w, category=DisputeCategory.MISCONDUCT, origin="ADMIN"))
    assert stages.parties(d) == [w["dev_a"]]
    assert stages.side_of(d, w["client"]) is None  # here the opener stands in for an admin
    assert stages.side_of(d, w["dev_a"]) == "RESPONDENT"
