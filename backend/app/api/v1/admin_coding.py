"""Scored coding sessions for admins (spec §10.2 Admin; D331): the review queue, one session with
its replay and matches, mark reviewed, void. Everyone but a TOTP-verified admin gets 404."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.api.deps import acting, rate_limit
from app.schemas.admin_coding import SessionDetail, SessionItem, SnapshotOut, VoidIn
from app.schemas.common import error_responses
from app.services import admin_coding as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin/coding-attempts", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.coding.read"))]
Reviewer = Annotated[Ctx, Depends(acting("admin.coding.review"))]
Voider = Annotated[Ctx, Depends(acting("admin.coding.void"))]
RATE = [Depends(rate_limit("admin"))]
EX_ITEM = {
    "attempt_id": "5f1c2a7e-3b9d-4e60-8c1f-7a2b9d4e6f80",
    "candidate_id": "0d3b5c7e-9f1a-4b2c-8d4e-6f8a0b2c4d6e", "candidate_name": "Nadia Rahman",
    "skill": "FastAPI", "challenge": "Merge overlapping intervals", "status": "FAILED",
    "started_at": "2026-12-20T06:00:00Z", "submitted_at": "2026-12-20T06:31:00Z",
    "score": "0.833", "ended_by": "SUBMITTED", "flagged": True, "focus_leaves": 1,
    "offline_seconds": 0, "large_inserts": 0, "reviewed_at": None, "voided": False,
}  # fmt: skip
EX_SNAPSHOT = {"seq": 1, "at": "2026-12-20T06:05:00Z", "source": "n = int(input())"}
EX_DETAIL = {
    **EX_ITEM, "language_id": 71, "deadline_at": "2026-12-20T06:45:00Z", "extra_time_seconds": 0,
    "passed": 5, "total": 6, "connection_gaps": 0, "paste_blocked": 2,
    "focus_events": [{"seq": 1, "type": "WINDOW_BLUR", "server_at": "2026-12-20T06:12:00Z",
                      "client_at": None}],
    "source": "n = int(input())", "compile_output": None,
    "tests": [{"ordinal": 1, "hidden": False, "verdict": "PASSED", "time_ms": 21,
               "memory_kb": 9216}],
    "snapshots": [{"seq": 1, "at": "2026-12-20T06:05:00Z"}],
    "matches": [{"flag_id": "7a9c1e3b-5d7f-4a1c-9e3b-5d7f9a1c3e5b", "status": "OPEN",
                 "similarity": "0.9310", "reference": False,
                 "other_attempt_id": "2c4e6a8b-0d1f-4c3e-8a5b-7d9f1b3c5e7a",
                 "other_name": "Arif Hasan", "other_submitted_at": "2026-12-19T08:00:00Z",
                 "other_source": "k = int(input())"}],
    "void_reason": None, "can_void": True,
}  # fmt: skip


def _ok(example: object, *errors: int) -> dict[int | str, dict[str, object]]:
    return {
        200: {"content": {"application/json": {"example": example}}},
        **error_responses(401, 403, 404, 422, 429, *errors),
    }


@router.get("", summary="Scored coding sessions", response_model=list[SessionItem],
            responses=_ok([EX_ITEM]), dependencies=RATE)  # fmt: skip
async def list_sessions(
    ctx: Reader,
    flagged: Annotated[bool | None, Query()] = None,
    skill_id: Annotated[uuid.UUID | None, Query()] = None,
) -> list[SessionItem]:
    """Newest first; `flagged=true` is the review queue."""
    return await svc.sessions(ctx, flagged=flagged, skill_id=skill_id)


@router.get("/{attempt_id:uuid}", summary="One scored coding session",
            response_model=SessionDetail, responses=_ok(EX_DETAIL), dependencies=RATE)  # fmt: skip
async def get_session(attempt_id: uuid.UUID, ctx: Reader) -> SessionDetail:
    """Signals, every verdict, the code and what it resembles."""
    return await svc.detail(ctx, attempt_id)


@router.get("/{attempt_id:uuid}/snapshots/{seq}", summary="One saved version of the code",
            response_model=SnapshotOut, responses=_ok(EX_SNAPSHOT),
            dependencies=RATE)  # fmt: skip
async def get_snapshot(
    attempt_id: uuid.UUID, seq: Annotated[int, Path(ge=1, le=1_000_000)], ctx: Reader
) -> SnapshotOut:
    """For the replay; deleted 180 days after judging."""
    return await svc.snapshot(ctx, attempt_id, seq)


@router.post("/{attempt_id:uuid}/review", summary="Mark a session reviewed",
             response_model=SessionDetail, responses=_ok(EX_DETAIL, 409),
             dependencies=RATE)  # fmt: skip
async def review_session(attempt_id: uuid.UUID, ctx: Reviewer) -> SessionDetail:
    """It leaves the waiting part of the queue; nothing else changes."""
    return await svc.mark_reviewed(ctx, attempt_id)


@router.post("/{attempt_id:uuid}/void", summary="Void a session",
             response_model=SessionDetail, responses=_ok(EX_DETAIL, 409),
             dependencies=RATE)  # fmt: skip
async def void_session(attempt_id: uuid.UUID, body: VoidIn, ctx: Voider) -> SessionDetail:
    """Needs a fresh authenticator code. The score stops counting and the developer is told."""
    return await svc.void(ctx, attempt_id, body)
