"""Reviews, review integrity and client reputation (spec §7.7, §8, §9.14–9.15, §14.11, §14.15;
migration 0018; D223–D253).

- `review_expectations`: the frozen list of who reviews whom, written when the window opens
  (D224, D250). A review must name one of these pairs (composite foreign key).
- `reviews`: blind until every expected review is in or the window closes (D225). Content is
  immutable after insert for every role (trigger); only SYSTEM changes `visibility`, `weight`,
  `flags` and `status`; DELETE is refused.
- `review_contests`: one per review, by the reviewee (D226); decided in Phase 12.
- `milestone_ratings`: the client's milestone ratings as §9.1.1's internal slots (D227);
  append-only.
- `reviewer_trust`, `client_reputation`, `integrity_flags`: written by SYSTEM; trust and flags are
  read by admins only.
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
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.review_types import (  # re-exported: services import them from here
    ContestStatus,
    FlagRule,
    FlagStatus,
    ReviewKind,
    ReviewStatus,
    ReviewVisibility,
)
from app.db.base import Base, Timestamps, UUIDPrimaryKey
from app.models.identity import _pg_enum

__all__ = [
    "ClientReputation",
    "ContestStatus",
    "FlagRule",
    "FlagStatus",
    "IntegrityFlag",
    "MilestoneRating",
    "Review",
    "ReviewContest",
    "ReviewExpectation",
    "ReviewKind",
    "ReviewStatus",
    "ReviewVisibility",
    "ReviewerTrust",
]


class ReviewExpectation(UUIDPrimaryKey, Timestamps, Base):
    """One review that is expected when the window opens (D250)."""

    __tablename__ = "review_expectations"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    reviewee_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[ReviewKind] = mapped_column(_pg_enum(ReviewKind, "review_kind"), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "project_id", "reviewer_id", "reviewee_id", name="uq_review_expectations_pair"
        ),
        CheckConstraint("reviewer_id <> reviewee_id", name="not_self"),
        Index("ix_review_expectations_reviewer", "reviewer_id", "project_id"),
    )


class Review(UUIDPrimaryKey, Timestamps, Base):
    """One submitted review (§7.7). `scores` is written by the service from a typed request."""

    __tablename__ = "reviews"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    reviewee_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[ReviewKind] = mapped_column(_pg_enum(ReviewKind, "review_kind"), nullable=False)
    scores: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False)
    overall: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[ReviewVisibility] = mapped_column(
        _pg_enum(ReviewVisibility, "review_visibility"),
        nullable=False,
        server_default=ReviewVisibility.HIDDEN.value,
    )
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, server_default="1")
    flags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    status: Mapped[ReviewStatus] = mapped_column(
        _pg_enum(ReviewStatus, "review_status"),
        nullable=False,
        server_default=ReviewStatus.ACTIVE.value,
    )
    # DEV_TO_CLIENT reviews from Phase 14 use version 2's categories (§25.3.1, D374).
    scores_version: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    # Shown only as a total, never per review (§25.3.4).
    would_work_again: Mapped[bool | None] = mapped_column(Boolean)
    # An admin hid the comment from a report (§25.3.5); the stars stay. Changes once.
    comment_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    comment_hidden_reason: Mapped[str | None] = mapped_column(Text)
    comment_hidden_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    comment_hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("scores_version IN (1, 2)", name="scores_version_known"),
        CheckConstraint(
            "(scores_version = 2) = (would_work_again IS NOT NULL)", name="would_work_again_iff"
        ),
        CheckConstraint("scores_version = 1 OR kind = 'DEV_TO_CLIENT'", name="v2_is_for_clients"),
        CheckConstraint(
            "comment_hidden = (comment_hidden_reason IS NOT NULL AND comment_hidden_by IS NOT NULL "
            "AND comment_hidden_at IS NOT NULL)",
            name="comment_hidden_iff",
        ),
        CheckConstraint(
            "char_length(comment_hidden_reason) BETWEEN 20 AND 1000",
            name="comment_hidden_reason_len",
        ),
        UniqueConstraint("project_id", "reviewer_id", "reviewee_id", name="uq_reviews_pair"),
        ForeignKeyConstraint(
            ["project_id", "reviewer_id", "reviewee_id"],
            [
                "review_expectations.project_id",
                "review_expectations.reviewer_id",
                "review_expectations.reviewee_id",
            ],
            name="fk_reviews_expectation",
            ondelete="CASCADE",
        ),
        CheckConstraint("overall BETWEEN 1 AND 5", name="overall_range"),
        CheckConstraint("char_length(comment) <= 2000", name="comment_len"),
        CheckConstraint("weight BETWEEN 0 AND 1", name="weight_range"),
        CheckConstraint("jsonb_typeof(scores) = 'object'", name="scores_object"),
        CheckConstraint("jsonb_typeof(flags) = 'array'", name="flags_array"),
        Index("ix_reviews_reviewee_kind_status", "reviewee_id", "kind", "status"),
        Index("ix_reviews_project", "project_id"),
        Index("ix_reviews_reviewer_created", "reviewer_id", "created_at"),
    )


class ReviewContest(UUIDPrimaryKey, Timestamps, Base):
    """The reviewee's contest of a revealed review (D226)."""

    __tablename__ = "review_contests"

    review_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    opened_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}"
    )
    status: Mapped[ContestStatus] = mapped_column(
        _pg_enum(ContestStatus, "contest_status"),
        nullable=False,
        server_default=ContestStatus.OPEN.value,
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("review_id", name="uq_review_contests_review"),
        CheckConstraint("char_length(reason) BETWEEN 20 AND 2000", name="reason_len"),
        CheckConstraint("cardinality(evidence_ids) <= 10", name="evidence_max"),
        CheckConstraint(
            "char_length(decision_reason) BETWEEN 20 AND 2000", name="decision_reason_len"
        ),
        CheckConstraint("(status = 'OPEN') = (decided_at IS NULL)", name="decided_iff"),
        Index("ix_review_contests_status", "status", "created_at"),
    )


class MilestoneRating(UUIDPrimaryKey, Timestamps, Base):
    """A decided submission's rating as an internal slot of Eq. 6 (D227). Append-only."""

    __tablename__ = "milestone_ratings"

    submission_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("milestone_submissions.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    milestone_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("milestones.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    developer_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False
    )
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("submission_id", name="uq_milestone_ratings_submission"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),
        CheckConstraint("cardinality(developer_ids) BETWEEN 1 AND 10", name="developers_count"),
        Index("ix_milestone_ratings_project_at", "project_id", "at"),
    )


class ReviewerTrust(UUIDPrimaryKey, Timestamps, Base):
    """§9.14 trust of one reviewer and its components (D229)."""

    __tablename__ = "reviewer_trust"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    value: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    components: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", name="uq_reviewer_trust_user"),
        CheckConstraint("value BETWEEN 0 AND 1", name="value_range"),
    )


class ClientReputation(UUIDPrimaryKey, Timestamps, Base):
    """A client's rating from developers and their behaviour (§7.7, D231). 0–1 ratios."""

    __tablename__ = "client_reputation"

    client_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    avg_rating: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    rating_weight: Mapped[Decimal] = mapped_column(
        Numeric(8, 4), nullable=False, server_default="0"
    )
    on_time_approval_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    dispute_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    completed_projects: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Phase 14 (§25.3.3, D375, D376, D408): everything the client profile and the filters show.
    category_avgs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    wwa_yes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    wwa_answers: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    pay_on_time: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    pay_late: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    pay_pending: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    pay_disputed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    pay_resolved: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    open_payment_disputes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    display_stars: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    last_computed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("jsonb_typeof(category_avgs) = 'object'", name="category_avgs_object"),
        CheckConstraint("wwa_yes BETWEEN 0 AND wwa_answers", name="wwa_range"),
        CheckConstraint(
            "pay_on_time >= 0 AND pay_late >= 0 AND pay_pending >= 0 AND pay_disputed >= 0 "
            "AND pay_resolved >= 0 AND open_payment_disputes >= 0",
            name="payment_counts_nonneg",
        ),
        CheckConstraint("display_stars BETWEEN 0 AND 5", name="display_stars_range"),
        Index("ix_client_reputation_filter", "display_stars", "completed_projects"),
        UniqueConstraint("client_id", name="uq_client_reputation_client"),
        CheckConstraint("avg_rating BETWEEN 0 AND 1", name="avg_rating_range"),
        CheckConstraint("rating_weight >= 0", name="rating_weight_nonneg"),
        CheckConstraint("on_time_approval_rate BETWEEN 0 AND 1", name="on_time_range"),
        CheckConstraint("dispute_rate BETWEEN 0 AND 1", name="dispute_rate_range"),
        CheckConstraint("completed_projects >= 0", name="completed_nonneg"),
    )


class IntegrityFlag(UUIDPrimaryKey, Timestamps, Base):
    """An explanation for an admin, not a verdict (§9.15, D230, D251)."""

    __tablename__ = "integrity_flags"

    rule: Mapped[FlagRule] = mapped_column(_pg_enum(FlagRule, "flag_rule"), nullable=False)
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), nullable=False)
    subject_key: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[FlagStatus] = mapped_column(
        _pg_enum(FlagStatus, "flag_status"),
        nullable=False,
        server_default=FlagStatus.OPEN.value,
    )
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('USER', 'REVIEW', 'PROJECT', 'BID')", name="subject_type_known"
        ),
        CheckConstraint("cardinality(subject_ids) BETWEEN 1 AND 50", name="subjects_count"),
        CheckConstraint("char_length(subject_key) BETWEEN 1 AND 2000", name="subject_key_len"),
        CheckConstraint("jsonb_typeof(details) = 'object'", name="details_object"),
        CheckConstraint("(status = 'OPEN') = (decided_at IS NULL)", name="decided_iff"),
        CheckConstraint("char_length(reason) BETWEEN 20 AND 2000", name="reason_len"),
        Index(
            "uq_integrity_flags_open",
            "rule",
            "subject_key",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),  # forbidden-ok: constant DDL predicate
        ),
        Index("ix_integrity_flags_status_rule", "status", "rule", "created_at"),
        Index("ix_integrity_flags_subjects", "subject_ids", postgresql_using="gin"),
    )
