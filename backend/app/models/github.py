"""GitHub evidence of a project (spec §7.5; migration 0020; D318, D344).

Written by the `github.sync` job as SYSTEM, read by the project's participants and admins. No code,
diff, file name, commit message or pull request text is ever stored.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.coding_types import GithubEventKind, GithubSyncStatus
from app.db.base import Base, Timestamps, UUIDPrimaryKey
from app.models.identity import _pg_enum


class GithubStats(UUIDPrimaryKey, Base):
    """One matched member's totals, replaced by each successful sync."""

    __tablename__ = "github_stats"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    developer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    merged_prs: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    opened_prs: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    reviews_given: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    active_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    commits: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "developer_id", name="uq_github_stats_member"),
        CheckConstraint(
            "merged_prs >= 0 AND opened_prs >= 0 AND reviews_given >= 0 "
            "AND active_days >= 0 AND commits >= 0",
            name="counts_positive",
        ),
    )


class GithubEvent(UUIDPrimaryKey, Base):
    """One commit, pull request or review: who and when, never what it says."""

    __tablename__ = "github_events"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[GithubEventKind] = mapped_column(
        _pg_enum(GithubEventKind, "github_event_kind"), nullable=False
    )
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    author_login: Mapped[str | None] = mapped_column(Text)
    developer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state: Mapped[str | None] = mapped_column(Text)
    # Reviews only: whose pull request was reviewed, so reviews of teammates' work count (D332).
    pr_author_login: Mapped[str | None] = mapped_column(Text)
    pr_author_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("project_id", "kind", "external_id", name="uq_github_events_external"),
        CheckConstraint("char_length(external_id) BETWEEN 1 AND 64", name="external_id_len"),
        CheckConstraint(
            "char_length(author_login) <= 100 AND char_length(pr_author_login) <= 100",
            name="login_len",
        ),
        CheckConstraint(
            "(kind = 'PULL_REQUEST') = (state IS NOT NULL) "
            "AND (state IS NULL OR state IN ('OPEN', 'CLOSED', 'MERGED'))",
            name="state_known",
        ),
        CheckConstraint(
            "(merged_at IS NOT NULL) = (state IS NOT NULL AND state = 'MERGED')", name="merged_iff"
        ),
        Index("ix_github_events_project_merged", "project_id", "merged_at"),
        Index("ix_github_events_project_occurred", "project_id", "occurred_at"),
        Index("ix_github_events_developer", "developer_id"),
    )


class GithubSync(Timestamps, Base):
    """The state of one project's sync; its row lock keeps two syncs apart (D319)."""

    __tablename__ = "github_syncs"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[GithubSyncStatus] = mapped_column(
        _pg_enum(GithubSyncStatus, "github_sync_status"), nullable=False, server_default="NEVER"
    )
    message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_try_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    manual_allowed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    etags: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")

    __table_args__ = (
        CheckConstraint("char_length(message) <= 300", name="message_len"),
        CheckConstraint("jsonb_typeof(etags) = 'object'", name="etags_object"),
    )
