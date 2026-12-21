"""A client's public record and the developer's client filters (spec §25.3, §25.10; screen 56)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query

from app.api.deps import acting, rate_limit
from app.schemas.client_trust import (
    EX_PREFERENCES,
    EX_PROFILE,
    EX_RECORDS,
    EX_RESPONSE,
    EX_REVIEWS,
    EX_TRUST_HISTORY,
    ClientRecordOut,
    ClientReviewPage,
    ClientTrustHistory,
    PaymentRecordPage,
    ReviewResponseIn,
    ReviewResponseOut,
    SearchPreferences,
)
from app.schemas.common import error_responses
from app.services import client_reputation, review_responses, search_preferences
from app.services.context import Ctx

router = APIRouter(tags=["clients"])

SignedIn = Annotated[Ctx, Depends(acting("client_reputation.read"))]
Responder = Annotated[Ctx, Depends(acting("review.respond"))]
Developer = Annotated[Ctx, Depends(acting("search_preferences"))]
Cursor = Annotated[str | None, Query(min_length=1, max_length=200)]
Limit = Annotated[int, Query(ge=1, le=50)]


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/clients/{client_id}/profile",
    summary="A client's public profile",
    response_model=ClientRecordOut,
    responses=_ok(EX_PROFILE, 401, 403, 404, 422, 429),
)
async def get_client_profile(client_id: uuid.UUID, ctx: SignedIn) -> ClientRecordOut:
    """Stars, verified payment records, category averages and "would work again" (from three
    answers). Never an amount. Any signed-in user."""
    return await client_reputation.profile(ctx, client_id)


@router.get(
    "/clients/{client_id}/reviews",
    summary="Reviews developers wrote about a client",
    response_model=ClientReviewPage,
    responses=_ok(EX_REVIEWS, 401, 403, 404, 422, 429),
)
async def get_client_reviews(
    client_id: uuid.UUID, ctx: SignedIn, cursor: Cursor = None, limit: Limit = 10
) -> ClientReviewPage:
    """Revealed reviews, newest first, with the client's responses."""
    return await client_reputation.reviews(ctx, client_id, cursor, limit)


@router.get(
    "/clients/{client_id}/payment-records",
    summary="Verified payment records per completed project",
    response_model=PaymentRecordPage,
    responses=_ok(EX_RECORDS, 401, 403, 404, 422, 429),
)
async def get_payment_records(
    client_id: uuid.UUID, ctx: SignedIn, cursor: Cursor = None, limit: Limit = 10
) -> PaymentRecordPage:
    """When each milestone was due and when it was funded and paid. No amounts."""
    return await client_reputation.payment_records(ctx, client_id, cursor, limit)


@router.get(
    "/clients/{client_id}/reputation/history",
    summary="A client's record over the last 12 months",
    response_model=ClientTrustHistory,
    responses=_ok(EX_TRUST_HISTORY, 401, 403, 404, 422, 429),
)
async def get_client_history(client_id: uuid.UUID, ctx: SignedIn) -> ClientTrustHistory:
    return await client_reputation.history(ctx, client_id)


@router.post(
    "/reviews/{review_id}/response",
    summary="Respond to a review about you",
    status_code=201,
    response_model=ReviewResponseOut,
    responses=_ok(EX_RESPONSE, 401, 403, 404, 409, 422, 429, code=201),
    dependencies=[Depends(rate_limit("review_response"))],
)
async def respond_to_review(
    review_id: uuid.UUID,
    ctx: Responder,
    body: Annotated[
        ReviewResponseIn,
        Body(openapi_examples={"response": {"value": {"body": EX_RESPONSE["body"]}}}),
    ],
) -> ReviewResponseOut:
    """Once per review, public, within 30 days of the reveal; it can't be changed. 422
    `CONTENT_REJECTED` when it holds a credential or private information."""
    return await review_responses.respond(ctx, review_id, body)


@router.get(
    "/me/search-preferences",
    summary="Your saved client filters",
    response_model=SearchPreferences,
    responses=_ok(EX_PREFERENCES, 401, 403, 404, 429),
)
async def get_search_preferences(ctx: Developer) -> SearchPreferences:
    return await search_preferences.read(ctx)


@router.put(
    "/me/search-preferences",
    summary="Save your client filters",
    response_model=SearchPreferences,
    responses=_ok(EX_PREFERENCES, 401, 403, 404, 422, 429),
)
async def put_search_preferences(
    ctx: Developer,
    body: Annotated[
        SearchPreferences, Body(openapi_examples={"filters": {"value": EX_PREFERENCES}})
    ],
) -> SearchPreferences:
    """They narrow only your own project search; no client is told."""
    return await search_preferences.save(ctx, body)
