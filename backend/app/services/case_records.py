"""What each case record's hash covers (spec §25.9, policy 11.2; D402).

One function per kind turns a stored row into the content its sha256 is taken over, so the service
that writes a row and the check that verifies it can't drift apart: `seal()` is called by the
writers, `verify()` by the evidence manifest. The content is read from the row as stored, after
any trimming, so it is exactly what a reader gets back.

A row whose text was removed after the retention period (`purged_at`) keeps its hash and is reported
as removed, not as a mismatch.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.core.canonical import sha256_hex
from app.models.fair_work import Appeal, DisputeDecision, DisputeNote, SettlementOffer
from app.models.money import Dispute, DisputeEvidence, DisputeStatement


def _s(value: Any) -> str | None:
    return None if value is None else str(value)


def _ids(values: Any) -> list[str]:
    return [str(v) for v in values or []]


def opening(d: Dispute) -> dict[str, Any]:
    return {
        "project_id": _s(d.project_id), "category": d.category.value,
        "milestone_id": _s(d.milestone_id), "review_id": _s(d.review_id),
        "task_id": _s(d.task_id), "opened_by": _s(d.opened_by),
        "respondent_id": _s(d.respondent_id), "claim": d.claim, "events": d.events or [],
        "requested_outcome": d.requested_outcome, "requested_text": d.requested_text,
        "file_ids": _ids(d.file_ids),
    }  # fmt: skip


def snapshot(e: DisputeEvidence) -> dict[str, Any]:
    return {"dispute_id": _s(e.dispute_id), "kind": e.kind, "snapshot": e.snapshot,
            "file_ids": _ids(e.file_ids)}  # fmt: skip


def statement(s: DisputeStatement) -> dict[str, Any]:
    return {"dispute_id": _s(s.dispute_id), "author_id": _s(s.author_id), "body": s.body,
            "kind": s.kind, "refs": s.refs or {}, "file_ids": _ids(s.file_ids)}  # fmt: skip


def offer(o: SettlementOffer) -> dict[str, Any]:
    return {"dispute_id": _s(o.dispute_id), "offered_by": _s(o.offered_by),
            "outcome": o.outcome, "message": o.message}  # fmt: skip


def note(n: DisputeNote) -> dict[str, Any]:
    return {"dispute_id": _s(n.dispute_id), "author_id": _s(n.author_id), "body": n.body}


def decision(r: DisputeDecision) -> dict[str, Any]:
    return {
        "dispute_id": _s(r.dispute_id), "kind": r.kind, "decided_by": _s(r.decided_by),
        "template_key": r.template_key, "summary": r.summary, "terms_cited": r.terms_cited or [],
        "evidence_considered": r.evidence_considered, "policy_sections": r.policy_sections,
        "checklist": r.checklist, "findings": r.findings, "finding_against": r.finding_against,
        "finding_subjects": _ids(r.finding_subjects), "outcome": r.outcome,
        "explanation": r.explanation, "appeal_result": r.appeal_result,
    }  # fmt: skip


def appeal(a: Appeal) -> dict[str, Any]:
    return {
        "subject": a.subject, "dispute_id": _s(a.dispute_id), "decision_id": _s(a.decision_id),
        "sanction_id": _s(a.sanction_id), "appellant_id": _s(a.appellant_id),
        "parts": list(a.parts), "grounds": a.grounds,
        "overlooked_evidence": a.overlooked_evidence, "procedural_issue": a.procedural_issue,
        "file_ids": _ids(a.file_ids),
    }  # fmt: skip


CONTENT: dict[type, Callable[[Any], dict[str, Any]]] = {
    Dispute: opening, DisputeEvidence: snapshot, DisputeStatement: statement,
    SettlementOffer: offer, DisputeNote: note, DisputeDecision: decision, Appeal: appeal,
}  # fmt: skip


def seal(row: Any) -> str:
    """The row's hash; writers set `row.sha256 = seal(row)` once every field is filled in."""
    return sha256_hex(CONTENT[type(row)](row))


def verify(row: Any) -> bool | None:
    """True when the stored hash still matches, None for a row without one (before Phase 14) or
    whose text was removed after the retention period, False otherwise."""
    if row.sha256 is None or getattr(row, "purged_at", None) is not None:
        return None
    return bool(seal(row) == row.sha256)
