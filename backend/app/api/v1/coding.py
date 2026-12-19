"""Coding challenges for developers (spec §10.2, §13.5 screen 14; D312–D314)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import acting, rate_limit
from app.schemas.coding import (
    AttemptQueued,
    CodingAttemptOut,
    CodingOverview,
    PracticeOut,
    RunIn,
)
from app.schemas.common import error_responses
from app.services import coding as svc
from app.services.context import Ctx

router = APIRouter(tags=["coding"])
Taker = Annotated[Ctx, Depends(acting("coding.take"))]
Viewer = Annotated[Ctx, Depends(acting("coding.view"))]

_CHALLENGE = "8d0f2b4c-6e8a-4b1d-9f3c-5e7a9b1d3f5a"
_ATTEMPT = "9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c6b"
EX_ITEM = {"id": _CHALLENGE, "title": "Sum of a list", "skill": "FastAPI", "language_id": 71}
EX_OVERVIEW = {
    "skills": [{"skill_id": "0b7d4c1e-2f3a-4b5c-8d9e-0f1a2b3c4d5e", "skill": "FastAPI",
                "available": True, "next_allowed_at": None, "last_score": "0.833",
                "last_at": "2026-11-10T06:00:00Z"}],
    "practice": [EX_ITEM],
}  # fmt: skip
EX_CHALLENGE = {
    **EX_ITEM, "statement_md": "Read n numbers and print their sum.",
    "starter_code": "n = int(input())\n", "time_limit_ms": 2000, "memory_limit_kb": 128000,
    "samples": [{"ordinal": 1, "stdin": "3\n1 2 3\n", "expected_stdout": "6\n"}],
}  # fmt: skip
EX_QUEUED = {"attempt_id": _ATTEMPT, "job_id": "0b7c1a52-8d1e-4f55-9a3e-2f1c6f2d9b10"}
EX_ATTEMPT = {
    "id": _ATTEMPT, "scored": False, "status": "FAILED", "custom_input": False,
    "results": [{"ordinal": 1, "verdict": "WRONG_ANSWER", "time_ms": 18, "memory_kb": 9216,
                 "stdout": "5\n", "stderr": "", "truncated": False}],
    "passed": 0, "total": 1, "compile_output": None, "message": None,
    "submitted_at": "2026-12-20T06:00:00Z", "judged_at": "2026-12-20T06:00:02Z",
}  # fmt: skip


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(401, 403, 404, *errors),
    }


@router.get("/coding-challenges", summary="Coding challenges", response_model=CodingOverview,
            responses=_ok(EX_OVERVIEW))  # fmt: skip
async def list_challenges(ctx: Taker) -> CodingOverview:
    """Practice challenges, and for each skill whether you can take a scored coding assessment now
    or from when. Scored problems are never listed."""
    return await svc.overview(ctx)


@router.get("/coding-challenges/{challenge_id:uuid}", summary="A practice challenge",
            response_model=PracticeOut, responses=_ok(EX_CHALLENGE, 422))  # fmt: skip
async def read_challenge(challenge_id: uuid.UUID, ctx: Taker) -> PracticeOut:
    """The statement, starter code, limits and sample tests."""
    return await svc.challenge(ctx, challenge_id)


@router.post("/coding-challenges/{challenge_id:uuid}/runs", summary="Run code", status_code=202,
             response_model=AttemptQueued,
             responses=_ok(EX_QUEUED, 409, 413, 422, 429, code=202),
             dependencies=[Depends(rate_limit("coding_practice"))])  # fmt: skip
async def run_code(challenge_id: uuid.UUID, body: RunIn, ctx: Taker) -> AttemptQueued:
    """Runs your code against the sample tests, or your own input. Never scored; one run at a
    time, 30 an hour."""
    return await svc.run(ctx, challenge_id, body)


@router.get("/coding-attempts/{attempt_id:uuid}", summary="A run's result",
            response_model=CodingAttemptOut, responses=_ok(EX_ATTEMPT, 422))  # fmt: skip
async def read_attempt(attempt_id: uuid.UUID, ctx: Viewer) -> CodingAttemptOut:
    """Your own run or session; admins may read anyone's."""
    return await svc.attempt(ctx, attempt_id)
