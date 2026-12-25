"""Public homepage data and client error reports (spec §13.11, §15.7).

The anonymous GETs here answer with an ETag and `Cache-Control: private, no-cache`, and with
a bodiless 304 when `If-None-Match` names the current body (D455, `core/etag.py`).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.deps import DbSession, principal_of, rate_limit
from app.core import etag
from app.core.errors import DomainError, ErrorCode
from app.core.redis import get_cache_redis
from app.schemas.common import Page, error_responses
from app.schemas.marketplace import ProjectCard, ProjectDetail
from app.schemas.public import ClientErrorReport, PublicStats
from app.services import marketplace as market
from app.services.client_errors import record_client_error
from app.services.public_stats import get_public_stats

router = APIRouter(tags=["public"])

MAX_REPORT_BYTES = 8 * 1024
NOT_MODIFIED: dict[int | str, dict[str, Any]] = {
    304: {"description": "Not modified: `If-None-Match` named the current ETag."}
}


@router.get(
    "/public/stats",
    summary="Live numbers for the homepage",
    response_model=PublicStats,
    response_model_exclude_none=True,
    dependencies=[Depends(rate_limit("public_stats"))],
    responses={
        200: {"content": {"application/json": {"example": {"developers": 42}}}},
        **NOT_MODIFIED,
        **error_responses(429),
    },
)
async def public_stats(request: Request, db: DbSession) -> Response:
    """Aggregate counts only, cached for 5 minutes (TTL only, D471); absent numbers are
    omitted."""
    stats = await get_public_stats(db, get_cache_redis())  # cache entry only (D452)
    return etag.json_response(request, stats.model_dump_json(exclude_none=True))


def _limit_body(request: Request) -> None:
    length = request.headers.get("content-length")
    if length is None or not length.isdigit() or int(length) > MAX_REPORT_BYTES:
        raise DomainError(code=ErrorCode.PAYLOAD_TOO_LARGE)


@router.post(
    "/client-errors",
    summary="Report a frontend error",
    status_code=204,
    dependencies=[Depends(_limit_body), Depends(rate_limit("client_errors"))],
    responses={**error_responses(403, 413, 422, 429)},
)
async def client_errors(request: Request, report: ClientErrorReport) -> Response:
    """Sanitized and logged for the team; nothing is stored or returned."""
    p = principal_of(request)
    record_client_error(report, str(p.user_id) if p else None)
    return Response(status_code=204)


@router.get(
    "/public/projects",
    summary="Public list of open projects",
    response_model=Page[ProjectCard],
    responses={
        200: {"content": {"application/json": {"example": {"items": [], "next_cursor": None}}}},
        **NOT_MODIFIED,
        **error_responses(422),
    },
)
async def public_projects(
    request: Request,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=200)] = None,
    cursor: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Response:
    """Open projects for anyone (limited columns, never any bid data). The plain first page is
    cached (D454); search text and cursors are not."""
    if not q and cursor is None:
        text = await market.public_first_page(db, limit)
    else:
        text = (await market.search(db, q=q, cursor=cursor, limit=limit)).model_dump_json()
    return etag.json_response(request, text)


@router.get(
    "/public/projects/{project_id}",
    summary="Public view of one open project",
    response_model=ProjectDetail,
    responses={
        200: {"content": {"application/json": {"example": {}}}},
        **NOT_MODIFIED,
        **error_responses(404, 422),
    },
)
async def public_project(request: Request, db: DbSession, project_id: uuid.UUID) -> Response:
    """Limited columns, the published plan and never any bid data; who the client is only for
    signed-in callers (so the response varies by cookie)."""
    text = await market.public_project_json(
        db, project_id, signed_in=principal_of(request) is not None
    )
    return etag.json_response(request, text, vary_cookie=True)
