"""Offers, investigations, decisions, appeals, sanctions, reports and client history (spec §25.1,
§25.3, §25.6–25.9; migration 0021; D376–D389, D418, D420).

Records that a decision rests on are append-only by trigger. SYSTEM writes every row here; who may
read is in the migration's policies (a reporter is never readable by the person reported).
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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.fair_work_types import (
    AppealPart,
    AppealResult,
    AppealStatus,
    AppealSubject,
    AssignmentAction,
    BannedKind,
    DecisionKind,
    FindingAgainst,
    InfoRequestStatus,
    OfferStatus,
    ReportAction,
    ReportCategory,
    ReportStatus,
    ReportTarget,
    ResponseStatus,
    SanctionKind,
    SanctionScope,
    SanctionSource,
    SanctionStatus,
    sql_in,
)
from app.db.base import Base, UUIDPrimaryKey
from app.models.identity import _pg_enum
from app.models.policies import SHA256_CHECK


def _user(*, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(ForeignKey("users.id"), nullable=nullable)


def _now() -> Mapped[Any]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _dispute() -> Mapped[Any]:
    return mapped_column(ForeignKey("disputes.id", ondelete="CASCADE"), nullable=False)


def _files() -> Mapped[Any]:
    return mapped_column(ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}")


class ClientReputationHistory(UUIDPrimaryKey, Base):
    """A client's shown values over time; a row only when one of them changed (D376)."""

    __tablename__ = "client_reputation_history"

    client_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    display_stars: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    completed_projects: Mapped[int] = mapped_column(Integer, nullable=False)
    pay_on_time: Mapped[int] = mapped_column(Integer, nullable=False)
    pay_late: Mapped[int] = mapped_column(Integer, nullable=False)
    open_payment_disputes: Mapped[int] = mapped_column(Integer, nullable=False)
    wwa_percent: Mapped[int | None] = mapped_column(SmallInteger)
    reason_code: Mapped[str] = mapped_column(Text, nullable=False)
    reason_text: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("display_stars BETWEEN 0 AND 5", name="stars_range"),
        CheckConstraint(
            "completed_projects >= 0 AND pay_on_time >= 0 AND pay_late >= 0 "
            "AND open_payment_disputes >= 0",
            name="counts_nonneg",
        ),
        CheckConstraint("wwa_percent BETWEEN 0 AND 100", name="wwa_range"),
        CheckConstraint("reason_code ~ '^[A-Z_]{3,40}$'", name="reason_code_format"),
        CheckConstraint("char_length(reason_text) BETWEEN 1 AND 200", name="reason_text_len"),
        Index("ix_client_reputation_history_client_at", "client_id", "at"),
    )


class ReviewResponse(UUIDPrimaryKey, Base):
    """The client's one public answer to a review about them (D377)."""

    __tablename__ = "review_responses"

    review_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False
    )
    author_id: Mapped[uuid.UUID] = _user()
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=ResponseStatus.VISIBLE.value
    )
    hidden_reason: Mapped[str | None] = mapped_column(Text)
    hidden_by: Mapped[uuid.UUID | None] = _user(nullable=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        UniqueConstraint("review_id", name="uq_review_responses_review"),
        CheckConstraint("char_length(body) BETWEEN 20 AND 1000", name="body_len"),
        CheckConstraint(f"status IN ({sql_in(ResponseStatus)})", name="status_known"),
        CheckConstraint(
            "(status = 'HIDDEN_BY_ADMIN') = (hidden_reason IS NOT NULL AND hidden_by IS NOT NULL "
            "AND hidden_at IS NOT NULL)",
            name="hidden_iff",
        ),
        CheckConstraint("char_length(hidden_reason) BETWEEN 20 AND 1000", name="hidden_reason_len"),
        Index("ix_review_responses_author", "author_id", "created_at"),
    )


class SettlementOffer(UUIDPrimaryKey, Base):
    __tablename__ = "settlement_offers"

    dispute_id: Mapped[uuid.UUID] = _dispute()
    offered_by: Mapped[uuid.UUID] = _user()
    outcome: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    preview_hash: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=OfferStatus.OPEN.value)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint("jsonb_typeof(outcome) = 'object'", name="outcome_object"),
        CheckConstraint("char_length(preview_hash) BETWEEN 1 AND 128", name="preview_hash_len"),
        CheckConstraint("char_length(message) <= 1000", name="message_len"),
        CheckConstraint(f"status IN ({sql_in(OfferStatus)})", name="status_known"),
        CheckConstraint("(status = 'OPEN') = (responded_at IS NULL)", name="responded_iff"),
        CheckConstraint(f"sha256 {SHA256_CHECK}", name="sha256_format"),
        Index(
            "uq_settlement_offers_open",
            "dispute_id",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),  # forbidden-ok: constant DDL predicate
        ),
        Index("ix_settlement_offers_dispute", "dispute_id", "created_at"),
        Index("ix_settlement_offers_offered_by", "offered_by"),
    )


class DisputeAssignment(UUIDPrimaryKey, Base):
    __tablename__ = "dispute_assignments"

    dispute_id: Mapped[uuid.UUID] = _dispute()
    admin_id: Mapped[uuid.UUID] = _user()
    action: Mapped[str] = mapped_column(Text, nullable=False)
    no_conflict_declared: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    reason: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint(f"action IN ({sql_in(AssignmentAction)})", name="action_known"),
        CheckConstraint("action <> 'CLAIMED' OR no_conflict_declared", name="claim_declares"),
        CheckConstraint("char_length(reason) BETWEEN 1 AND 500", name="reason_len"),
        Index("ix_dispute_assignments_dispute", "dispute_id", "at"),
        Index("ix_dispute_assignments_admin", "admin_id"),
    )


class DisputeInfoRequest(UUIDPrimaryKey, Base):
    __tablename__ = "dispute_info_requests"

    dispute_id: Mapped[uuid.UUID] = _dispute()
    asked_by: Mapped[uuid.UUID] = _user()
    addressed_to: Mapped[uuid.UUID] = _user()
    question: Mapped[str] = mapped_column(Text, nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    answered_statement_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dispute_statements.id")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=InfoRequestStatus.OPEN.value
    )
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint("char_length(question) BETWEEN 20 AND 1000", name="question_len"),
        CheckConstraint(f"status IN ({sql_in(InfoRequestStatus)})", name="status_known"),
        CheckConstraint(
            "(status = 'ANSWERED') = (answered_statement_id IS NOT NULL)", name="answered_iff"
        ),
        Index("ix_dispute_info_requests_dispute", "dispute_id", "created_at"),
        Index("ix_dispute_info_requests_addressed", "addressed_to", "status"),
        Index("ix_dispute_info_requests_due", "status", "due_at"),
    )


class DisputeNote(UUIDPrimaryKey, Base):
    """An investigator's private note; admins only."""

    __tablename__ = "dispute_notes"

    dispute_id: Mapped[uuid.UUID] = _dispute()
    author_id: Mapped[uuid.UUID] = _user()
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _now()
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("char_length(body) BETWEEN 1 AND 4000", name="body_len"),
        CheckConstraint(f"sha256 {SHA256_CHECK}", name="sha256_format"),
        Index("ix_dispute_notes_dispute", "dispute_id", "created_at"),
    )


class DisputeDecision(UUIDPrimaryKey, Base):
    """The record of a decision or an appeal decision (§25.6.3, D383)."""

    __tablename__ = "dispute_decisions"

    dispute_id: Mapped[uuid.UUID] = _dispute()
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    decided_by: Mapped[uuid.UUID] = _user()
    template_key: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    terms_cited: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    evidence_considered: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    policy_sections: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    checklist: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    findings: Mapped[str] = mapped_column(Text, nullable=False)
    finding_against: Mapped[str] = mapped_column(Text, nullable=False)
    finding_subjects: Mapped[list[uuid.UUID]] = _files()
    outcome: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    preview_hash: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    appeal_result: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint(f"kind IN ({sql_in(DecisionKind)})", name="kind_known"),
        CheckConstraint("template_key ~ '^[a-z0-9_]{1,60}$'", name="template_key_format"),
        CheckConstraint("char_length(summary) BETWEEN 20 AND 2000", name="summary_len"),
        CheckConstraint("cardinality(terms_cited) <= 50", name="terms_cited_max"),
        CheckConstraint(
            "jsonb_typeof(evidence_considered) = 'array' "
            "AND jsonb_array_length(evidence_considered) >= 1",
            name="has_evidence",
        ),
        CheckConstraint("cardinality(policy_sections) BETWEEN 1 AND 50", name="has_policy"),
        CheckConstraint("jsonb_typeof(checklist) = 'object'", name="checklist_object"),
        CheckConstraint("char_length(findings) BETWEEN 20 AND 4000", name="findings_len"),
        CheckConstraint(f"finding_against IN ({sql_in(FindingAgainst)})", name="finding_known"),
        CheckConstraint("cardinality(finding_subjects) <= 10", name="subjects_max"),
        CheckConstraint("jsonb_typeof(outcome) = 'object'", name="outcome_object"),
        CheckConstraint("char_length(preview_hash) BETWEEN 1 AND 128", name="preview_hash_len"),
        CheckConstraint("char_length(explanation) BETWEEN 50 AND 4000", name="explanation_len"),
        CheckConstraint(f"appeal_result IN ({sql_in(AppealResult)})", name="appeal_result_known"),
        CheckConstraint(
            "(kind = 'APPEAL') = (appeal_result IS NOT NULL)", name="appeal_result_iff"
        ),
        CheckConstraint(f"sha256 {SHA256_CHECK}", name="sha256_format"),
        Index("ix_dispute_decisions_dispute", "dispute_id", "created_at"),
        Index("ix_dispute_decisions_decided_by", "decided_by"),
    )


class DecisionAcceptance(UUIDPrimaryKey, Base):
    """A party pressed "Accept the decision" (D418)."""

    __tablename__ = "decision_acceptances"

    decision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dispute_decisions.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = _user()
    accepted_at: Mapped[datetime] = _now()

    __table_args__ = (
        UniqueConstraint("decision_id", "user_id", name="uq_decision_acceptances_user"),
        Index("ix_decision_acceptances_user", "user_id"),
    )


class UserSanction(UUIDPrimaryKey, Base):
    __tablename__ = "user_sanctions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[SanctionKind] = mapped_column(
        _pg_enum(SanctionKind, "sanction_kind"), nullable=False
    )
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    policy_sections: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    factors: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    protective: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    decided_by: Mapped[uuid.UUID] = _user()
    status: Mapped[SanctionStatus] = mapped_column(
        _pg_enum(SanctionStatus, "sanction_status"),
        nullable=False,
        server_default=SanctionStatus.ACTIVE.value,
    )
    final_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lifted_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint(f"scopes <@ ARRAY[{sql_in(SanctionScope)}]::text[]", name="scopes_known"),
        CheckConstraint("(kind = 'RESTRICTION') = (cardinality(scopes) > 0)", name="scopes_iff"),
        CheckConstraint(
            "(kind IN ('RESTRICTION', 'SUSPENSION')) = (ends_at IS NOT NULL)", name="ends_iff"
        ),
        CheckConstraint(
            "ends_at > starts_at AND ends_at <= starts_at + interval '90 days'", name="ends_range"
        ),
        CheckConstraint("char_length(reason) BETWEEN 50 AND 2000", name="reason_len"),
        CheckConstraint("cardinality(policy_sections) BETWEEN 1 AND 50", name="has_policy"),
        CheckConstraint("jsonb_typeof(factors) = 'object'", name="factors_object"),
        CheckConstraint(f"source IN ({sql_in(SanctionSource)})", name="source_known"),
        CheckConstraint("(source = 'DIRECT') = (source_id IS NULL)", name="source_id_iff"),
        CheckConstraint("(status = 'FINAL') = (final_at IS NOT NULL)", name="final_iff"),
        CheckConstraint("status <> 'FINAL' OR kind = 'BAN'", name="only_bans_final"),
        CheckConstraint("(status = 'LIFTED') = (lifted_reason IS NOT NULL)", name="lifted_iff"),
        CheckConstraint("char_length(lifted_reason) BETWEEN 20 AND 2000", name="lifted_reason_len"),
        Index("ix_user_sanctions_user_status", "user_id", "status"),
        Index("ix_user_sanctions_due", "status", "ends_at"),
        Index("ix_user_sanctions_source", "source", "source_id"),
        Index("ix_user_sanctions_decided_by", "decided_by"),
    )


class Appeal(UUIDPrimaryKey, Base):
    __tablename__ = "appeals"

    subject: Mapped[str] = mapped_column(Text, nullable=False)
    dispute_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("disputes.id", ondelete="CASCADE")
    )
    decision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dispute_decisions.id", ondelete="CASCADE")
    )
    sanction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_sanctions.id", ondelete="CASCADE")
    )
    appellant_id: Mapped[uuid.UUID] = _user()
    parts: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    grounds: Mapped[str] = mapped_column(Text, nullable=False)
    overlooked_evidence: Mapped[str | None] = mapped_column(Text)
    procedural_issue: Mapped[str | None] = mapped_column(Text)
    file_ids: Mapped[list[uuid.UUID]] = _files()
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=AppealStatus.FILED.value
    )
    reviewer_id: Mapped[uuid.UUID | None] = _user(nullable=True)
    decision_id_out: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dispute_decisions.id"))
    # How an appeal of a sanction without a case ended (a case's appeal has `decision_id_out`).
    result: Mapped[str | None] = mapped_column(Text)
    result_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint(f"subject IN ({sql_in(AppealSubject)})", name="subject_known"),
        CheckConstraint(
            "(subject = 'DECISION' AND dispute_id IS NOT NULL AND decision_id IS NOT NULL "
            "AND sanction_id IS NULL) OR (subject = 'SANCTION' AND sanction_id IS NOT NULL "
            "AND dispute_id IS NULL AND decision_id IS NULL)",
            name="subject_target",
        ),
        CheckConstraint(
            f"cardinality(parts) >= 1 AND parts <@ ARRAY[{sql_in(AppealPart)}]::text[]",
            name="parts_known",
        ),
        CheckConstraint("char_length(grounds) BETWEEN 50 AND 4000", name="grounds_len"),
        CheckConstraint("char_length(overlooked_evidence) <= 2000", name="overlooked_len"),
        CheckConstraint("char_length(procedural_issue) <= 2000", name="procedural_len"),
        CheckConstraint("cardinality(file_ids) <= 10", name="file_ids_max"),
        CheckConstraint(f"status IN ({sql_in(AppealStatus)})", name="status_known"),
        CheckConstraint(
            "status NOT IN ('UNDER_REVIEW', 'DECIDED') OR reviewer_id IS NOT NULL",
            name="has_reviewer",
        ),
        CheckConstraint(f"result IN ({sql_in(AppealResult)})", name="result_known"),
        CheckConstraint(
            "(status = 'DECIDED') = (result IS NOT NULL AND decided_at IS NOT NULL)",
            name="decided_iff",
        ),
        CheckConstraint("char_length(result_reason) BETWEEN 50 AND 4000", name="result_reason_len"),
        CheckConstraint(f"sha256 {SHA256_CHECK}", name="sha256_format"),
        UniqueConstraint("appellant_id", "decision_id", name="uq_appeals_decision"),
        UniqueConstraint("appellant_id", "sanction_id", name="uq_appeals_sanction"),
        Index("ix_appeals_status_created", "status", "created_at"),
        Index("ix_appeals_dispute", "dispute_id"),
        Index("ix_appeals_file_ids", "file_ids", postgresql_using="gin"),
    )


class BannedIdentity(UUIDPrimaryKey, Base):
    """A keyed digest of a banned account's email or phone (D387); never the value itself."""

    __tablename__ = "banned_identities"

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    digest: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sanction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_sanctions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        UniqueConstraint("kind", "digest", name="uq_banned_identities_digest"),
        CheckConstraint(f"kind IN ({sql_in(BannedKind)})", name="kind_known"),
        CheckConstraint("octet_length(digest) = 32", name="digest_len"),
        Index("ix_banned_identities_sanction", "sanction_id"),
    )


class Report(UUIDPrimaryKey, Base):
    __tablename__ = "reports"

    reporter_id: Mapped[uuid.UUID] = _user()
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    target_user_id: Mapped[uuid.UUID] = _user()
    category: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    file_ids: Mapped[list[uuid.UUID]] = _files()
    status: Mapped[ReportStatus] = mapped_column(
        _pg_enum(ReportStatus, "report_status"),
        nullable=False,
        server_default=ReportStatus.RECEIVED.value,
    )
    handled_by: Mapped[uuid.UUID | None] = _user(nullable=True)
    outcome_note: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str | None] = mapped_column(Text)
    action_ref: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _now()
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"target_type IN ({sql_in(ReportTarget)})", name="target_type_known"),
        CheckConstraint(f"category IN ({sql_in(ReportCategory)})", name="category_known"),
        CheckConstraint("reporter_id <> target_user_id", name="not_self"),
        CheckConstraint("char_length(description) BETWEEN 20 AND 2000", name="description_len"),
        CheckConstraint("cardinality(file_ids) <= 5", name="file_ids_max"),
        CheckConstraint("char_length(outcome_note) BETWEEN 20 AND 1000", name="outcome_note_len"),
        CheckConstraint(f"action IN ({sql_in(ReportAction)})", name="action_known"),
        CheckConstraint(
            "(status IN ('ACTIONED', 'NO_ACTION')) = (handled_at IS NOT NULL "
            "AND handled_by IS NOT NULL AND action IS NOT NULL AND outcome_note IS NOT NULL)",
            name="handled_iff",
        ),
        Index("ix_reports_queue", "status", "category", "created_at"),
        Index("ix_reports_reporter", "reporter_id", "created_at"),
        Index("ix_reports_target_user", "target_user_id"),
    )


class CaseExport(UUIDPrimaryKey, Base):
    __tablename__ = "case_exports"

    dispute_id: Mapped[uuid.UUID] = _dispute()
    requested_by: Mapped[uuid.UUID] = _user()
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("files.id", ondelete="SET NULL"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint("char_length(reason) BETWEEN 50 AND 1000", name="reason_len"),
        Index("ix_case_exports_dispute", "dispute_id", "created_at"),
        Index("ix_case_exports_requested_by", "requested_by"),
        Index("ix_case_exports_expires", "expires_at"),
    )
