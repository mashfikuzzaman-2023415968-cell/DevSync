"""Reviews (spec §10.2 Reviews; D224–D226, D240, D247).

Blind until every expected review is in or the window closes (D225); written once by the
reviewer during the window; contested by the reviewee within `review.contest_days` of the reveal.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends

from app.api.deps import acting, rate_limit
from app.schemas.client_analytics import EX_CLIENT_ANALYTICS, ClientAnalytics
from app.schemas.common import error_responses
from app.schemas.post_mortem import EX_POST_MORTEM, PostMortemForClient, PostMortemForMember
from app.schemas.reviews import (
    EX_CLIENT_REPUTATION,
    EX_CONTEST,
    EX_CONTEST_IN,
    EX_REVIEW,
    EX_REVIEW_IN,
    EX_REVIEW_LIST,
    EX_REVIEW_STATUS,
    ClientReputationOut,
    ContestIn,
    ContestOut,
    ReviewIn,
    ReviewList,
    ReviewOut,
    ReviewStatusOut,
)
from app.services import client_analytics, client_reputation, contests, post_mortem
from app.services import reviews as svc
from app.services.context import Ctx

router = APIRouter(tags=["reviews"])

Reader = Annotated[Ctx, Depends(acting("review.read"))]
Writer = Annotated[Ctx, Depends(acting("review.write"))]
Contester = Annotated[Ctx, Depends(acting("review.contest"))]
PostMortemReader = Annotated[Ctx, Depends(acting("postmortem.read"))]
SignedIn = Annotated[Ctx, Depends(acting("client_reputation.read"))]
ClientReader = Annotated[Ctx, Depends(acting("client_analytics.read"))]


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


@router.get(
    "/projects/{project_id}/reviews/pending",
    summary="Review status and the reviews you still owe",
    response_model=ReviewStatusOut,
    responses=_ok(EX_REVIEW_STATUS, 401, 403, 404, 409, 422, 429),
)
async def review_status(project_id: uuid.UUID, ctx: Reader) -> ReviewStatusOut:
    """The window, "N of M submitted", whether reviews are revealed, and your pending reviews
    (participants and admins; 409 before the window opens)."""
    return await svc.status(ctx, project_id)


@router.post(
    "/projects/{project_id}/reviews",
    summary="Submit a review",
    status_code=201,
    response_model=ReviewOut,
    responses=_ok(EX_REVIEW, 401, 403, 404, 409, 422, 429, code=201),
    dependencies=[Depends(rate_limit("review"))],
)
async def submit_review(
    project_id: uuid.UUID,
    ctx: Writer,
    body: Annotated[ReviewIn, Body(openapi_examples={"client": {"value": EX_REVIEW_IN}})],
) -> ReviewOut:
    """Once per person you review, while the window is open; it can't be changed afterwards.
    409 `REVIEW_EXISTS` for a second review, `INVALID_STATE` after the window closes."""
    return await svc.submit(ctx, project_id, body)


@router.get(
    "/projects/{project_id}/reviews",
    summary="Reviews of a project",
    response_model=ReviewList,
    responses=_ok(EX_REVIEW_LIST, 401, 403, 404, 409, 422, 429),
)
async def list_reviews(project_id: uuid.UUID, ctx: Reader) -> ReviewList:
    """Your own reviews until they are revealed; then every revealed review."""
    return await svc.list_reviews(ctx, project_id)


@router.post(
    "/reviews/{review_id}/contest",
    summary="Contest a review about you",
    status_code=201,
    response_model=ContestOut,
    responses=_ok(EX_CONTEST, 401, 403, 404, 409, 422, 429, code=201),
    dependencies=[Depends(rate_limit("review"))],
)
async def contest_review(
    review_id: uuid.UUID,
    ctx: Contester,
    body: Annotated[ContestIn, Body(openapi_examples={"reviewee": {"value": EX_CONTEST_IN}})],
) -> ContestOut:
    """The person reviewed, once, within the contest period after the reveal. The review
    doesn't count until an admin decides. 409 `CONTEST_EXISTS` or `INVALID_STATE`."""
    return await contests.contest(ctx, review_id, body)


@router.get(
    "/projects/{project_id}/post-mortem",
    summary="The project's post-mortem",
    response_model=PostMortemForClient | PostMortemForMember,
    responses=_ok(EX_POST_MORTEM, 401, 403, 404, 409, 422, 429),
)
async def get_post_mortem(
    project_id: uuid.UUID, ctx: PostMortemReader
) -> PostMortemForClient | PostMortemForMember:
    """Planned vs actual, delays and their causes, team changes and each member's reputation
    change, once the project is completed (participants and admins). The client sees the
    budget; a member sees only their own payments."""
    return await post_mortem.post_mortem(ctx, project_id)


@router.get(
    "/clients/{client_id}/reputation",
    summary="A client's rating",
    response_model=ClientReputationOut,
    responses=_ok(EX_CLIENT_REPUTATION, 401, 403, 404, 422, 429),
)
async def get_client_reputation(client_id: uuid.UUID, ctx: SignedIn) -> ClientReputationOut:
    """How developers rated this client, from completed projects ("New client" before the
    first). Any signed-in user."""
    return await client_reputation.read(ctx, client_id)


@router.get(
    "/me/client-analytics",
    summary="Your projects in numbers",
    response_model=ClientAnalytics,
    responses=_ok(EX_CLIENT_ANALYTICS, 401, 403, 404, 422, 429),
)
async def get_client_analytics(ctx: ClientReader) -> ClientAnalytics:
    """On-time rate, spend against budget, revisions per milestone and the ratings you gave,
    over your started projects (clients only)."""
    return await client_analytics.analytics(ctx)
