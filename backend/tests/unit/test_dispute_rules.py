"""The pure parts of Phase 12's disputes (FR-DIS-1…4; D266–D269, D284, D290, D291): the outcome
table, the preview hash, the parties, the snapshot's size bound and party view, the request
schemas' rules and the vocabulary."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from app.core import dispute_labels as labels
from app.core.money_types import (
    EVIDENCE_SNAPSHOT_MAX_BYTES,
    DisputeCategory,
    DisputeOutcome,
    DisputeStatus,
    EvidenceKind,
    SplitStatus,
)
from app.models.projects import MilestoneStatus
from app.schemas.dispute_opening import CaseIn
from app.schemas.dispute_process import (
    CHECKS,
    AppealDecisionIn,
    CaseDecisionIn,
    MisconductIn,
    OfferIn,
)
from app.schemas.disputes import EvidenceKindName, OutcomeIn, ResolveIn, StatementIn
from app.services import dispute_evidence, disputes
from app.services.dispute_outcomes import new_split_offered, outcomes_for, preview_hash

pytestmark = pytest.mark.unit
O = DisputeOutcome  # noqa: E741
C = DisputeCategory
MONEY = [O.RELEASE_FULL, O.PARTIAL, O.REFUND]
ID = str(uuid.uuid4())


def _outcomes(category: C, **kw: Any) -> list[O]:
    base: dict[str, Any] = {"origin": "PARTY", "frozen": True,
                            "milestone_status": MilestoneStatus.DISPUTED,
                            "submission_disputed": True, "split_status": None}  # fmt: skip
    return outcomes_for(category, **{**base, **kw})


@pytest.mark.parametrize(
    ("category", "kw", "expected"),
    [
        (C.MILESTONE_QUALITY, {}, [*MONEY, O.REQUEST_REVISION]),
        (C.PAYMENT_SPLIT, {"milestone_status": MilestoneStatus.SUBMITTED}, [O.NEW_SPLIT]),
        (C.PAYMENT_SPLIT, {"milestone_status": MilestoneStatus.APPROVED}, [O.NEW_SPLIT]),
        (C.UNFAIR_REVIEW, {"milestone_status": None, "frozen": False},
         [O.REMOVE_REVIEW, O.KEEP_REVIEW]),
        (C.MEMBER_LEFT, {}, [*MONEY, O.REQUEST_REVISION, O.CLAIM_REJECTED]),
        (C.MEMBER_LEFT, {"submission_disputed": False}, [*MONEY, O.CLAIM_REJECTED]),
        (C.OTHER, {}, [*MONEY, O.REQUEST_REVISION, O.CLAIM_REJECTED]),
        (C.OTHER, {"submission_disputed": False}, [*MONEY, O.CLAIM_REJECTED]),
        (C.MEMBER_LEFT, {"milestone_status": None, "frozen": False}, [O.NO_ACTION]),
        (C.OTHER, {"milestone_status": None, "frozen": False}, [O.NO_ACTION]),
        (C.MEMBER_LEFT, {"frozen": False, "milestone_status": MilestoneStatus.PLANNED},
         [O.NEW_SPLIT, O.NO_ACTION]),
        (C.MEMBER_LEFT, {"frozen": False, "milestone_status": MilestoneStatus.PLANNED,
                         "split_status": SplitStatus.AGREED}, [O.NO_ACTION]),
        (C.OTHER, {"frozen": False, "milestone_status": MilestoneStatus.ACTIVE}, [O.NO_ACTION]),
        (C.OTHER, {"origin": "CANCELLATION", "submission_disputed": False}, MONEY),
    ],
)  # fmt: skip
def test_fr_dis_3_each_category_and_state_has_its_outcomes(
    category: C, kw: dict[str, Any], expected: list[O]
) -> None:
    """D268's table: every category has at least one outcome in every state it can reach; a
    cancellation's case never offers "claim rejected" (the project is CANCELLED)."""
    got = _outcomes(category, **kw)
    assert got == expected
    assert got


def test_fr_dis_3_a_new_split_is_an_add_on_only_where_offered() -> None:
    assert new_split_offered(C.PAYMENT_SPLIT, O.NEW_SPLIT, True)
    assert new_split_offered(C.MEMBER_LEFT, O.PARTIAL, True)
    assert new_split_offered(C.MEMBER_LEFT, O.RELEASE_FULL, True)
    assert not new_split_offered(C.MEMBER_LEFT, O.REFUND, True)  # a refund pays nobody
    assert not new_split_offered(C.MEMBER_LEFT, O.PARTIAL, False)
    assert not new_split_offered(C.MILESTONE_QUALITY, O.PARTIAL, True)


def test_d291_the_preview_hash_is_canonical_and_sensitive() -> None:
    doc = {"outcome": "PARTIAL", "release_bp": 6000, "postings": [{"a": 1, "b": 2}]}
    same = {"postings": [{"b": 2, "a": 1}], "release_bp": 6000, "outcome": "PARTIAL"}
    assert preview_hash(doc) == preview_hash(same)
    assert len(preview_hash(doc)) == 64
    assert preview_hash(doc) != preview_hash({**doc, "release_bp": 6001})


def _d(**kw: Any) -> Any:
    base = {"opened_by": uuid.uuid4(), "respondent_id": uuid.uuid4(), "subject_user_id": None,
            "status": DisputeStatus.EVIDENCE}  # fmt: skip
    return SimpleNamespace(**{**base, **kw})


def test_fr_dis_2_sides_come_from_the_dispute_row() -> None:
    subject = uuid.uuid4()
    d = _d(subject_user_id=subject)
    assert disputes.side_of(d, d.opened_by) == "OPENER"
    assert disputes.side_of(d, d.respondent_id) == "RESPONDENT"
    assert disputes.side_of(d, subject) == "SUBJECT"
    assert disputes.side_of(d, uuid.uuid4()) is None
    assert disputes.parties(d) == [d.opened_by, d.respondent_id, subject]
    assert disputes.parties(_d(subject_user_id=None)).__len__() == 2


@pytest.mark.parametrize(
    ("start", "to", "ok"),
    [
        (DisputeStatus.OPEN, DisputeStatus.EVIDENCE, True),
        (DisputeStatus.EVIDENCE, DisputeStatus.UNDER_REVIEW, True),
        (DisputeStatus.EVIDENCE, DisputeStatus.WITHDRAWN, True),
        (DisputeStatus.UNDER_REVIEW, DisputeStatus.RESOLVED, True),
        (DisputeStatus.EVIDENCE, DisputeStatus.RESOLVED, False),  # no early close
        (DisputeStatus.UNDER_REVIEW, DisputeStatus.WITHDRAWN, False),
        (DisputeStatus.RESOLVED, DisputeStatus.EVIDENCE, False),
        (DisputeStatus.WITHDRAWN, DisputeStatus.EVIDENCE, False),
    ],
)
def test_fr_dis_2_only_section_8_transitions(start: DisputeStatus, to: DisputeStatus,
                                             ok: bool) -> None:  # fmt: skip
    d = _d(status=start)
    if ok:
        disputes.move(d, to)
        assert d.status is to
    else:
        from app.core.errors import InvalidStateTransition  # noqa: PLC0415

        with pytest.raises(InvalidStateTransition):
            disputes.move(d, to)


def test_d267_a_snapshot_is_cut_to_256_kb_with_its_full_count() -> None:
    items = [{"body": "x" * 1000, "i": i} for i in range(600)]
    doc, truncated = dispute_evidence.bounded(items, as_of="now")
    assert truncated
    assert doc["total"] == 600
    assert len(json.dumps(doc, separators=(",", ":")).encode()) <= EVIDENCE_SNAPSHOT_MAX_BYTES
    small, cut = dispute_evidence.bounded([{"a": 1}])
    assert not cut
    assert small["total"] == 1


def test_d267_parties_never_see_deleted_messages_history_weights_or_flags() -> None:
    discussion = {"total": 3, "items": [
        {"id": "1", "body": "kept", "deleted_at": None, "history": [{"body": "old"}]},
        {"id": "2", "body": "gone", "deleted_at": "2026-12-01T00:00:00Z", "history": []},
        {"id": "3", "body": "also kept", "deleted_at": None, "history": []},
    ]}  # fmt: skip
    party = dispute_evidence.for_party("DISCUSSION", discussion)
    assert [i["id"] for i in party["items"]] == ["1", "3"]
    assert all("history" not in i for i in party["items"])
    assert party["total"] == 2
    assert discussion["items"][0]["history"]  # the admin's copy is untouched
    review = {"total": 1, "items": [{"overall": 2, "weight": "0", "flags": ["R1"]}]}
    reduced = dispute_evidence.for_party("REVIEW", review)["items"][0]
    assert "weight" not in reduced
    assert "flags" not in reduced
    subs = {"total": 1, "items": [{"files": [{"id": ID}], "evidence_ids": [ID],
                                   "evidence": [{"file": {"id": ID}}]}]}  # fmt: skip
    hidden = dispute_evidence.for_party("SUBMISSIONS", subs, hide_files=True)["items"][0]
    assert "files" not in hidden
    assert "evidence_ids" not in hidden
    assert "file" not in hidden["evidence"][0]


def test_d267_tabs_by_category() -> None:
    ml = dispute_evidence.kinds_for(C.MEMBER_LEFT, has_milestone=False, has_split=False)
    assert "SUBMISSIONS" not in ml
    assert ml[-3:] == ["GITHUB", "AGREEMENT", "PAYMENTS"]  # §25.9: the agreement and payments
    ps = dispute_evidence.kinds_for(C.PAYMENT_SPLIT, has_milestone=True, has_split=True)
    assert "SPLIT" in ps
    assert "APPROVALS" in ps
    review = dispute_evidence.kinds_for(C.UNFAIR_REVIEW, has_milestone=False, has_split=False)
    assert review == ["REQUIREMENTS", "REVIEW", "DISCUSSION", "GITHUB", "AGREEMENT"]


# --------------------------------------------------------------------------- request schemas

CLAIM = "The delivered screens don't match the designs both sides agreed on."
EVENT = {"date": "2026-12-01", "text": "Submission received"}


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        ({}, True),
        ({"category": "OTHER", "milestone_id": None}, True),
        ({"project_id": None}, False),  # no project at all
        ({"milestone_id": None}, False),
        ({"category": "PAYMENT_SPLIT", "requested_outcome": "NEW_SPLIT", "milestone_id": None},
         False),
        ({"category": "UNFAIR_REVIEW", "review_id": ID, "requested_outcome": "REMOVE_REVIEW"},
         True),
        ({"category": "UNFAIR_REVIEW", "requested_outcome": "REMOVE_REVIEW"}, False),
        ({"category": "UNFAIR_REVIEW", "review_id": ID, "requested_outcome": "REMOVE_REVIEW",
          "description": "x" * 2001}, False),
        ({"category": "UNFAIR_REVIEW", "review_id": ID, "requested_outcome": "REMOVE_REVIEW",
          "description": "x" * 2000}, True),
        ({"review_id": ID}, False),
        ({"description": "x" * 49}, False),
        ({"description": "x" * 50}, True),
        ({"description": "x" * 4001}, False),
        ({"events": []}, False),
        ({"events": [EVENT] * 20}, True),
        ({"events": [EVENT] * 21}, False),
        ({"events": [{**EVENT, "text": "x" * 301}]}, False),
        ({"requested_outcome": "NEW_SPLIT"}, False),  # not a result of this category
        ({"requested_outcome": "BAN"}, False),  # nobody asks for a named sanction
        ({"requested_outcome": "OTHER"}, False),
        ({"requested_outcome": "OTHER", "requested_text": "An apology"}, True),
        ({"file_ids": [ID] * 11}, False),
        ({"status": "RESOLVED"}, False),  # mass assignment
        ({"opened_by": ID}, False),
        ({"process_version": 1}, False),
    ],
)  # fmt: skip
def test_fr_dis_1_opening_rules(body: dict[str, Any], ok: bool) -> None:
    full = {"category": "MILESTONE_QUALITY", "project_id": ID, "milestone_id": ID,
            "description": CLAIM, "events": [EVENT], "requested_outcome": "PARTIAL",
            **body}  # fmt: skip
    if ok:
        CaseIn.model_validate(full)
    else:
        with pytest.raises(ValidationError):
            CaseIn.model_validate(full)


REASON = "x" * 20
SHARES = [{"member_id": ID, "share_bp": 6000}, {"member_id": str(uuid.uuid4()), "share_bp": 4000}]


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        ({"outcome": "PARTIAL", "release_bp": 6000}, True),
        ({"outcome": "PARTIAL", "release_bp": 1}, True),
        ({"outcome": "PARTIAL", "release_bp": 9999}, True),
        ({"outcome": "PARTIAL", "release_bp": 0}, False),
        ({"outcome": "PARTIAL", "release_bp": 10000}, False),
        ({"outcome": "PARTIAL", "release_bp": -1}, False),
        ({"outcome": "PARTIAL", "release_bp": 60.5}, False),
        ({"outcome": "PARTIAL", "release_bp": "60"}, False),
        ({"outcome": "PARTIAL"}, False),
        ({"outcome": "REFUND", "release_bp": 10}, False),
        ({"outcome": "NEW_SPLIT"}, False),
        ({"outcome": "NEW_SPLIT", "shares": SHARES}, True),
        ({"outcome": "NEW_SPLIT", "shares": [{"member_id": ID, "share_bp": 9999}]}, False),
        ({"outcome": "NEW_SPLIT", "shares": [{"member_id": ID, "share_bp": 5000}] * 2}, False),
        ({"outcome": "REFUND", "shares": SHARES}, False),
        ({"outcome": "RELEASE_FULL", "shares": SHARES}, True),
        ({"outcome": "NO_ACTION", "reason": "x" * 19}, False),
        ({"outcome": "NO_ACTION", "reason": "x" * 2001}, False),
        ({"outcome": "NO_ACTION", "reason": "x" * 2000}, True),
        ({"outcome": "NO_ACTION", "preview_hash": "Z" * 64}, False),
        ({"outcome": "SPLIT_IT"}, False),
        ({"outcome": "NO_ACTION", "decided_by": ID}, False),  # mass assignment
    ],
)
def test_fr_dis_3_resolve_in_rules(body: dict[str, Any], ok: bool) -> None:
    full = {"reason": REASON, **body}
    if ok:
        ResolveIn.model_validate(full)
    else:
        with pytest.raises(ValidationError):
            ResolveIn.model_validate(full)


CRITERION = {"criterion_id": "c1", "explanation": "The totals stay the same after a sale."}


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        ({"kind": "PARTIAL", "release_bp": 1}, True),
        ({"kind": "PARTIAL", "release_bp": 9999}, True),
        ({"kind": "PARTIAL", "release_bp": 0}, False),
        ({"kind": "PARTIAL", "release_bp": 10_000}, False),
        ({"kind": "PARTIAL", "release_bp": 60.5}, False),
        ({"kind": "PARTIAL"}, False),
        ({"kind": "TERMINATION"}, True),
        ({"kind": "TERMINATION", "release_bp": 0}, True),
        ({"kind": "TERMINATION", "release_bp": 10_000}, True),
        ({"kind": "TERMINATION", "release_bp": 10_001}, False),
        ({"kind": "REFUND", "release_bp": 10}, False),
        ({"kind": "EXTENSION"}, False),
        ({"kind": "EXTENSION", "extra_days": 60, "milestone_id": ID}, True),
        ({"kind": "EXTENSION", "extra_days": 61}, False),
        ({"kind": "EXTENSION", "extra_days": 0}, False),
        ({"kind": "REFUND", "extra_days": 2}, False),
        ({"kind": "REFUND", "milestone_id": ID}, False),
        ({"kind": "FUND_BY"}, False),
        ({"kind": "FUND_BY", "due_date": "2026-12-30"}, True),
        ({"kind": "REFUND", "due_date": "2026-12-30"}, False),
        ({"kind": "REQUEST_REVISION", "unmet_criteria": [CRITERION], "extra_days": 3}, True),
        ({"kind": "REFUND", "unmet_criteria": [CRITERION]}, False),
        ({"kind": "NEW_SPLIT"}, False),
        ({"kind": "NEW_SPLIT", "shares": SHARES}, True),
        ({"kind": "NEW_SPLIT", "shares": [{"member_id": ID, "share_bp": 5000}] * 2}, False),
        ({"kind": "REFUND", "shares": SHARES}, False),
        ({"kind": "BAN"}, False),  # a sanction is never an outcome's kind
        ({"kind": "REFUND", "released_paisa": 5}, False),  # mass assignment
    ],
)
def test_d383_outcome_in_rules(body: dict[str, Any], ok: bool) -> None:
    if ok:
        OutcomeIn.model_validate(body)
    else:
        with pytest.raises(ValidationError):
            OutcomeIn.model_validate(body)


def test_d381_an_offer_that_changes_nothing_says_what_was_agreed() -> None:
    offer = {"outcome": {"kind": "NO_ACTION"}, "preview_hash": "a" * 64}
    for message in ("", "x" * 19, " " * 30):
        with pytest.raises(ValidationError):
            OfferIn.model_validate({**offer, "message": message})
    OfferIn.model_validate({**offer, "message": "x" * 20})
    with pytest.raises(ValidationError):
        OfferIn.model_validate({**offer, "message": "x" * 1001})


RECORD: dict[str, Any] = {
    "summary": "x" * 20, "findings": "x" * 20, "explanation": "x" * 50,
    "evidence_considered": [{"kind": "SNAPSHOT", "ref": "SUBMISSIONS"}],
    "policy_sections": ["6.3"], "checklist": dict.fromkeys(CHECKS, True),
    "finding_against": "DEVELOPER", "finding_subjects": [ID],
}  # fmt: skip
OUTCOME = {"outcome": {"kind": "REFUND"}, "preview_hash": "a" * 64}


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        ({}, True),
        ({"evidence_considered": []}, False),
        ({"policy_sections": []}, False),
        ({"policy_sections": ["six"]}, False),
        ({"checklist": dict.fromkeys(CHECKS[:-1], True)}, False),
        ({"checklist": {**dict.fromkeys(CHECKS, True), "messages": False}}, False),
        ({"finding_against": "NONE"}, False),  # nobody, but a subject is named
        ({"finding_against": "NONE", "finding_subjects": []}, True),
        ({"finding_subjects": []}, False),
        ({"summary": "x" * 19}, False),
        ({"findings": "x" * 19}, False),
        ({"explanation": "x" * 49}, False),
        ({"outcome": None}, False),
        ({"preview_hash": "Z" * 64}, False),
        ({"decided_by": ID}, False),  # mass assignment
        ({"sha256": "a" * 64}, False),
    ],
)
def test_d383_a_decision_record_is_complete(body: dict[str, Any], ok: bool) -> None:
    full = {**RECORD, **OUTCOME, **body}
    if ok:
        CaseDecisionIn.model_validate(full)
    else:
        with pytest.raises(ValidationError):
            CaseDecisionIn.model_validate(full)


@pytest.mark.parametrize("result", ["CONFIRMED", "RETURNED", "MODIFIED", "REVERSED"])
def test_d385_only_a_changed_decision_has_a_new_outcome(result: str) -> None:
    body = {**RECORD, "result": result}
    good, bad = (OUTCOME, {}) if result in ("MODIFIED", "REVERSED") else ({}, OUTCOME)
    AppealDecisionIn.model_validate({**body, **good})
    with pytest.raises(ValidationError):
        AppealDecisionIn.model_validate({**body, **bad})


def test_d382_a_misconduct_case_names_the_item_and_the_doubt() -> None:
    item = {"kind": "FILE", "ref": ID}
    MisconductIn.model_validate({"respondent_id": ID, "item": item, "description": "x" * 50})
    for bad in ({"description": "x" * 49}, {"item": {"kind": "NOTE", "ref": ID}}):
        with pytest.raises(ValidationError):
            MisconductIn.model_validate(
                {"respondent_id": ID, "item": item, "description": "x" * 50, **bad}
            )


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        ({"body": "x"}, True),
        ({"body": "x" * 4000}, True),
        ({"body": "x" * 4001}, False),
        ({"body": ""}, False),
        ({"body": "x", "file_ids": [ID] * 10}, True),
        ({"body": "x", "file_ids": [str(uuid.uuid4()) for _ in range(11)]}, False),
        ({"body": "bad\x00"}, False),
        ({"body": "x", "author_id": ID}, False),
    ],
)
def test_fr_dis_2_statement_in_rules(body: dict[str, Any], ok: bool) -> None:
    if ok:
        StatementIn.model_validate(body)
    else:
        with pytest.raises(ValidationError):
            StatementIn.model_validate(body)


def test_d284_every_dispute_value_has_its_words() -> None:
    assert set(get_args(EvidenceKindName)) == set(EvidenceKind)
    assert set(labels.CATEGORY_LABELS) == set(DisputeCategory)
    assert set(labels.STATUS_LABELS) == set(DisputeStatus)
    assert set(labels.OUTCOME_LABELS) == set(DisputeOutcome)
    assert set(labels.EVIDENCE_LABELS) == set(EvidenceKind)
    assert labels.OUTCOME_LABELS[O.REQUEST_REVISION] == "Revision requested by an admin"
    assert len(set(labels.STATUS_LABELS.values())) == len(labels.STATUS_LABELS)
