"""The stages of a dispute for its parties (spec §25.6.3, §25.10): asking for a formal case,
settlement offers, accepting a decision and appealing it. Someone who isn't a party gets 404 for
the case. Every action answers with the case as it then stands."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.api.deps import acting, case_limit, rate_limit
from app.api.v1.admin_disputes import EX_PREVIEW
from app.api.v1.disputes import EX_VIEW
from app.schemas.common import error_responses
from app.schemas.dispute_process import AppealIn, OfferIn, OfferPreviewIn
from app.schemas.dispute_views import AppealList, CaseView, OfferList
from app.schemas.disputes import PreviewOut
from app.services import appeals, dispute_decisions, dispute_offers, dispute_stages
from app.services import dispute_views as views
from app.services.context import Ctx

router = APIRouter(tags=["disputes"])
Party = Annotated[Ctx, Depends(acting("dispute.statement"))]
IdempotencyKey = Annotated[
    uuid.UUID,
    Header(alias="Idempotency-Key", description="A UUID per intent; a repeat changes nothing."),
]
ERRORS = error_responses(401, 403, 404, 409, 422, 429)
_ID = "4a3b2c1d-0e9f-4a8b-9c7d-6e5f4a3b2c1d"
EX_OUTCOME = {
    "kind": "PARTIAL", "release_bp": 6000, "extra_days": None, "due_date": None,
    "released_paisa": 1368000, "refund_paisa": 912000, "your_amount_paisa": 912000, "shares": [],
    "unmet_criteria": [],
}  # fmt: skip
EX_OFFER = {
    "id": _ID, "offered_by": "Rahim Uddin", "mine": True, "outcome": EX_OUTCOME,
    "message": "Most of the screens are there.", "status": "OPEN",
    "created_at": "2026-12-04T07:00:00Z", "responded_at": None,
}  # fmt: skip
EX_OFFER_IN = {"outcome": {"kind": "PARTIAL", "release_bp": 6000}, "preview_hash": "0" * 64,
               "message": "Most of the screens are there."}  # fmt: skip
GROUNDS = "The decision doesn't mention the change request of 2 December, which lists both screens."
EX_APPEAL = {
    "id": _ID, "dispute_id": "3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b", "appellant": "Arif Hossain",
    "mine": True, "parts": ["OUTCOME"], "grounds": GROUNDS, "overlooked_evidence": None,
    "procedural_issue": None, "file_ids": [], "status": "FILED", "result": None,
    "created_at": "2026-12-14T07:00:00Z", "decided_at": None,
}  # fmt: skip


def _json(example: object) -> dict[str, object]:
    return {"content": {"application/json": {"example": example}}}


def _body(example: object) -> dict[str, object]:
    return {"requestBody": _json(example)}


CASE = {200: _json(EX_VIEW), **ERRORS}


@router.post("/disputes/{dispute_id}/escalate", summary="Ask for a formal case",
             response_model=CaseView, responses=CASE)  # fmt: skip
async def escalate(dispute_id: uuid.UUID, ctx: Party, idempotency_key: IdempotencyKey) -> CaseView:
    """Either party, during direct resolution. An open offer ends with the stage."""
    await dispute_stages.escalate(ctx, dispute_id, str(idempotency_key))
    return await views.get_case(ctx, dispute_id)


@router.get("/disputes/{dispute_id}/offers", summary="Settlement offers",
            response_model=OfferList, responses={200: _json({"items": [EX_OFFER]}), **ERRORS},
)  # fmt: skip
async def list_offers(dispute_id: uuid.UUID, ctx: Party) -> OfferList:
    """Every offer of the case, oldest first."""
    return await views.list_offers(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/offers/preview", summary="Preview a settlement offer",
             response_model=PreviewOut, responses={200: _json(EX_PREVIEW), **ERRORS},
             openapi_extra=_body({"outcome": EX_OFFER_IN["outcome"]}),
             dependencies=[Depends(rate_limit("api_authenticated"))])  # fmt: skip
async def preview_offer(dispute_id: uuid.UUID, body: OfferPreviewIn, ctx: Party) -> PreviewOut:
    """What accepting it would do. Nothing is written."""
    return await dispute_offers.preview(ctx, dispute_id, body.outcome)


@router.post("/disputes/{dispute_id}/offers", summary="Offer to settle", status_code=201,
             response_model=CaseView, responses={201: _json(EX_VIEW), **ERRORS},
             openapi_extra=_body(EX_OFFER_IN),
             dependencies=[Depends(case_limit("settlement_offer"))])  # fmt: skip
async def make_offer(dispute_id: uuid.UUID, body: OfferIn, ctx: Party) -> CaseView:
    """One open offer per case, five a day. Send the preview's hash: if anything changed since,
    409 PREVIEW_STALE."""
    await dispute_offers.make(ctx, dispute_id, body)
    return await views.get_case(ctx, dispute_id)


@router.post("/offers/{offer_id}/accept", summary="Accept a settlement offer",
             response_model=CaseView, responses=CASE)  # fmt: skip
async def accept_offer(
    offer_id: uuid.UUID, ctx: Party, idempotency_key: IdempotencyKey
) -> CaseView:
    """The other side. The result is carried out at once, the case is settled and nobody can
    appeal it."""
    case = await dispute_offers.accept(ctx, offer_id, str(idempotency_key))
    return await views.get_case(ctx, case)


@router.post("/offers/{offer_id}/decline", summary="Decline a settlement offer",
             response_model=CaseView, responses=CASE)  # fmt: skip
async def decline_offer(
    offer_id: uuid.UUID, ctx: Party, idempotency_key: IdempotencyKey
) -> CaseView:
    """The other side; the case goes on."""
    case = await dispute_offers.decline(ctx, offer_id, str(idempotency_key))
    return await views.get_case(ctx, case)


@router.post("/offers/{offer_id}/withdraw", summary="Withdraw a settlement offer",
             response_model=CaseView, responses=CASE)  # fmt: skip
async def withdraw_offer(
    offer_id: uuid.UUID, ctx: Party, idempotency_key: IdempotencyKey
) -> CaseView:
    """Its author, while nobody has answered it."""
    case = await dispute_offers.take_back(ctx, offer_id, str(idempotency_key))
    return await views.get_case(ctx, case)


@router.post("/disputes/{dispute_id}/accept-decision", summary="Accept the decision",
             response_model=CaseView, responses=CASE)  # fmt: skip
async def accept_decision(
    dispute_id: uuid.UUID, ctx: Party, idempotency_key: IdempotencyKey
) -> CaseView:
    """Ends your right to appeal this decision. Once every party has accepted, what was waiting is
    carried out."""
    await dispute_decisions.accept(ctx, dispute_id, str(idempotency_key))
    return await views.get_case(ctx, dispute_id)


@router.get("/disputes/{dispute_id}/appeals", summary="Appeals of a dispute",
            response_model=AppealList, responses={200: _json({"items": [EX_APPEAL]}), **ERRORS},
)  # fmt: skip
async def list_appeals(dispute_id: uuid.UUID, ctx: Party) -> AppealList:
    """Every appeal of the case, oldest first."""
    return await views.list_appeals(ctx, dispute_id)


@router.post("/disputes/{dispute_id}/appeals", summary="Appeal the decision", status_code=201,
             response_model=CaseView, responses={201: _json(EX_VIEW), **ERRORS},
             openapi_extra=_body({"parts": ["OUTCOME"], "grounds": GROUNDS}),
             dependencies=[Depends(rate_limit("appeal"))])  # fmt: skip
async def file_appeal(dispute_id: uuid.UUID, body: AppealIn, ctx: Party) -> CaseView:
    """Once per decision and party, until the date in the decision. A senior admin with no part in
    the case reviews it; what the decision hasn't carried out yet waits."""
    await appeals.file(ctx, dispute_id, body)
    return await views.get_case(ctx, dispute_id)


@router.post("/appeals/{appeal_id}/withdraw", summary="Withdraw an appeal",
             response_model=CaseView, responses=CASE)  # fmt: skip
async def withdraw_appeal(appeal_id: uuid.UUID, ctx: Party) -> CaseView:
    """The person who filed it, before an admin takes it."""
    return await views.get_case(ctx, await appeals.take_back(ctx, appeal_id))
