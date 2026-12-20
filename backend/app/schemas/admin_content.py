"""Content for admins (§7.2, §13.5 screen 53; D281): skills, the question bank's CSV import and
export, coding-challenge metadata."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequest

DomainName = Literal["FRONTEND", "BACKEND", "DATABASE", "MOBILE", "DESIGN", "TESTING", "DEVOPS",
                     "DATA"]  # fmt: skip
SkillName = Annotated[str, Field(min_length=2, max_length=60)]


class AdminSkill(BaseModel):
    id: uuid.UUID
    name: str
    domain: DomainName
    active: bool
    questions: int = Field(ge=0)
    developers: int = Field(ge=0)


class SkillIn(StrictRequest):
    name: SkillName
    domain: DomainName


class SkillPatch(StrictRequest):
    name: SkillName | None = None
    active: bool | None = None


class RowProblem(BaseModel):
    row: int = Field(ge=1, description="The CSV line (the header is line 1)")
    errors: list[str]


class ImportReport(BaseModel):
    rows: int = Field(ge=0)
    ok: bool
    problems: list[RowProblem]
    imported: int = Field(0, ge=0)


class ChallengeOut(BaseModel):
    id: uuid.UUID
    skill_id: uuid.UUID
    skill: str
    title: str
    statement_md: str
    language_id: int
    starter_code: str
    time_limit_ms: int
    memory_limit_kb: int
    active: bool
    updated_at: datetime


class ChallengeIn(StrictRequest):
    skill_id: uuid.UUID
    title: Annotated[str, Field(min_length=3, max_length=200)]
    statement_md: Annotated[str, Field(min_length=20, max_length=20000)]
    language_id: Annotated[int, Field(ge=1, le=1000)]
    starter_code: Annotated[str, Field(max_length=20000)] = ""
    time_limit_ms: Annotated[int, Field(ge=100, le=10000)] = 2000
    memory_limit_kb: Annotated[int, Field(ge=16000, le=512000)] = 128000


class ChallengePatch(StrictRequest):
    title: Annotated[str, Field(min_length=3, max_length=200)] | None = None
    statement_md: Annotated[str, Field(min_length=20, max_length=20000)] | None = None
    language_id: Annotated[int, Field(ge=1, le=1000)] | None = None
    starter_code: Annotated[str, Field(max_length=20000)] | None = None
    time_limit_ms: Annotated[int, Field(ge=100, le=10000)] | None = None
    memory_limit_kb: Annotated[int, Field(ge=16000, le=512000)] | None = None
