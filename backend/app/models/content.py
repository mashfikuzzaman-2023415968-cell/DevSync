"""Admin content and analytics tables added in Phase 12 (spec §7.2, §19; D280, D281).

- `coding_challenges`: the metadata admins manage in Content (screen 53). Running a challenge
  (Judge0, hidden tests) is Phase 13's; a challenge is inactive until an admin activates it.
- `simulation_runs`: the result of one `analytics.simulate` job (§19 E3) for Fairness analytics.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Timestamps, UUIDPrimaryKey


class CodingChallenge(UUIDPrimaryKey, Timestamps, Base):
    """§7.2 `coding_challenges` (metadata only in Phase 12, D281)."""

    __tablename__ = "coding_challenges"

    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    statement_md: Mapped[str] = mapped_column(Text, nullable=False)
    language_id: Mapped[int] = mapped_column(Integer, nullable=False)
    starter_code: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    time_limit_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default="2000")
    memory_limit_kb: Mapped[int] = mapped_column(Integer, nullable=False, server_default="128000")
    # Content, not user data: no reference to users, so a demo reset keeps it (the audit log
    # records who made each change).
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    __table_args__ = (
        CheckConstraint("char_length(title) BETWEEN 3 AND 200", name="title_len"),
        CheckConstraint("char_length(statement_md) BETWEEN 20 AND 20000", name="statement_len"),
        CheckConstraint("char_length(starter_code) <= 20000", name="starter_code_len"),
        CheckConstraint("language_id BETWEEN 1 AND 1000", name="language_range"),
        CheckConstraint("time_limit_ms BETWEEN 100 AND 10000", name="time_limit_range"),
        CheckConstraint("memory_limit_kb BETWEEN 16000 AND 512000", name="memory_limit_range"),
        Index("ix_coding_challenges_skill", "skill_id"),
    )


class SimulationRun(UUIDPrimaryKey, Base):
    """One `analytics.simulate` result (§19 E3, D280); admins only (RLS)."""

    __tablename__ = "simulation_runs"

    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("ix_simulation_runs_created", "created_at"),)
