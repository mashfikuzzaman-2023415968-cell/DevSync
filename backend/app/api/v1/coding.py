"""Coding challenges for developers (spec §10.2, §13.5 screen 14; D312–D314)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.api.deps import acting, rate_limit
from app.schemas.coding import (
    AttemptQueued,
    AutosaveIn,
    AutosaveOut,
    CodeSubmitIn,
    CodingAttemptOut,
    CodingOverview,
    PracticeOut,
    RunIn,
    SessionPulse,
    SessionStarted,
    SessionStartIn,
)
from app.schemas.common import error_responses
from app.schemas.role_assessments import FocusEventIn, HeartbeatIn
from app.services import coding as svc
from app.services import coding_sessions as sessions
from app.services.context import Ctx

router = APIRouter(tags=["coding"])
Taker = Annotated[Ctx, Depends(acting("coding.take"))]
Viewer = Annotated[Ctx, Depends(acting("coding.view"))]
Token = Annotated[
    str | None, Header(alias="X-Attempt-Token", max_length=200, description="The window's token")
]

_CHALLENGE = "8d0f2b4c-6e8a-4b1d-9f3c-5e7a9b1d3f5a"
_ATTEMPT = "9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c6b"
EX_ITEM = {"id": _CHALLENGE, "title": "Sum of a list", "skill": "FastAPI", "language_id": 71}
EX_OVERVIEW = {
    "open_session": None, "rules_version": 1,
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
    "id": _ATTEMPT, "skill": "FastAPI", "content": None, "session": None, "scored": False,
    "status": "FAILED", "custom_input": False,
    "results": [{"ordinal": 1, "verdict": "WRONG_ANSWER", "time_ms": 18, "memory_kb": 9216,
                 "stdout": "5\n", "stderr": "", "truncated": False}],
    "passed": 0, "total": 1, "compile_output": None, "message": None,
    "submitted_at": "2026-12-20T06:00:00Z", "judged_at": "2026-12-20T06:00:02Z",
}  # fmt: skip
EX_STARTED = {"attempt_id": _ATTEMPT, "token": "a 43-character window token",
              "deadline_at": "2026-12-20T06:45:00Z"}  # fmt: skip
EX_PULSE = {
    "status": "WARNING",
    "focus_leaves": 1,
    "leave_limit": 3,
    "deadline_at": "2026-12-20T06:45:00Z",
    "server_now": "2026-12-20T06:10:00Z",
}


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
async def run_code(
    challenge_id: uuid.UUID, body: RunIn, ctx: Taker, x_attempt_token: Token = None
) -> AttemptQueued:
    """Runs your code against the sample tests, or your own input. Never scored; one run at a
    time, 30 an hour. Inside a scored session send `session_id` and the window's token."""
    return await sessions.run(ctx, challenge_id, body, x_attempt_token)


@router.post("/coding-assessments", summary="Start a scored session", status_code=201,
             response_model=SessionStarted,
             responses=_ok(EX_STARTED, 409, 422, code=201))  # fmt: skip
async def start_session(body: SessionStartIn, ctx: Taker) -> SessionStarted:
    """Accept the rules and start the clock. The server picks the problem; one session per skill
    every 30 days, one open assessment of any kind at a time."""
    return await sessions.start(ctx, body)


@router.post("/coding-challenges/{challenge_id:uuid}/submissions", summary="Submit a session",
             status_code=202, response_model=AttemptQueued,
             responses=_ok(EX_QUEUED, 409, 413, 422, 429, code=202),
             dependencies=[Depends(rate_limit("coding_submit"))])  # fmt: skip
async def submit_session(
    challenge_id: uuid.UUID, body: CodeSubmitIn, ctx: Taker, x_attempt_token: Token = None
) -> AttemptQueued:
    """The one final submission of a session: it ends, and your code is scored against every
    test, hidden ones included."""
    return await sessions.submit(ctx, challenge_id, body, x_attempt_token)


@router.get("/coding-attempts/{attempt_id:uuid}", summary="A run or a session",
            response_model=CodingAttemptOut, responses=_ok(EX_ATTEMPT, 422))  # fmt: skip
async def read_attempt(attempt_id: uuid.UUID, ctx: Viewer) -> CodingAttemptOut:
    """A run's result; the problem of your open session; or how your session ended. Admins may
    read anyone's result."""
    return await sessions.attempt(ctx, attempt_id)


@router.post("/coding-attempts/{attempt_id:uuid}/resume", summary="Resume a session",
             response_model=SessionStarted, responses=_ok(EX_STARTED, 409, 422))  # fmt: skip
async def resume_session(attempt_id: uuid.UUID, ctx: Taker) -> SessionStarted:
    """A new window token; any other window of this session stops."""
    return await sessions.resume(ctx, attempt_id)


@router.put("/coding-attempts/{attempt_id:uuid}/autosave", summary="Save a session's code",
            response_model=AutosaveOut,
            responses=_ok({"saved_at": "2026-12-20T06:10:00Z"}, 409, 413, 422, 429))  # fmt: skip
async def autosave(
    attempt_id: uuid.UUID, body: AutosaveIn, ctx: Taker, x_attempt_token: Token = None
) -> AutosaveOut:
    """Keeps the code, which is what is scored if the time runs out. Six a minute."""
    return await sessions.autosave(ctx, attempt_id, body, x_attempt_token)


@router.post("/coding-attempts/{attempt_id:uuid}/focus-events", summary="Report a leave",
             response_model=SessionPulse, responses=_ok(EX_PULSE, 409, 422))  # fmt: skip
async def focus_event(
    attempt_id: uuid.UUID, body: FocusEventIn, ctx: Taker, x_attempt_token: Token = None
) -> SessionPulse:
    """Two warnings; the third leave ends the session and scores the last saved code."""
    return await sessions.focus_event(ctx, attempt_id, body, x_attempt_token)


@router.post("/coding-attempts/{attempt_id:uuid}/heartbeat", summary="Keep a session alive",
             response_model=SessionPulse, responses=_ok(EX_PULSE, 409, 422))  # fmt: skip
async def heartbeat(
    attempt_id: uuid.UUID, _body: HeartbeatIn, ctx: Taker, x_attempt_token: Token = None
) -> SessionPulse:
    """Every 15 seconds; answers the server's time and deadline."""
    return await sessions.heartbeat(ctx, attempt_id, x_attempt_token)
