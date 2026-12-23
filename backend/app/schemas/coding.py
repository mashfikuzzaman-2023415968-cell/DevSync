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
from app.schemas.common import StrictRequest

StatusName = Literal[
    "IN_PROGRESS", "QUEUED", "RUNNING", "PASSED", "FAILED", "COMPILE_ERROR", "ERROR"
]


class RunIn(CodeRequest):
    source: Annotated[Source, Field(min_length=1)]
    stdin: StdIo | None = Field(
        default=None, description="Your own input instead of the sample tests (at most 16 KB)"
    )
    session_id: uuid.UUID | None = Field(
        default=None, description="The open session this run belongs to (needs `X-Attempt-Token`)"
    )


class SessionStartIn(StrictRequest):
    """Consent and start in one call (D312)."""

    skill_id: uuid.UUID
    accept_rules: bool
    rules_version: int = Field(ge=1, le=1000)


class SessionStarted(BaseModel):
    attempt_id: uuid.UUID
    token: str = Field(description="This window's token, shown once: send it as X-Attempt-Token")
    deadline_at: datetime


class CodeSubmitIn(CodeRequest):
    attempt_id: uuid.UUID
    source: Source


Counter = Annotated[int, Field(ge=0, le=10_000)]


class AutosaveIn(CodeRequest):
    source: Source
    paste_blocked: Counter = Field(default=0, description="Total so far in this session")
    large_inserts: Counter = Field(default=0, description="Total so far in this session")


class AutosaveOut(BaseModel):
    saved_at: datetime


class SessionPulse(BaseModel):
    """Where an open session stands, by the server's clock."""

    status: Literal["OPEN", "WARNING", "ENDED"]
    focus_leaves: int
    leave_limit: int
    deadline_at: datetime
    server_now: datetime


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


class OpenSession(BaseModel):
    attempt_id: uuid.UUID
    skill: str
    deadline_at: datetime


class CodingOverview(BaseModel):
    open_session: OpenSession | None
    rules_version: int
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


class SessionContent(BaseModel):
    """The problem, for its developer while the session is open, and only then (D313)."""

    challenge_id: uuid.UUID
    title: str
    statement_md: str
    starter_code: str
    source: str = Field(description="The last saved code")
    language_id: int
    time_limit_ms: int
    memory_limit_kb: int
    tests_total: int = Field(description="Including the hidden ones")
    samples: list[SampleOut]
    deadline_at: datetime
    server_now: datetime
    focus_leaves: int
    leave_limit: int


class SessionResult(BaseModel):
    """How a session ended. Of the hidden tests: how many passed, nothing else."""

    score: Decimal | None
    hidden_passed: int | None = Field(description="Null when no test ran")
    hidden_total: int | None
    ended_by: Literal["SUBMITTED", "EXPIRED", "FOCUS_LIMIT"]
    voided: bool
    next_allowed_at: datetime | None = Field(description="Null: now")


class CodingAttemptOut(BaseModel):
    id: uuid.UUID
    skill: str
    content: SessionContent | None = None
    session: SessionResult | None = None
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
