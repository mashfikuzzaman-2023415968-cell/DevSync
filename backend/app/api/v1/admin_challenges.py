"""Coding challenges for admins (spec §10.2 Admin, §13.5 screen 53; D281, D313, D327). Everyone
but a TOTP-verified admin gets 404 (§14.17). Hidden tests and reference solutions are served here
and nowhere else."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import acting, rate_limit
from app.schemas.admin_challenges import (
    ChallengeIn,
    ChallengeOut,
    ChallengePatch,
    SolutionIn,
    SolutionOut,
    TestOut,
    TestsIn,
)
from app.schemas.common import error_responses
from app.schemas.jobs import JobRef
from app.services import admin_challenges as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin/coding-challenges", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.content.read"))]
Editor = Annotated[Ctx, Depends(acting("admin.content.update"))]
RATE = [Depends(rate_limit("admin"))]
EX_CHALLENGE = {
    "id": "8d0f2b4c-6e8a-4b1d-9f3c-5e7a9b1d3f5a",
    "skill_id": "4b2d6f8a-0c1e-4a3b-9d5f-7e9a1b3c5d7f", "skill": "FastAPI",
    "title": "Merge overlapping intervals",
    "statement_md": "Read n intervals and print them merged, one per line.",
    "language_id": 71, "starter_code": "", "time_limit_ms": 2000, "memory_limit_kb": 128000,
    "purpose": "ASSESSMENT", "duration_minutes": 30, "active": False, "samples": 2, "hidden": 4,
    "has_solution": True, "verified": True, "locked": False, "updated_at": "2026-12-20T06:00:00Z",
}  # fmt: skip
EX_TESTS = [
    {"position": 1, "stdin": "1\n1 2\n", "expected_stdout": "1 2\n", "hidden": False},
    {"position": 2, "stdin": "2\n1 3\n2 4\n", "expected_stdout": "1 4\n", "hidden": True},
]
EX_SOLUTION = {
    "source": "print(input())", "verified": True, "verified_at": "2026-12-20T06:00:00Z",
    "last_check": {"status": "PASSED", "at": "2026-12-20T06:00:00Z", "compile_output": None,
                   "tests": [{"position": 1, "verdict": "PASSED", "time_ms": 21,
                              "memory_kb": 9216}]},
}  # fmt: skip
EX_JOB = {"job_id": "0b7c1a52-8d1e-4f55-9a3e-2f1c6f2d9b10"}


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(401, 403, 404, 422, 429, *errors),
    }


@router.get("", summary="Coding challenges", response_model=list[ChallengeOut],
            responses=_ok([EX_CHALLENGE]), dependencies=RATE)  # fmt: skip
async def list_challenges(ctx: Reader) -> list[ChallengeOut]:
    """Every challenge with what it still needs before it can go live."""
    return await svc.challenges(ctx)


@router.post("", summary="Add a coding challenge", status_code=201, response_model=ChallengeOut,
             responses=_ok(EX_CHALLENGE, code=201), dependencies=RATE)  # fmt: skip
async def create_challenge(body: ChallengeIn, ctx: Editor) -> ChallengeOut:
    """Stored inactive, without tests or a solution."""
    return await svc.create(ctx, body)


@router.patch("/{challenge_id:uuid}", summary="Edit a coding challenge",
              response_model=ChallengeOut, responses=_ok(EX_CHALLENGE, 409),
              dependencies=RATE)  # fmt: skip
async def update_challenge(challenge_id: uuid.UUID, body: ChallengePatch,
                           ctx: Editor) -> ChallengeOut:  # fmt: skip
    """The title and duration can always change. Anything that decides a score can't while the
    challenge is active or a session on it isn't finished (409), and ends its verification."""
    return await svc.update(ctx, challenge_id, body)


@router.get("/{challenge_id:uuid}/tests", summary="A challenge's tests",
            response_model=list[TestOut], responses=_ok(EX_TESTS), dependencies=RATE)  # fmt: skip
async def read_tests(challenge_id: uuid.UUID, ctx: Reader) -> list[TestOut]:
    """Samples and hidden tests, in order."""
    return await svc.tests(ctx, challenge_id)


@router.put("/{challenge_id:uuid}/tests", summary="Save a challenge's tests",
            response_model=list[TestOut], responses=_ok(EX_TESTS, 409, 413),
            dependencies=RATE)  # fmt: skip
async def save_tests(challenge_id: uuid.UUID, body: TestsIn, ctx: Editor) -> list[TestOut]:
    """Replaces the whole ordered list: 4–10 tests, 1–3 of them samples, at least 3 hidden and
    more hidden than samples."""
    return await svc.save_tests(ctx, challenge_id, body.tests)


@router.get("/{challenge_id:uuid}/solution", summary="A challenge's reference solution",
            response_model=SolutionOut, responses=_ok(EX_SOLUTION), dependencies=RATE)  # fmt: skip
async def read_solution(challenge_id: uuid.UUID, ctx: Reader) -> SolutionOut:
    """The solution and how its last verification went, per test."""
    return await svc.solution(ctx, challenge_id)


@router.put("/{challenge_id:uuid}/solution", summary="Save a reference solution",
            response_model=SolutionOut, responses=_ok(EX_SOLUTION, 409, 413),
            dependencies=RATE)  # fmt: skip
async def save_solution(challenge_id: uuid.UUID, body: SolutionIn, ctx: Editor) -> SolutionOut:
    """At most 64 KB. It has to be verified again."""
    return await svc.save_solution(ctx, challenge_id, body.source)


@router.post("/{challenge_id:uuid}/verify", summary="Verify a challenge", status_code=202,
             response_model=JobRef, responses=_ok(EX_JOB, 409, code=202),
             dependencies=RATE)  # fmt: skip
async def verify_challenge(challenge_id: uuid.UUID, ctx: Editor) -> JobRef:
    """Runs the reference solution against every test in a job; follow it with `GET /jobs/{id}`."""
    return await svc.request_verification(ctx, challenge_id)


@router.post("/{challenge_id:uuid}/activate", summary="Activate a challenge",
             response_model=ChallengeOut, responses=_ok(EX_CHALLENGE, 409),
             dependencies=RATE)  # fmt: skip
async def activate_challenge(challenge_id: uuid.UUID, ctx: Editor) -> ChallengeOut:
    """Needs a solution verified against the current tests, runnable limits and an active skill."""
    return await svc.activate(ctx, challenge_id)


@router.post("/{challenge_id:uuid}/deactivate", summary="Deactivate a challenge",
             response_model=ChallengeOut, responses=_ok(EX_CHALLENGE),
             dependencies=RATE)  # fmt: skip
async def deactivate_challenge(challenge_id: uuid.UUID, ctx: Editor) -> ChallengeOut:
    """Always allowed. Sessions already open go on."""
    return await svc.deactivate(ctx, challenge_id)
