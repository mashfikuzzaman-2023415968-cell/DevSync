"""Content for admins (spec §10.2 Admin, §13.5 screen 53; D281). Everyone but a TOTP-verified
admin gets 404 (§14.17). The question-bank CSV (≤ 1 MB, ≤ 500 rows) is a multipart upload."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import StreamingResponse

from app.api.deps import acting, rate_limit
from app.schemas.admin_content import (
    AdminSkill,
    ChallengeIn,
    ChallengeOut,
    ChallengePatch,
    ImportReport,
    SkillIn,
    SkillPatch,
)
from app.schemas.common import error_responses
from app.services import admin_content as svc
from app.services.admin_content import MAX_CSV_BYTES
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.content.read"))]
Editor = Annotated[Ctx, Depends(acting("admin.content.update"))]
CsvFile = Annotated[UploadFile, File(description="UTF-8 CSV, at most 1 MB and 500 rows")]
RATE = [Depends(rate_limit("admin"))]
_S = "4b2d6f8a-0c1e-4a3b-9d5f-7e9a1b3c5d7f"
EX_SKILL = {"id": _S, "name": "React", "domain": "FRONTEND", "active": True, "questions": 42,
            "developers": 17}  # fmt: skip
EX_REPORT = {"rows": 2, "ok": False, "imported": 0,
             "problems": [{"row": 3, "errors": ["options must be distinct"]}]}  # fmt: skip
EX_CHALLENGE = {
    "id": "8d0f2b4c-6e8a-4b1d-9f3c-5e7a9b1d3f5a", "skill_id": _S, "skill": "React",
    "title": "Debounce an input", "statement_md": "Write a hook that debounces a value by ms.",
    "language_id": 63, "starter_code": "", "time_limit_ms": 2000, "memory_limit_kb": 128000,
    "active": False, "updated_at": "2026-12-06T06:00:00Z",
}  # fmt: skip


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


async def _bytes(file: UploadFile) -> bytes:
    return await file.read(MAX_CSV_BYTES + 1)


@router.get("/skills", summary="Skills (admin)", response_model=list[AdminSkill],
            responses=_ok([EX_SKILL], 401, 403, 404, 429), dependencies=RATE)  # fmt: skip
async def list_skills(ctx: Reader) -> list[AdminSkill]:
    """Every skill, active or not, with the questions and developers that use it."""
    return await svc.skills(ctx)


@router.post("/skills", summary="Create a skill", status_code=201, response_model=AdminSkill,
             responses=_ok(EX_SKILL, 401, 403, 404, 409, 422, 429, code=201),
             dependencies=RATE)  # fmt: skip
async def create_skill(body: SkillIn, ctx: Editor) -> AdminSkill:
    """A new active skill in a domain; names are unique."""
    return await svc.create_skill(ctx, body.name, body.domain)


@router.patch("/skills/{skill_id}", summary="Rename or deactivate a skill",
              response_model=AdminSkill, responses=_ok(EX_SKILL, 401, 403, 404, 409, 422, 429),
              dependencies=RATE)  # fmt: skip
async def update_skill(skill_id: uuid.UUID, body: SkillPatch, ctx: Editor) -> AdminSkill:
    """A skill is never deleted (bids, profiles and questions point at it); deactivate it."""
    return await svc.update_skill(ctx, skill_id, body.name, body.active)


@router.post("/question-bank/import/preview", summary="Check a question CSV",
             response_model=ImportReport, responses=_ok(EX_REPORT, 401, 403, 404, 413, 422, 429),
             dependencies=RATE)  # fmt: skip
async def preview_import(file: CsvFile, ctx: Editor) -> ImportReport:
    """Every row checked against the bank's rules; nothing is written. Columns: skill,
    competency, difficulty, text, option_a–option_d, correct (A–D), explanation, code_snippet."""
    return await svc.preview(ctx, await _bytes(file))


@router.post("/question-bank/import", summary="Import a question CSV", status_code=201,
             response_model=ImportReport,
             responses=_ok({**EX_REPORT, "ok": True, "problems": [], "imported": 2},
                           401, 403, 404, 413, 422, 429, code=201),
             dependencies=RATE)  # fmt: skip
async def import_questions(file: CsvFile, ctx: Editor) -> ImportReport:
    """All rows or none (422 lists every problem). Imported questions are drafts, inactive
    until approved."""
    return await svc.import_csv(ctx, await _bytes(file))


@router.get("/question-bank.csv", summary="The question bank as CSV",
            response_class=StreamingResponse,
            responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}},
                       **error_responses(401, 403, 404, 429)},
            dependencies=RATE)  # fmt: skip
async def export_questions(ctx: Reader) -> StreamingResponse:
    """Every question in the import's columns plus status and active; spreadsheet-safe."""
    lines = await svc.export_csv(ctx)
    return StreamingResponse(lines, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": 'attachment; filename="devsync-question-bank.csv"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})  # fmt: skip


@router.get("/coding-challenges", summary="Coding challenges", response_model=list[ChallengeOut],
            responses=_ok([EX_CHALLENGE], 401, 403, 404, 429), dependencies=RATE)  # fmt: skip
async def list_challenges(ctx: Reader) -> list[ChallengeOut]:
    """Metadata only; running challenges arrives in Phase 13, so none is active."""
    return await svc.challenges(ctx)


@router.post("/coding-challenges", summary="Add a coding challenge", status_code=201,
             response_model=ChallengeOut,
             responses=_ok(EX_CHALLENGE, 401, 403, 404, 422, 429, code=201),
             dependencies=RATE)  # fmt: skip
async def create_challenge(body: ChallengeIn, ctx: Editor) -> ChallengeOut:
    """Stored inactive."""
    return await svc.create_challenge(ctx, body)


@router.patch("/coding-challenges/{challenge_id}", summary="Edit a coding challenge",
              response_model=ChallengeOut, responses=_ok(EX_CHALLENGE, 401, 403, 404, 422, 429),
              dependencies=RATE)  # fmt: skip
async def update_challenge(challenge_id: uuid.UUID, body: ChallengePatch,
                           ctx: Editor) -> ChallengeOut:  # fmt: skip
    """Change any field; it stays inactive."""
    return await svc.update_challenge(ctx, challenge_id, body)
