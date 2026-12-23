"""Coding challenges for admins (§7.2, §13.5 screen 53; D281, D312, D313, D327)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.core.coding_rules import (
    CODING_LANGUAGES,
    SOURCE_MAX_BYTES,
    STDIN_MAX_BYTES,
    TESTS_MAX,
    TESTS_MIN,
    utf8_size,
)
from app.schemas.common import StrictRequest

PurposeName = Literal["PRACTICE", "ASSESSMENT"]
VerdictName = Literal["PASSED", "WRONG_ANSWER", "TIME_LIMIT", "MEMORY_LIMIT", "RUNTIME_ERROR"]
CheckStatus = Literal["PASSED", "FAILED", "COMPILE_ERROR", "ERROR"]


class CodeRequest(StrictRequest):
    """A body that carries code or test data, where every space counts: nothing is stripped."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


def _language(value: int) -> int:
    if value not in CODING_LANGUAGES:
        raise ValueError("Choose Python, JavaScript or C++.")
    return value


def _at_most(limit: int, what: str) -> AfterValidator:
    def check(value: str) -> str:
        if utf8_size(value) > limit:
            raise ValueError(f"{what} can be at most {limit // 1024} KB.")
        return value

    return AfterValidator(check)


# Characters first (the published contract), then bytes: one character can take four.
Source = Annotated[str, Field(max_length=SOURCE_MAX_BYTES), _at_most(SOURCE_MAX_BYTES, "Code")]
StdIo = Annotated[str, Field(max_length=STDIN_MAX_BYTES), _at_most(STDIN_MAX_BYTES, "This")]
Title = Annotated[str, Field(min_length=3, max_length=200)]
Statement = Annotated[str, Field(min_length=20, max_length=20000)]
Starter = Annotated[str, Field(max_length=20000)]
LanguageId = Annotated[int, Field(ge=1, le=1000), AfterValidator(_language)]
TimeLimit = Annotated[int, Field(ge=100, le=10000)]
MemoryLimit = Annotated[int, Field(ge=16000, le=512000)]
Duration = Annotated[int, Field(ge=15, le=90)]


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
    purpose: PurposeName
    duration_minutes: int = Field(description="Length of a scored session")
    active: bool
    samples: int = Field(ge=0, description="Tests developers can see")
    hidden: int = Field(ge=0, description="Hidden tests")
    has_solution: bool
    verified: bool = Field(description="The reference solution passed the tests as they are now")
    locked: bool = Field(description="Active, or a scored session on it isn't finished")
    updated_at: datetime


class ChallengeIn(StrictRequest):
    skill_id: uuid.UUID
    title: Title
    statement_md: Statement
    language_id: LanguageId
    starter_code: Starter = ""
    time_limit_ms: TimeLimit = 2000
    memory_limit_kb: MemoryLimit = 128000
    purpose: PurposeName = "PRACTICE"
    duration_minutes: Duration = 45


class ChallengePatch(StrictRequest):
    title: Title | None = None
    statement_md: Statement | None = None
    language_id: LanguageId | None = None
    starter_code: Starter | None = None
    time_limit_ms: TimeLimit | None = None
    memory_limit_kb: MemoryLimit | None = None
    purpose: PurposeName | None = None
    duration_minutes: Duration | None = None


class TestIn(CodeRequest):
    __test__ = False  # not a pytest class despite the name

    stdin: StdIo = ""
    expected_stdout: StdIo
    hidden: bool


class TestsIn(CodeRequest):
    __test__ = False

    tests: Annotated[list[TestIn], Field(min_length=TESTS_MIN, max_length=TESTS_MAX)]


class TestOut(BaseModel):
    __test__ = False

    position: int = Field(ge=1, le=TESTS_MAX)
    stdin: str
    expected_stdout: str
    hidden: bool


class SolutionIn(CodeRequest):
    source: Annotated[Source, Field(min_length=1)]


class CheckedTest(BaseModel):
    position: int
    verdict: VerdictName
    time_ms: int | None
    memory_kb: int | None


class VerificationOut(BaseModel):
    """The last run of the reference solution against every test."""

    status: CheckStatus
    at: datetime
    compile_output: str | None
    tests: list[CheckedTest]


class SolutionOut(BaseModel):
    source: str = Field(description="Empty when there is none yet")
    verified: bool
    verified_at: datetime | None
    last_check: VerificationOut | None
