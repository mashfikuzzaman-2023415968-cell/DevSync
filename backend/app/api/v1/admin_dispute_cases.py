"""Handling a dispute as an admin (spec §25.6.3–25.6.7, §25.10; policy 14). Everyone but a
TOTP-verified admin gets 404. An admin with a stake in the case gets 403 `CONFLICT_OF_INTEREST`
with the reason; decisions need a step-up and an `Idempotency-Key`. Every action answers with the
case as it then stands."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query

from app.api.deps import acting, only_query, rate_limit
from app.api.v1.admin_disputes import EX_DETAIL, EX_PREVIEW
from app.schemas.common import error_responses
from app.schemas.dispute_process import (
    CHECKS,
    AppealDecisionIn,
    AssignIn,
    CaseDecisionIn,
    CaseReasonIn,
    ClaimIn,
    CloseIn,
    DecisionPreviewIn,
    InfoRequestIn,
    MisconductIn,
    NoteIn,
)
from app.schemas.dispute_views import (
    AdminCaseDetail,
    AppealQueue,
    DisputeOverview,
    NoteList,
    TemplateList,
)
from app.schemas.disputes import PreviewOut
from app.services import appeals, dispute_decisions
from app.services import dispute_investigation as cases
from app.services import dispute_views as views
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(rate_limit("admin"))])
Reader = Annotated[Ctx, Depends(acting("admin.dispute.read"))]
Handler = Annotated[Ctx, Depends(acting("admin.dispute.resolve"))]
IdempotencyKey = Annotated[
    uuid.UUID,
    Header(alias="Idempotency-Key", description="A UUID per decision; a repeat changes nothing."),
]
ERRORS = error_responses(401, 403, 404, 409, 422, 429)
_ID = "4a3b2c1d-0e9f-4a8b-9c7d-6e5f4a3b2c1d"
_USER = "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f"
_AT = "2026-12-07T07:00:00Z"
EX_RECORD = {
    "template_key": "work_fails_requirements",
    "summary": "Two of the agreed screens are missing their filters.",
    "terms_cited": ["m2.c1"], "evidence_considered": [{"kind": "SNAPSHOT", "ref": "SUBMISSIONS"}],
    "policy_sections": ["9.5"], "checklist": dict.fromkeys(CHECKS, True),
    "findings": "The submitted work doesn't meet the first acceptance criterion.",
    "finding_against": "DEVELOPER", "finding_subjects": [_USER],
    "explanation": "The agreement makes acceptance depend on the listed criteria, and one of them "
    "isn't met.",
}  # fmt: skip
EX_OUTCOME_IN = {"outcome": {"kind": "PARTIAL", "release_bp": 6000}}
EX_OVERVIEW = {
    "total": 14, "open": 5, "pending_responses": 2, "under_investigation": 2,
    "awaiting_appeal": 1, "resolved_30_days": 4, "resolved_total": 9, "average_days": 8.4,
    "median_days": 7.1, "unassigned": 1, "senior_review": 0, "overdue": 1, "mine": 1,
}  # fmt: skip
EX_TEMPLATE = {
    "key": "payment_client_responsible", "situation": "Payment dispute, client responsible",
    "finding": "The milestone met the documented acceptance criteria.",
    "decision": "Payment release is authorized through the applicable platform process.",
    "reason": "No supported contractual basis for withholding the payment was established.",
}  # fmt: skip
EX_NOTE = {"id": _ID, "author": "Farhana Admin", "created_at": _AT,
           "body": "Check the change request of 2 December."}  # fmt: skip
EX_QUEUE = {
    "id": _ID, "dispute_id": "3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b",
    "project_title": "Inventory dashboard", "category": "MILESTONE_QUALITY",
    "appellant": "Arif Hossain", "status": "FILED", "amount_paisa": 2280000, "reviewer": None,
    "conflict": None, "created_at": _AT,
}  # fmt: skip


def _json(example: object) -> dict[str, object]:
    return {"content": {"application/json": {"example": example}}}


def _body(example: object) -> dict[str, object]:
    return {"requestBody": _json(example)}


CASE = {200: _json(EX_DETAIL), **ERRORS}
WHY = {"reason": "I know one of the people in this project."}


@router.get("/disputes/overview", summary="The dispute dashboard", response_model=DisputeOverview,
            responses={200: _json(EX_OVERVIEW), **ERRORS})  # fmt: skip
async def overview(ctx: Reader) -> DisputeOverview:
    """How many cases wait for whom, and how long cases took over the last 90 days."""
    return await views.overview(ctx)


@router.get("/decision-templates", summary="Decision templates", response_model=TemplateList,
            responses={200: _json({"items": [EX_TEMPLATE]}), **ERRORS})  # fmt: skip
async def decision_templates(ctx: Reader) -> TemplateList:
    """Words to start a decision record from. A template never chooses the result, the evidence or
    a check."""
    return views.templates(ctx)


@router.post("/disputes/{dispute_id}/claim", summary="Take a case", response_model=AdminCaseDetail,
             responses=CASE, openapi_extra=_body({"no_conflict": True}))  # fmt: skip
async def claim(dispute_id: uuid.UUID, body: ClaimIn, ctx: Handler) -> AdminCaseDetail:
    """You confirm that you have no personal relationship with either party, no financial interest
    in the outcome, did not take part in this project and have no other conflict of interest."""
    await cases.claim(ctx, dispute_id)
    return await views.admin_case(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/assign", summary="Assign a case",
             response_model=AdminCaseDetail, responses=CASE,
             openapi_extra=_body({"admin_id": _USER}))  # fmt: skip
async def assign(dispute_id: uuid.UUID, body: AssignIn, ctx: Handler) -> AdminCaseDetail:
    """A senior admin gives the case to an admin with no stake in it."""
    await cases.assign(ctx, dispute_id, body.admin_id)
    return await views.admin_case(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/recuse", summary="Step back from a case",
             response_model=AdminCaseDetail, responses=CASE, openapi_extra=_body(WHY))  # fmt: skip
async def recuse(dispute_id: uuid.UUID, body: CaseReasonIn, ctx: Handler) -> AdminCaseDetail:
    """You can't take the same case again."""
    await cases.recuse(ctx, dispute_id, body.reason)
    return await views.admin_case(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/senior-review", summary="Refer a case to a senior admin",
             response_model=AdminCaseDetail, responses=CASE,
             openapi_extra=_body({"reason": "The amount and the facts need a second look."}),
)  # fmt: skip
async def senior_review(dispute_id: uuid.UUID, body: CaseReasonIn, ctx: Handler) -> AdminCaseDetail:
    """Only a senior admin may decide it from then on."""
    await cases.senior_review(ctx, dispute_id, body.reason)
    return await views.admin_case(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/info-requests", summary="Ask a party a question",
             status_code=201, response_model=AdminCaseDetail,
             responses={201: _json(EX_DETAIL), **ERRORS},
             openapi_extra=_body({"addressed_to": _USER, "question":
                                  "Which browsers did you test the filters in?"}))  # fmt: skip
async def ask(dispute_id: uuid.UUID, body: InfoRequestIn, ctx: Handler) -> AdminCaseDetail:
    """During the investigation. The case goes on if nobody answers in time."""
    await cases.ask(ctx, dispute_id, body)
    return await views.admin_case(ctx, dispute_id)


@router.get("/disputes/{dispute_id}/notes", summary="A case's private notes",
            response_model=NoteList, responses={200: _json({"items": [EX_NOTE]}), **ERRORS},
)  # fmt: skip
async def list_notes(dispute_id: uuid.UUID, ctx: Reader) -> NoteList:
    """For admins only; never evidence."""
    return await views.notes(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/notes", summary="Add a private note", status_code=201,
             response_model=NoteList, responses={201: _json({"items": [EX_NOTE]}), **ERRORS},
             openapi_extra=_body({"body": EX_NOTE["body"]}))  # fmt: skip
async def add_note(dispute_id: uuid.UUID, body: NoteIn, ctx: Handler) -> NoteList:
    """The investigator."""
    await cases.note(ctx, dispute_id, body.body)
    return await views.notes(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/decision/preview", summary="Preview a dispute decision",
             response_model=PreviewOut, responses={200: _json(EX_PREVIEW), **ERRORS},
             openapi_extra=_body(EX_OUTCOME_IN))  # fmt: skip
async def preview_decision(
    dispute_id: uuid.UUID, body: DecisionPreviewIn, ctx: Handler
) -> PreviewOut:
    """What the result would do now: who gets what in paisa, and every state change. Nothing is
    written."""
    return await dispute_decisions.preview(ctx, dispute_id, body.outcome)


@router.post("/disputes/{dispute_id}/decision", summary="Decide a case",
             response_model=AdminCaseDetail, responses=CASE,
             openapi_extra=_body({**EX_RECORD, **EX_OUTCOME_IN, "preview_hash": "0" * 64}),
)  # fmt: skip
async def decide(
    dispute_id: uuid.UUID, body: CaseDecisionIn, ctx: Handler, idempotency_key: IdempotencyKey
) -> AdminCaseDetail:
    """Step-up required. The record needs all nine checks, evidence, a policy section and the
    result's preview hash. What an appeal could change waits until the time to appeal has ended."""
    await dispute_decisions.decide(ctx, dispute_id, body, str(idempotency_key))
    return await views.admin_case(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/escalate-misconduct",
             summary="Open a case about an item that isn't genuine", status_code=201,
             response_model=AdminCaseDetail, responses={201: _json(EX_DETAIL), **ERRORS},
             openapi_extra=_body({"respondent_id": _USER, "item": {"kind": "FILE", "ref": _ID},
                                  "description": "The file's dates don't fit the submission it is "
                                  "said to come from."}))  # fmt: skip
async def escalate_misconduct(
    dispute_id: uuid.UUID, body: MisconductIn, ctx: Handler
) -> AdminCaseDetail:
    """Against the person who submitted it, who is heard like anyone else. Another admin handles
    the new case; this one goes on."""
    await cases.escalate_misconduct(ctx, dispute_id, body)
    return await views.admin_case(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/close", summary="Close a case",
             response_model=AdminCaseDetail, responses=CASE,
             openapi_extra=_body({"note": "Everything was carried out."}))  # fmt: skip
async def close(dispute_id: uuid.UUID, body: CloseIn, ctx: Handler) -> AdminCaseDetail:
    """The investigator or a senior admin, once nothing is left to wait for; read-only after."""
    await cases.close(ctx, dispute_id, body.note)
    return await views.admin_case(ctx, dispute_id)


# --------------------------------------------------------------------------- appeals


@router.get("/appeals", summary="The appeal queue", response_model=AppealQueue,
            responses={200: _json({"items": [EX_QUEUE], "total": 1, "next_cursor": None}),
                       **error_responses(400), **ERRORS},
            dependencies=[Depends(only_query("cursor"))])  # fmt: skip
async def appeal_queue(
    ctx: Reader, cursor: Annotated[str | None, Query(max_length=200)] = None
) -> AppealQueue:
    """Appeals still to be decided, the oldest first, with why you can't take one."""
    return await views.appeal_queue(ctx, cursor)


@router.post("/appeals/{appeal_id}/claim", summary="Take an appeal",
             response_model=AdminCaseDetail, responses=CASE,
             openapi_extra=_body({"no_conflict": True}))  # fmt: skip
async def claim_appeal(appeal_id: uuid.UUID, body: ClaimIn, ctx: Handler) -> AdminCaseDetail:
    """A senior admin who neither investigated nor decided the case. Every open appeal of the case
    is decided together."""
    return await views.admin_case(ctx, await appeals.claim(ctx, appeal_id))


@router.post("/appeals/{appeal_id}/decision/preview", summary="Preview a changed result",
             response_model=PreviewOut, responses={200: _json(EX_PREVIEW), **ERRORS},
             openapi_extra=_body(EX_OUTCOME_IN))  # fmt: skip
async def preview_appeal(appeal_id: uuid.UUID, body: DecisionPreviewIn, ctx: Handler) -> PreviewOut:
    """For an appeal that changes or reverses the decision. Nothing is written."""
    return await appeals.preview(ctx, appeal_id, body.outcome)


@router.post("/appeals/{appeal_id}/decision", summary="Decide an appeal",
             response_model=AdminCaseDetail, responses=CASE,
             openapi_extra=_body({**EX_RECORD, "result": "CONFIRMED"}))  # fmt: skip
async def decide_appeal(
    appeal_id: uuid.UUID, body: AppealDecisionIn, ctx: Handler, idempotency_key: IdempotencyKey
) -> AdminCaseDetail:
    """Step-up required. Confirm the decision, change or reverse it with a new, previewed result,
    or send the case back once to a different investigator."""
    case = await appeals.decide(ctx, appeal_id, body, str(idempotency_key))
    return await views.admin_case(ctx, case)
