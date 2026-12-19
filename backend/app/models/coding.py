"""Coding challenges: tests, reference solutions, attempts and snapshots (spec §7.2; migration
0020; D312–D314, D331).

- `challenge_tests`, `challenge_solutions`: admins and SYSTEM only (RLS). Developers read sample
  tests through `coding_practice_samples` and `coding_session_content` only.
- `coding_attempts`: a scored session (`scored`) or one run (`session_id` names the session it
  belongs to; null on a practice challenge). Written by SYSTEM only. The output of a hidden test is
  never stored, only its verdict, time and memory (D348).
- `coding_attempt_snapshots`: a session's autosaved code, for resuming and for the admin's replay.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.coding_types import CodingStatus
from app.db.base import Base, Timestamps, UUIDPrimaryKey
from app.models.assessment import TerminatedReason
from app.models.identity import _pg_enum

JUDGED = "'PASSED', 'FAILED', 'COMPILE_ERROR'"


class ChallengeTest(UUIDPrimaryKey, Timestamps, Base):
    """One test of a challenge (D313). `hidden` tests never reach a participant."""

    __tablename__ = "challenge_tests"

    challenge_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("coding_challenges.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    stdin: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    expected_stdout: Mapped[str] = mapped_column(Text, nullable=False)
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")

    __table_args__ = (
        UniqueConstraint("challenge_id", "position", name="uq_challenge_tests_position"),
        CheckConstraint("position BETWEEN 1 AND 10", name="position_range"),
        CheckConstraint("octet_length(stdin) <= 16384", name="stdin_size"),
        CheckConstraint("octet_length(expected_stdout) <= 16384", name="expected_size"),
    )


class ChallengeSolution(Timestamps, Base):
    """The reference solution and the tests it was last proven against (D327)."""

    __tablename__ = "challenge_solutions"

    challenge_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("coding_challenges.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    verified_tests_hash: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # How the last verification went, per test, so an admin sees what to fix. Admins only.
    last_check: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    __table_args__ = (
        CheckConstraint("octet_length(source) BETWEEN 1 AND 65536", name="source_size"),
        CheckConstraint(
            "(verified_tests_hash IS NULL) = (verified_at IS NULL)", name="verified_iff"
        ),
        CheckConstraint("char_length(verified_tests_hash) = 64", name="tests_hash_len"),
    )


class CodingAttempt(UUIDPrimaryKey, Timestamps, Base):
    """A scored session or one run. The server owns every time on it."""

    __tablename__ = "coding_attempts"

    challenge_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("coding_challenges.id"), nullable=False
    )
    # The skill at the start: the 30-day rule and the evidence use this one.
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("coding_attempts.id", ondelete="CASCADE")
    )
    scored: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    status: Mapped[CodingStatus] = mapped_column(
        _pg_enum(CodingStatus, "coding_attempt_status"), nullable=False
    )
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # A run against the developer's own input instead of the sample tests.
    stdin: Mapped[str | None] = mapped_column(Text)

    # Results. `sample_results` is shown to the owner; `hidden_results` to admins only.
    sample_results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    hidden_results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    compile_output: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    passed: Mapped[int | None] = mapped_column(SmallInteger)
    total: Mapped[int | None] = mapped_column(SmallInteger)
    score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    judged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    void_reason: Mapped[str | None] = mapped_column(Text)

    # Sessions only (D331), as `test_attempts` does for role assessments.
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    extra_time_seconds: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    attempt_token_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    retired_token_hashes: Mapped[list[bytes]] = mapped_column(
        ARRAY(LargeBinary), nullable=False, server_default="{}"
    )
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rules_version: Mapped[int | None] = mapped_column(SmallInteger)
    focus_leaves: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    focus_events: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    last_focus_seq: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connection_gaps: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    offline_seconds: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    paste_blocked: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    large_inserts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    terminated_reason: Mapped[TerminatedReason | None] = mapped_column(
        _pg_enum(TerminatedReason, "terminated_reason")
    )
    flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    admin_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    admin_reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        CheckConstraint("octet_length(source) <= 65536", name="source_size"),
        CheckConstraint("octet_length(stdin) <= 16384", name="stdin_size"),
        CheckConstraint("scored OR status <> 'IN_PROGRESS'", name="only_sessions_open"),
        CheckConstraint(
            "NOT scored OR (session_id IS NULL AND stdin IS NULL AND deadline_at IS NOT NULL "
            "AND consent_at IS NOT NULL AND rules_version IS NOT NULL "
            "AND attempt_token_hash IS NOT NULL)",
            name="session_complete",
        ),
        CheckConstraint(
            "(status = 'IN_PROGRESS') = (submitted_at IS NULL)", name="submitted_iff_closed"
        ),
        CheckConstraint(
            "(status IN ('PASSED', 'FAILED', 'COMPILE_ERROR', 'ERROR')) = (judged_at IS NOT NULL)",
            name="judged_iff_final",
        ),
        CheckConstraint(
            f"(score IS NOT NULL) = (scored AND status IN ({JUDGED}))", name="scored_iff_judged"
        ),
        CheckConstraint("score BETWEEN 0 AND 1", name="score_range"),
        CheckConstraint("passed BETWEEN 0 AND total AND total <= 10", name="counts_range"),
        CheckConstraint(
            "voided_at IS NULL OR (scored AND judged_at IS NOT NULL)", name="void_after_judging"
        ),
        CheckConstraint("char_length(void_reason) BETWEEN 20 AND 500", name="void_reason_len"),
        CheckConstraint("octet_length(compile_output) <= 65536", name="compile_output_size"),
        CheckConstraint("char_length(error_code) <= 60", name="error_code_len"),
        CheckConstraint(
            "paste_blocked >= 0 AND large_inserts >= 0 AND offline_seconds >= 0 "
            "AND focus_leaves >= 0",
            name="counters_positive",
        ),
        # One open session, and one run going, per developer (D312).
        Index(
            "uq_coding_attempts_open_session",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'IN_PROGRESS'"),  # forbidden-ok: constant DDL predicate
        ),
        Index(
            "uq_coding_attempts_one_run",
            "user_id",
            unique=True,
            postgresql_where=text(  # forbidden-ok: constant DDL predicate
                "NOT scored AND status IN ('QUEUED', 'RUNNING')"
            ),
        ),
        Index("ix_coding_attempts_user_skill", "user_id", "skill_id", "started_at"),
        Index("ix_coding_attempts_challenge", "challenge_id", "judged_at"),
        Index("ix_coding_attempts_status", "status", "submitted_at"),
        Index("ix_coding_attempts_session", "session_id"),
    )


class CodingAttemptSnapshot(UUIDPrimaryKey, Base):
    """One autosave of a session's code (D331)."""

    __tablename__ = "coding_attempt_snapshots"

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("coding_attempts.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("attempt_id", "seq", name="uq_coding_attempt_snapshots_seq"),
        CheckConstraint("seq >= 1", name="seq_positive"),
        CheckConstraint("octet_length(source) <= 65536", name="source_size"),
    )
