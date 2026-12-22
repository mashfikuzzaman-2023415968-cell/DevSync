"""Money tables (spec §7.6–7.8, §9.12, §14.11, §14.15; migration 0017; D180–D207).

- `accounts`, `ledger_transactions` and `ledger_entries` (both append-only), `account_balances`:
  the double-entry ledger. Only the `post_transaction()` definer writes them (D182); the app and
  worker roles have SELECT only. Every transaction's entries sum to 0 (a deferred constraint
  trigger), no entry is 0, and no balance but EXTERNAL's goes below 0.
- `escrows`: one per milestone, keeping G, F and A as funded (D206).
- `milestone_submissions`, `contribution_splits`, `payouts`: review, splits and the payment
  policy's results (D185–D188). Written by the services as SYSTEM.
- `disputes` (§7.8; Phase 10 opens the hold only, D189), `platform_alerts` (§7.7, D190) and
  `ledger_verify_runs` (the nightly check's results, D190).

Every project-scoped row carries `project_id` (D166) so RLS is one helper call per row.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    and_,
    column,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.fair_work_types import StatementKind, sql_in
from app.core.money_types import (  # re-exported: services import them from here
    HOLDING_DISPUTES,
    OPEN_DISPUTES,
    AccountOwnerType,
    AlertSeverity,
    AlertStatus,
    ChangesReason,
    DisputeCategory,
    DisputeOrigin,
    DisputeStatus,
    EscrowStatus,
    EvidenceKind,
    LedgerKind,
    PayoutCase,
    SplitStatus,
    SubmissionDecision,
)
from app.db.base import Base, Timestamps, UUIDPrimaryKey
from app.models.identity import _pg_enum

__all__ = [
    "AccountOwnerType",
    "AlertSeverity",
    "AlertStatus",
    "ChangesReason",
    "DisputeCategory",
    "DisputeOrigin",
    "DisputeStatus",
    "EscrowStatus",
    "EvidenceKind",
    "LedgerKind",
    "PayoutCase",
    "SplitStatus",
    "SubmissionDecision",
]


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


# --------------------------------------------------------------------------- ledger


class Account(UUIDPrimaryKey, Base):
    """A ledger account (§7.6). USER: one per user; ESCROW: one per milestone; BONUS: one per
    project; PLATFORM and EXTERNAL: one each (D182). Created only by `post_transaction()`."""

    __tablename__ = "accounts"

    owner_type: Mapped[AccountOwnerType] = mapped_column(
        _pg_enum(AccountOwnerType, "account_owner_type"), nullable=False
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE")
    )
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("milestones.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        CheckConstraint(
            "(owner_type = 'USER' AND owner_id IS NOT NULL AND project_id IS NULL"
            " AND milestone_id IS NULL)"
            " OR (owner_type = 'ESCROW' AND owner_id IS NULL AND project_id IS NOT NULL"
            " AND milestone_id IS NOT NULL)"
            " OR (owner_type = 'BONUS' AND owner_id IS NULL AND project_id IS NOT NULL"
            " AND milestone_id IS NULL)"
            " OR (owner_type IN ('PLATFORM', 'EXTERNAL') AND owner_id IS NULL"
            " AND project_id IS NULL AND milestone_id IS NULL)",
            name="owner_matches_type",
        ),
        Index(
            "uq_accounts_user",
            "owner_id",
            unique=True,
            postgresql_where=text("owner_type = 'USER'"),  # forbidden-ok: constant DDL predicate
        ),
        Index(
            "uq_accounts_escrow",
            "milestone_id",
            unique=True,
            postgresql_where=text("owner_type = 'ESCROW'"),  # forbidden-ok: constant DDL predicate
        ),
        Index(
            "uq_accounts_bonus",
            "project_id",
            unique=True,
            postgresql_where=text("owner_type = 'BONUS'"),  # forbidden-ok: constant DDL predicate
        ),
        Index(
            "uq_accounts_singleton",
            "owner_type",
            unique=True,
            postgresql_where=text(  # forbidden-ok: constant DDL predicate
                "owner_type IN ('PLATFORM', 'EXTERNAL')"
            ),
        ),
    )


class LedgerTransaction(UUIDPrimaryKey, Base):
    """One balanced posting (§7.6, append-only). `created_by` is the user whose action caused it,
    or NULL for a job (its name in `note`, D182)."""

    __tablename__ = "ledger_transactions"

    kind: Mapped[LedgerKind] = mapped_column(_pg_enum(LedgerKind, "ledger_kind"), nullable=False)
    reference_type: Mapped[str] = mapped_column(Text, nullable=False)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    # No ON DELETE action: the author of a posting is kept (append-only, §14.11).
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("char_length(reference_type) BETWEEN 1 AND 40", name="reference_type_len"),
        CheckConstraint("char_length(idempotency_key) BETWEEN 1 AND 200", name="key_len"),
        CheckConstraint("char_length(note) <= 500", name="note_len"),
        Index("ix_ledger_transactions_reference", "reference_type", "reference_id"),
        Index("ix_ledger_transactions_at", "at", "id"),
    )


class LedgerEntry(UUIDPrimaryKey, Base):
    """One signed amount on one account (§7.6, append-only)."""

    __tablename__ = "ledger_entries"

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ledger_transactions.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    amount_paisa: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (
        CheckConstraint("amount_paisa <> 0", name="amount_nonzero"),
        Index("ix_ledger_entries_account_transaction", "account_id", "transaction_id"),
        Index("ix_ledger_entries_transaction", "transaction_id"),
    )


class AccountBalance(UUIDPrimaryKey, Base):
    """The running balance, changed only by `post_transaction()` in the posting's transaction."""

    __tablename__ = "account_balances"

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    balance_paisa: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    # Denormalised from the account (immutable) so the CHECK below needs no trigger.
    may_go_negative: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("may_go_negative OR balance_paisa >= 0", name="balance_nonneg"),
    )


# --------------------------------------------------------------------------- escrow and review


class Escrow(UUIDPrimaryKey, Timestamps, Base):
    """A milestone's escrow (§7.6, §8). G, F and A are fixed when funded (D206)."""

    __tablename__ = "escrows"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    milestone_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("milestones.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    gross_paisa: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    fee_paisa: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    amount_paisa: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    status: Mapped[EscrowStatus] = mapped_column(
        _pg_enum(EscrowStatus, "escrow_status"),
        nullable=False,
        server_default=EscrowStatus.UNFUNDED.value,
    )
    funded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    frozen_reason: Mapped[str | None] = mapped_column(Text)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ledger_transactions.id", ondelete="SET NULL")
    )

    __table_args__ = (
        CheckConstraint(
            "gross_paisa >= 0 AND fee_paisa >= 0 AND amount_paisa >= 0"
            " AND gross_paisa = fee_paisa + amount_paisa",
            name="gross_is_fee_plus_amount",
        ),
        CheckConstraint("(status = 'UNFUNDED') = (funded_at IS NULL)", name="funded_iff_funded_at"),
        CheckConstraint(
            "(status = 'FROZEN') = (frozen_reason IS NOT NULL)", name="frozen_iff_reason"
        ),
        CheckConstraint("char_length(frozen_reason) <= 500", name="frozen_reason_len"),
        Index("ix_escrows_project_status", "project_id", "status"),
    )


class MilestoneSubmission(UUIDPrimaryKey, Timestamps, Base):
    """One round of a milestone's submission and its decision (§7.6, D185). The rating stays
    here; Phase 11 builds `milestone_ratings` from approved rows."""

    __tablename__ = "milestone_submissions"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    milestone_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("milestones.id", ondelete="CASCADE"), nullable=False
    )
    round: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    submitted_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}"
    )
    decision: Mapped[SubmissionDecision] = mapped_column(
        _pg_enum(SubmissionDecision, "submission_decision"),
        nullable=False,
        server_default=SubmissionDecision.PENDING.value,
    )
    rating: Mapped[int | None] = mapped_column(SmallInteger)
    reason: Mapped[ChangesReason | None] = mapped_column(_pg_enum(ChangesReason, "changes_reason"))
    comment: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    auto_approve_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    auto: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # The client was told "approves itself in 2 days" (once per round, D213).
    warned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Libraries and licences, required on the last milestone (policy 7.1, §25.5.1).
    third_party_components: Mapped[str | None] = mapped_column(Text)
    # The criteria a change request says are unmet: [{criterion_id, explanation}] (D371).
    unmet_criteria: Mapped[list[dict[str, str]] | None] = mapped_column(JSONB)

    __table_args__ = (
        CheckConstraint(
            "char_length(third_party_components) BETWEEN 1 AND 2000", name="components_len"
        ),
        CheckConstraint(
            "unmet_criteria IS NULL OR (jsonb_typeof(unmet_criteria) = 'array' "
            "AND jsonb_array_length(unmet_criteria) BETWEEN 1 AND 10)",
            name="unmet_criteria_list",
        ),
        CheckConstraint(
            "unmet_criteria IS NULL OR decision = 'CHANGES'", name="unmet_only_with_changes"
        ),
        UniqueConstraint("milestone_id", "round", name="uq_milestone_submissions_round"),
        CheckConstraint("round BETWEEN 1 AND 100", name="round_range"),
        CheckConstraint("char_length(description) BETWEEN 1 AND 4000", name="description_len"),
        CheckConstraint("cardinality(evidence_ids) <= 50", name="evidence_max"),
        CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5", name="rating_range"),
        CheckConstraint("char_length(comment) <= 2000", name="comment_len"),
        CheckConstraint("(decision = 'PENDING') = (decided_at IS NULL)", name="decided_iff"),
        CheckConstraint(
            "decision NOT IN ('APPROVED', 'AUTO_APPROVED') OR rating IS NOT NULL",
            name="approval_has_rating",
        ),
        CheckConstraint(
            "decision <> 'CHANGES' OR (reason IS NOT NULL AND comment IS NOT NULL)",
            name="changes_have_reason",
        ),
        CheckConstraint("(decision = 'AUTO_APPROVED') = auto", name="auto_iff"),
        Index(
            "uq_milestone_submissions_one_pending",
            "milestone_id",
            unique=True,
            postgresql_where=text("decision = 'PENDING'"),  # forbidden-ok: constant DDL predicate
        ),
        Index("ix_milestone_submissions_project", "project_id", "submitted_at", "id"),
        Index(
            "ix_milestone_submissions_due",
            "auto_approve_at",
            postgresql_where=text("decision = 'PENDING'"),  # forbidden-ok: constant DDL predicate
        ),
    )


class ContributionSplit(UUIDPrimaryKey, Timestamps, Base):
    """A milestone's contribution split (§7.6, §9.13, D187). `shares` is `{member_id: bp}` for
    exactly `members`; `agreements` is `{member_id: iso time}`. Re-proposals reuse the row."""

    __tablename__ = "contribution_splits"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    milestone_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("milestones.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    proposed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    members: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), nullable=False)
    shares: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False)
    agreements: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False, server_default="{}")
    status: Mapped[SplitStatus] = mapped_column(
        _pg_enum(SplitStatus, "split_status"), nullable=False
    )
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    proposals: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    used: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    __table_args__ = (
        CheckConstraint("cardinality(members) BETWEEN 1 AND 50", name="members_count"),
        CheckConstraint("proposals BETWEEN 0 AND 5", name="proposals_max"),
        CheckConstraint("jsonb_typeof(shares) = 'object'", name="shares_object"),
        CheckConstraint("jsonb_typeof(agreements) = 'object'", name="agreements_object"),
        CheckConstraint(
            "status <> 'PROPOSED' OR deadline_at IS NOT NULL", name="proposed_has_deadline"
        ),
    )


class Payout(UUIDPrimaryKey, Timestamps, Base):
    """One member's payout for one milestone (§7.6, D188). `policy` holds the payment policy's
    inputs and results as decimal strings; `settings_version` is the `pay.*` it used."""

    __tablename__ = "payouts"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    milestone_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("milestones.id", ondelete="CASCADE"), nullable=False
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("team_members.id", ondelete="CASCADE"), nullable=False
    )
    developer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    share_bp: Mapped[int] = mapped_column(Integer, nullable=False)
    base_paisa: Mapped[int] = mapped_column(BigInteger, nullable=False)
    paid_paisa: Mapped[int] = mapped_column(BigInteger, nullable=False)
    adjustment_paisa: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    payout_case: Mapped[PayoutCase] = mapped_column(
        _pg_enum(PayoutCase, "payout_case"), nullable=False
    )
    policy: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    settings_version: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ledger_transactions.id", ondelete="SET NULL")
    )
    reward_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ledger_transactions.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("milestone_id", "member_id", name="uq_payouts_milestone_member"),
        CheckConstraint("share_bp BETWEEN 0 AND 10000", name="share_range"),
        CheckConstraint("base_paisa >= 0 AND paid_paisa >= 0", name="amounts_nonneg"),
        CheckConstraint("paid_paisa <= base_paisa", name="paid_within_base"),
        CheckConstraint(
            "(payout_case = 'REWARD') = (adjustment_paisa > 0)", name="reward_iff_positive"
        ),
        CheckConstraint(
            "payout_case <> 'PENALTY' OR adjustment_paisa = paid_paisa - base_paisa",
            name="penalty_adjustment",
        ),
        CheckConstraint(
            "payout_case = 'PENALTY' OR paid_paisa = base_paisa", name="paid_in_full_unless_penalty"
        ),
        Index("ix_payouts_developer", "developer_id", "created_at", "id"),
        Index("ix_payouts_project", "project_id", "milestone_id"),
    )


# --------------------------------------------------------------------------- disputes, alerts


# The partial unique indexes' states, from the constant the services use, in the enum's order.
OPEN_DISPUTES_SQL = ", ".join(f"'{s.value}'" for s in DisputeStatus if s in OPEN_DISPUTES)
HOLDING_DISPUTES_SQL = ", ".join(f"'{c.value}'" for c in DisputeCategory if c in HOLDING_DISPUTES)


def _open_values() -> list[str]:
    """The open states, in enum order (the partial unique indexes below)."""
    return [s.value for s in DisputeStatus if s in OPEN_DISPUTES]


def _holding_values() -> list[str]:
    """The categories that hold a milestone's money, in enum order."""
    return [c.value for c in DisputeCategory if c in HOLDING_DISPUTES]


class Dispute(UUIDPrimaryKey, Timestamps, Base):
    """§7.8 and §8 Dispute (D189, D266): opened by a party (or a cancellation), evidence frozen at
    opening, statements for 72 h, then an admin's decision."""

    __tablename__ = "disputes"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("milestones.id", ondelete="CASCADE")
    )
    review_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("reviews.id"))
    contest_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("review_contests.id"))
    opened_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    # The other side, stored at opening and re-pointed when the lead changes (D266).
    respondent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    # Who the dispute is about: the member who left (MEMBER_LEFT), or a named member (OTHER).
    subject_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    category: Mapped[DisputeCategory] = mapped_column(
        _pg_enum(DisputeCategory, "dispute_category"), nullable=False
    )
    origin: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=DisputeOrigin.PARTY.value
    )
    blocking: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # The UNFAIR_REVIEW case filed its contest (D269): withdrawing it rejects that contest.
    contest_filed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    requested_outcome: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[DisputeStatus] = mapped_column(
        _pg_enum(DisputeStatus, "dispute_status"),
        nullable=False,
        server_default=DisputeStatus.OPEN.value,
    )
    evidence_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 1 = opened before Phase 14 and keeps its old path (D409); 2 = the five stages (D380).
    process_version: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="2")
    stage_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    senior_review: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    events: Mapped[list[dict[str, str]]] = mapped_column(JSONB, nullable=False, server_default="[]")
    requested_text: Mapped[str | None] = mapped_column(Text)
    file_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}"
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"))
    linked_dispute_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("disputes.id"))
    # The money part of a decision, waiting for the appeal window or the appeal (D384).
    held_outcome: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    held_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    closing_note: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("process_version IN (1, 2)", name="process_version_known"),
        CheckConstraint("(assigned_to IS NULL) = (assigned_at IS NULL)", name="assigned_iff"),
        CheckConstraint(
            "jsonb_typeof(events) = 'array' AND jsonb_array_length(events) <= 20",
            name="events_list",
        ),
        CheckConstraint("char_length(requested_text) <= 500", name="requested_text_len"),
        CheckConstraint("cardinality(file_ids) <= 10", name="file_ids_max"),
        CheckConstraint("linked_dispute_id <> id", name="not_linked_to_itself"),
        CheckConstraint(
            "held_outcome IS NULL OR status IN ('APPEAL_WINDOW', 'APPEALED')", name="held_state"
        ),
        CheckConstraint(
            "held_until IS NULL OR held_outcome IS NOT NULL", name="held_until_has_outcome"
        ),
        CheckConstraint("char_length(closing_note) <= 200", name="closing_note_len"),
        CheckConstraint(
            "(status = 'CLOSED') = (closed_at IS NOT NULL AND closed_by IS NOT NULL)",
            name="closed_iff",
        ),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint("char_length(claim) BETWEEN 1 AND 4000", name="claim_len"),
        CheckConstraint(
            "char_length(requested_outcome) BETWEEN 1 AND 1000", name="requested_outcome_len"
        ),
        # D269: one reason is written to the dispute and its contest or flag (20–2000).
        CheckConstraint(
            "decision_reason IS NULL OR char_length(decision_reason) BETWEEN 20 AND 2000",
            name="decision_reason_len",
        ),
        CheckConstraint("origin IN ('PARTY', 'CANCELLATION', 'ADMIN')", name="origin_known"),
        CheckConstraint(
            "category <> 'MEMBER_LEFT' OR subject_user_id IS NOT NULL", name="member_left_subject"
        ),
        CheckConstraint(
            "CASE WHEN process_version = 1 THEN status = 'OPEN' OR evidence_deadline IS NOT NULL "
            "ELSE status NOT IN ('NEGOTIATION', 'EVIDENCE', 'APPEAL_WINDOW') "
            "OR stage_deadline IS NOT NULL END",
            name="has_deadline",
        ),
        CheckConstraint(
            "(status <> 'RESOLVED' OR (resolved_at IS NOT NULL AND decided_by IS NOT NULL "
            "AND decision_reason IS NOT NULL AND outcome IS NOT NULL)) "
            "AND (status <> 'SETTLED' OR (resolved_at IS NOT NULL AND outcome IS NOT NULL)) "
            "AND (resolved_at IS NULL OR status IN ('RESOLVED', 'SETTLED', 'CLOSED'))",
            name="resolved_iff",
        ),
        CheckConstraint(
            "(status <> 'WITHDRAWN' OR withdrawn_at IS NOT NULL) "
            "AND (withdrawn_at IS NULL OR status IN ('WITHDRAWN', 'CLOSED'))",
            name="withdrawn_iff",
        ),
        Index("ix_disputes_status_stage_deadline", "status", "stage_deadline"),
        Index("ix_disputes_status_held_until", "status", "held_until"),
        Index("ix_disputes_assigned_to", "assigned_to"),
        Index("ix_disputes_linked", "linked_dispute_id"),
        Index("ix_disputes_file_ids", "file_ids", postgresql_using="gin"),
        Index("ix_disputes_project_status", "project_id", "status"),
        Index("ix_disputes_milestone", "milestone_id"),
        Index("ix_disputes_status_deadline", "status", "evidence_deadline"),
        Index("ix_disputes_opened_by", "opened_by"),
        Index("ix_disputes_respondent", "respondent_id"),
        Index("ix_disputes_subject", "subject_user_id"),
        # One open case per milestone and per review, so two cases never move the same money or
        # decide the same review (D266).
        Index(
            "uq_disputes_open_milestone",
            "milestone_id",
            unique=True,
            postgresql_where=and_(
                column("milestone_id").is_not(None),
                column("category").in_(_holding_values()),
                column("status").in_(_open_values()),
            ),
        ),
        Index(
            "uq_disputes_open_review",
            "review_id",
            unique=True,
            postgresql_where=and_(
                column("review_id").is_not(None), column("status").in_(_open_values())
            ),
        ),
    )


class DisputeStatement(UUIDPrimaryKey, Base):
    """§7.8: a party's statement during the evidence window; append-only (D266, D267)."""

    __tablename__ = "dispute_statements"

    dispute_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("disputes.id", ondelete="CASCADE"), nullable=False
    )
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    file_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    kind: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=StatementKind.STATEMENT.value
    )
    # Agreement terms and criteria it refers to: {"terms": [...], "criteria": [...]}.
    refs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    # NULL in rows older than Phase 14 (D420).
    sha256: Mapped[str | None] = mapped_column(Text)
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"kind IN ({sql_in(StatementKind)})", name="kind_known"),
        CheckConstraint("jsonb_typeof(refs) = 'object'", name="refs_object"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint("char_length(body) BETWEEN 1 AND 4000", name="body_len"),
        CheckConstraint("cardinality(file_ids) <= 10", name="file_ids_max"),
        Index("ix_dispute_statements_dispute_created", "dispute_id", "created_at"),
        Index("ix_dispute_statements_file_ids", "file_ids", postgresql_using="gin"),
    )


_EVIDENCE_KINDS = ", ".join(f"'{k.value}'" for k in EvidenceKind)


class DisputeEvidence(UUIDPrimaryKey, Base):
    """§7.8: the evidence snapshot, written by SYSTEM at opening, append-only (D267)."""

    __tablename__ = "dispute_evidence"

    dispute_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("disputes.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # The stored files the snapshot references, so `file_access()` can admit them (D267).
    file_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}"
    )
    truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    sha256: Mapped[str | None] = mapped_column(Text)  # NULL in rows older than Phase 14 (D420)
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint(f"kind IN ({_EVIDENCE_KINDS})", name="kind_known"),
        CheckConstraint("octet_length(snapshot::text) <= 262144", name="snapshot_size"),
        UniqueConstraint("dispute_id", "kind", name="uq_dispute_evidence_kind"),
        Index("ix_dispute_evidence_file_ids", "file_ids", postgresql_using="gin"),
    )


class PlatformAlert(UUIDPrimaryKey, Timestamps, Base):
    """§7.7. One OPEN alert per (type, entity); a repeat updates `last_seen_at` (D190)."""

    __tablename__ = "platform_alerts"

    type: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[AlertSeverity] = mapped_column(
        _pg_enum(AlertSeverity, "alert_severity"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    status: Mapped[AlertStatus] = mapped_column(
        _pg_enum(AlertStatus, "alert_status"),
        nullable=False,
        server_default=AlertStatus.OPEN.value,
    )
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # An admin's resolution (D274).
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("type ~ '^[a-z_.]{1,60}$'", name="type_format"),
        CheckConstraint(
            "resolution_reason IS NULL OR char_length(resolution_reason) BETWEEN 20 AND 2000",
            name="resolution_reason_len",
        ),
        CheckConstraint(
            "status <> 'RESOLVED' OR resolved_at IS NOT NULL", name="resolved_has_time"
        ),
        Index("ix_platform_alerts_status_severity", "status", "severity", "created_at"),
        CheckConstraint("char_length(entity_type) BETWEEN 1 AND 40", name="entity_type_len"),
        CheckConstraint("char_length(message) BETWEEN 1 AND 1000", name="message_len"),
        Index(
            "uq_platform_alerts_open",
            "type",
            "entity_type",
            text(  # forbidden-ok: constant DDL expression (a literal, no formatting)
                "coalesce(entity_id, '00000000-0000-0000-0000-000000000000'::uuid)"
            ),
            unique=True,
            postgresql_where=text("status = 'OPEN'"),  # forbidden-ok: constant DDL predicate
        ),
    )


class LedgerVerifyRun(UUIDPrimaryKey, Base):
    """The result of one `ledger.verify` run (D190); the gate and the report read the latest."""

    __tablename__ = "ledger_verify_runs"

    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    mismatches: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default="[]")

    __table_args__ = (Index("ix_ledger_verify_runs_at", "at"),)
