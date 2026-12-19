"""Content for admins (§7.2, §13.5 screen 53; D281): skills, the question bank's CSV import and
export. Coding challenges are in `admin_challenges`."""

from __future__ import annotations

import uuid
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
