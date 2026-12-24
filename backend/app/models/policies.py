"""Policy documents and who accepted them (spec §25.1, §25.4; migration 0021; D368, D369).

A document is immutable once PUBLISHED, except its legal review, which is recorded once.
Acceptances are append-only. Hashes are the canonical SHA-256 of title and sections (D402).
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
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.fair_work_types import LegalReview, PolicyKind, PolicyStatus, sql_in
from app.db.base import Base, Timestamps, UUIDPrimaryKey
from app.models.identity import UserRole, _pg_enum

SHA256_CHECK = "~ '^[0-9a-f]{64}$'"


class PolicyDocument(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "policy_documents"

    kind: Mapped[PolicyKind] = mapped_column(_pg_enum(PolicyKind, "policy_kind"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    sections: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    summary_of_changes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    material: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=PolicyStatus.DRAFT.value
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    legal_review: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=LegalReview.PENDING.value
    )
    legal_review_note: Mapped[str | None] = mapped_column(Text)
    legal_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("kind", "version", name="uq_policy_documents_kind_version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("char_length(title) BETWEEN 3 AND 200", name="title_len"),
        CheckConstraint("jsonb_typeof(sections) = 'array'", name="sections_array"),
        CheckConstraint(f"sha256 {SHA256_CHECK}", name="sha256_format"),
        CheckConstraint("char_length(summary_of_changes) <= 1000", name="summary_len"),
        CheckConstraint(f"status IN ({sql_in(PolicyStatus)})", name="status_known"),
        CheckConstraint(
            "(status = 'PUBLISHED') = (published_at IS NOT NULL AND effective_at IS NOT NULL)",
            name="published_iff",
        ),
        CheckConstraint("effective_at >= published_at", name="effective_after_publish"),
        CheckConstraint(f"legal_review IN ({sql_in(LegalReview)})", name="legal_review_known"),
        CheckConstraint(
            "(legal_review = 'REVIEWED') = "
            "(legal_reviewed_at IS NOT NULL AND legal_review_note IS NOT NULL)",
            name="legal_review_iff",
        ),
        CheckConstraint("char_length(legal_review_note) <= 1000", name="legal_review_note_len"),
        Index("ix_policy_documents_current", "kind", "status", "effective_at"),
    )


class PolicyAcceptance(UUIDPrimaryKey, Base):
    __tablename__ = "policy_acceptances"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("policy_documents.id"), nullable=False
    )
    kind: Mapped[PolicyKind] = mapped_column(_pg_enum(PolicyKind, "policy_kind"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[UserRole] = mapped_column(_pg_enum(UserRole, "user_role"), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    checkbox_text_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    role_ack_keys: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "document_id", name="uq_policy_acceptances_user_document"),
        CheckConstraint(f"checkbox_text_sha256 {SHA256_CHECK}", name="checkbox_sha256_format"),
        CheckConstraint("cardinality(role_ack_keys) BETWEEN 1 AND 10", name="role_ack_count"),
        Index("ix_policy_acceptances_document", "document_id"),
        Index("ix_policy_acceptances_user_kind", "user_id", "kind", "version"),
    )
