"""Project agreements and who accepted them (spec §25.1, §25.5; migration 0021; D370).

`terms` and `sha256` never change; a change is a new version and the old one is SUPERSEDED.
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.fair_work_types import AgreementRole, AgreementStatus, sql_in
from app.db.base import Base, UUIDPrimaryKey
from app.models.policies import SHA256_CHECK


class ProjectAgreement(UUIDPrimaryKey, Base):
    __tablename__ = "project_agreements"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    terms: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=AgreementStatus.PROPOSED.value
    )
    # Written by the migration for a project that started before agreements: no acceptances.
    legacy: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    reason: Mapped[str | None] = mapped_column(Text)
    policy_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("policy_documents.id"), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("project_id", "version", name="uq_project_agreements_version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("jsonb_typeof(terms) = 'object'", name="terms_object"),
        CheckConstraint(f"sha256 {SHA256_CHECK}", name="sha256_format"),
        CheckConstraint(f"status IN ({sql_in(AgreementStatus)})", name="status_known"),
        CheckConstraint("char_length(reason) BETWEEN 1 AND 500", name="reason_len"),
        CheckConstraint("version = 1 OR reason IS NOT NULL", name="change_has_reason"),
        CheckConstraint(
            "status <> 'ACCEPTED' OR accepted_at IS NOT NULL", name="accepted_has_time"
        ),
        Index(
            "uq_project_agreements_current",
            "project_id",
            unique=True,
            postgresql_where=text(  # forbidden-ok: constant DDL predicate
                "status <> 'SUPERSEDED'"
            ),
        ),
        Index("ix_project_agreements_policy", "policy_document_id"),
    )


class AgreementAcceptance(UUIDPrimaryKey, Base):
    __tablename__ = "agreement_acceptances"

    agreement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project_agreements.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("agreement_id", "user_id", name="uq_agreement_acceptances_user"),
        CheckConstraint(f"role IN ({sql_in(AgreementRole)})", name="role_known"),
        Index("ix_agreement_acceptances_user", "user_id"),
    )
