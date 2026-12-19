"""Coding challenges as developers see them (spec §10.2, §13.5 screen 14; D312–D314).

Nothing here has a field for a hidden test or for the title of a scored problem outside its open
session: what isn't in the schema can't leak.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.admin_challenges import CodeRequest, Source, StdIo, VerdictName

StatusName = Literal[
    "IN_PROGRESS", "QUEUED", "RUNNING", "PASSED", "FAILED", "COMPILE_ERROR", "ERROR"
]


class RunIn(CodeRequest):
    source: Annotated[Source, Field(min_length=1)]
    stdin: StdIo | None = Field(
        default=None, description="Your own input instead of the sample tests (at most 16 KB)"
    )


class AttemptQueued(BaseModel):
    """Follow `job_id` with `GET /jobs/{id}`; the result is at `GET /coding-attempts/{id}`."""

    attempt_id: uuid.UUID
    job_id: uuid.UUID


class SampleOut(BaseModel):
    ordinal: int
    stdin: str
    expected_stdout: str


class PracticeItem(BaseModel):
    id: uuid.UUID
    title: str
    skill: str
    language_id: int


class PracticeOut(PracticeItem):
    """An active practice challenge."""

    statement_md: str = Field(description="Plain text; code between lines of three backticks")
    starter_code: str
    time_limit_ms: int
    memory_limit_kb: int
    samples: list[SampleOut]


class SkillCoding(BaseModel):
    """What a developer may do for one skill. Scored problems are never named."""

    skill_id: uuid.UUID
    skill: str
    available: bool = Field(description="Enough scored problems are active to offer a session")
    next_allowed_at: datetime | None = Field(description="Null: now")
    last_score: Decimal | None
    last_at: datetime | None


class CodingOverview(BaseModel):
    skills: list[SkillCoding]
    practice: list[PracticeItem]


class CodeTestResult(BaseModel):
    """One sample test, or your own input (`ordinal` 0). Never a hidden test."""

    ordinal: int
    verdict: VerdictName
    time_ms: int | None
    memory_kb: int | None
    stdout: str
    stderr: str
    truncated: bool


class CodingAttemptOut(BaseModel):
    id: uuid.UUID
    scored: bool
    status: StatusName
    custom_input: bool
    results: list[CodeTestResult]
    passed: int | None
    total: int | None
    compile_output: str | None
    message: str | None = Field(description="What happened, when we couldn't run the code")
    submitted_at: datetime | None
    judged_at: datetime | None
