"""The money vocabularies and named limits (spec §7.6, §7.7, §7.8, §8; D180–D207).

They live in `core` so the models (the database enums), the API schemas and the services share
the very same objects (the Phase 9 layer rule: schemas import only schemas and core). The models
re-export them. Labels for people are in `app/core/money_labels.py` (D199).
"""

from __future__ import annotations

import enum


class AccountOwnerType(enum.StrEnum):
    """Who a ledger account belongs to. `EXTERNAL` is the counter-account of simulated deposits
    (§9.12.1 invariant 5, D182); it is the only account allowed to go negative."""

    USER = "USER"
    PLATFORM = "PLATFORM"
    ESCROW = "ESCROW"
    BONUS = "BONUS"
    EXTERNAL = "EXTERNAL"


class LedgerKind(enum.StrEnum):
    """§7.6's transaction kinds. `FEE` and `PENALTY_REFUND` are never posted on their own: the fee
    is inside `ESCROW_FUND` and the penalty refund inside `RELEASE` (D182, D200)."""

    DEPOSIT = "DEPOSIT"
    ESCROW_FUND = "ESCROW_FUND"
    FEE = "FEE"
    RELEASE = "RELEASE"
    REWARD = "REWARD"
    PENALTY_REFUND = "PENALTY_REFUND"
    REFUND = "REFUND"
    DISPUTE_PARTIAL = "DISPUTE_PARTIAL"
    BONUS_FUND = "BONUS_FUND"
    BONUS_RETURN = "BONUS_RETURN"


NEVER_POSTED = frozenset({LedgerKind.FEE, LedgerKind.PENALTY_REFUND})


class EscrowStatus(enum.StrEnum):
    """§8 Escrow: UNFUNDED → FUNDED → RELEASED | PARTIALLY_RELEASED | REFUNDED; FUNDED ↔ FROZEN."""

    UNFUNDED = "UNFUNDED"
    FUNDED = "FUNDED"
    FROZEN = "FROZEN"
    RELEASED = "RELEASED"
    PARTIALLY_RELEASED = "PARTIALLY_RELEASED"
    REFUNDED = "REFUNDED"


class SubmissionDecision(enum.StrEnum):
    """§7.6; `DISPUTED` is set by a MILESTONE_QUALITY dispute hold (D189, D199)."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    CHANGES = "CHANGES"
    DISPUTED = "DISPUTED"
    AUTO_APPROVED = "AUTO_APPROVED"


class ChangesReason(enum.StrEnum):
    """Why a client asks for changes (§13.5 screen 32, D185)."""

    MISUNDERSTOOD_REQUIREMENTS = "MISUNDERSTOOD_REQUIREMENTS"
    BUGS = "BUGS"
    INCOMPLETE = "INCOMPLETE"
    DESIGN_QUALITY = "DESIGN_QUALITY"
    OTHER = "OTHER"


class SplitStatus(enum.StrEnum):
    """§7.6 plus `DEFAULT_APPLIED` (§9.13) and `WITHDRAWN` (a team change, D187, D199)."""

    PROPOSED = "PROPOSED"
    AGREED = "AGREED"
    DISPUTED = "DISPUTED"
    DEFAULT_APPLIED = "DEFAULT_APPLIED"
    WITHDRAWN = "WITHDRAWN"
    OVERRIDDEN = "OVERRIDDEN"


# A split in one of these states is used or settled and can't change (a trigger enforces it).
SETTLED_SPLITS = frozenset(
    {SplitStatus.AGREED, SplitStatus.DEFAULT_APPLIED, SplitStatus.OVERRIDDEN}
)


class PayoutCase(enum.StrEnum):
    """What a member sees about their payout (D199): REWARD = Eq. 21 branch 1 with u > 0;
    BASE = branch 1 with u = 0, or branch 3 (late, q ≤ q_max); PENALTY = branch 2."""

    REWARD = "REWARD"
    BASE = "BASE"
    PENALTY = "PENALTY"


class DisputeCategory(enum.StrEnum):
    """§7.8. Phase 10 opened MILESTONE_QUALITY and PAYMENT_SPLIT (D189); Phase 12 all five."""

    MILESTONE_QUALITY = "MILESTONE_QUALITY"
    PAYMENT_SPLIT = "PAYMENT_SPLIT"
    UNFAIR_REVIEW = "UNFAIR_REVIEW"
    MEMBER_LEFT = "MEMBER_LEFT"
    OTHER = "OTHER"
    # Phase 14 (§25.6.1, D379).
    PAYMENT = "PAYMENT"
    SCOPE = "SCOPE"
    DEADLINE = "DEADLINE"
    COMMUNICATION = "COMMUNICATION"
    ABANDONMENT = "ABANDONMENT"
    INTELLECTUAL_PROPERTY = "INTELLECTUAL_PROPERTY"
    CONFIDENTIALITY = "CONFIDENTIALITY"
    MISCONDUCT = "MISCONDUCT"


PHASE10_DISPUTES = frozenset({DisputeCategory.MILESTONE_QUALITY, DisputeCategory.PAYMENT_SPLIT})
# The five §7.8 categories open from Phase 12 (D266); PHASE10_DISPUTES stays as the record of the
# two Phase 10 opened, the ones whose hold freezes a SUBMITTED milestone or a split.
OPENABLE_DISPUTES = frozenset(
    {
        DisputeCategory.MILESTONE_QUALITY,
        DisputeCategory.PAYMENT_SPLIT,
        DisputeCategory.UNFAIR_REVIEW,
        DisputeCategory.MEMBER_LEFT,
        DisputeCategory.OTHER,
    }
)


class DisputeStatus(enum.StrEnum):
    """§8 Dispute: OPEN → EVIDENCE (72 h) → UNDER_REVIEW → RESOLVED; OPEN|EVIDENCE → WITHDRAWN
    (D266) for cases opened before Phase 14; §25.2's five stages after it (D380). OPEN is only
    ever seen inside the opening transaction."""

    OPEN = "OPEN"
    EVIDENCE = "EVIDENCE"
    UNDER_REVIEW = "UNDER_REVIEW"
    RESOLVED = "RESOLVED"
    WITHDRAWN = "WITHDRAWN"
    NEGOTIATION = "NEGOTIATION"
    SETTLED = "SETTLED"
    APPEAL_WINDOW = "APPEAL_WINDOW"
    APPEALED = "APPEALED"
    CLOSED = "CLOSED"


# A dispute that may still change money or a review (the partial unique indexes of 0021).
OPEN_DISPUTES = frozenset(
    {
        DisputeStatus.OPEN,
        DisputeStatus.NEGOTIATION,
        DisputeStatus.EVIDENCE,
        DisputeStatus.UNDER_REVIEW,
        DisputeStatus.APPEAL_WINDOW,
        DisputeStatus.APPEALED,
    }
)


# The categories that can hold a milestone's money. Only these count as "the case about this
# milestone" (one open at a time, plan changes wait for it, a payment record is disputed): any other
# case may name a milestone for context, and must never block a claim on its money (D426).
HOLDING_DISPUTES = frozenset(
    {
        DisputeCategory.MILESTONE_QUALITY,
        DisputeCategory.PAYMENT_SPLIT,
        DisputeCategory.MEMBER_LEFT,
        DisputeCategory.OTHER,
        DisputeCategory.PAYMENT,
    }
)


class DisputeOrigin(enum.StrEnum):
    """Who started it (D266, D276): a party, or a cancellation during IN_PROGRESS."""

    PARTY = "PARTY"
    CANCELLATION = "CANCELLATION"
    ADMIN = "ADMIN"  # a misconduct case from a report or another case (§25.6.6)


class EvidenceKind(enum.StrEnum):
    """The evidence snapshot's kinds, one row each (§13.5 screen 49's tabs, D267)."""

    REQUIREMENTS = "REQUIREMENTS"
    SUBMISSIONS = "SUBMISSIONS"
    REVISIONS = "REVISIONS"
    DISCUSSION = "DISCUSSION"
    APPROVALS = "APPROVALS"
    TASK_BOARD = "TASK_BOARD"
    CHECKINS = "CHECKINS"
    SPLIT = "SPLIT"
    REVIEW = "REVIEW"
    GITHUB = "GITHUB"
    AGREEMENT = "AGREEMENT"
    PAYMENTS = "PAYMENTS"


class DisputeOutcome(enum.StrEnum):
    """§13.5 screen 49's decision form (D268), plus the two closing outcomes that keep every
    category decidable in every state it can reach."""

    RELEASE_FULL = "RELEASE_FULL"
    PARTIAL = "PARTIAL"
    REFUND = "REFUND"
    REQUEST_REVISION = "REQUEST_REVISION"
    NEW_SPLIT = "NEW_SPLIT"
    REMOVE_REVIEW = "REMOVE_REVIEW"
    KEEP_REVIEW = "KEEP_REVIEW"
    CLAIM_REJECTED = "CLAIM_REJECTED"
    NO_ACTION = "NO_ACTION"
    # Phase 14 (§25.6.3, D383).
    UPHOLD_CHANGES = "UPHOLD_CHANGES"
    EXTENSION = "EXTENSION"
    REVISED_SCOPE = "REVISED_SCOPE"
    FUND_BY = "FUND_BY"
    HANDOVER = "HANDOVER"
    TERMINATION = "TERMINATION"


DISPUTE_EVIDENCE_HOURS = 72  # §8 "EVIDENCE (72 h)"; no §6.2 key, so a named constant (D63)
DISPUTE_STATEMENTS_PER_PARTY = 20  # D290
DISPUTE_UNRESOLVED_DAYS = 7  # §13.5 screen 48 "unresolved disputes > 7 days" (D274)
EVIDENCE_SNAPSHOT_MAX_BYTES = 262_144  # §14.7's JSON limit, per snapshot (D267)


class AlertSeverity(enum.StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class AlertStatus(enum.StrEnum):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"


class PaymentStage(enum.StrEnum):
    """One derived stage per milestone, computed by the server (D199). Precedence:
    FROZEN > REFUNDED > PAID > IN_REVIEW > FUNDED > NOT_FUNDED."""

    NOT_FUNDED = "NOT_FUNDED"
    FUNDED = "FUNDED"
    IN_REVIEW = "IN_REVIEW"
    PAID = "PAID"
    FROZEN = "FROZEN"
    REFUNDED = "REFUNDED"


# --------------------------------------------------------------------------- named limits (D63)
# Abuse caps that have no §6.2 setting are named constants; the payment policy's own numbers
# (fee, pool, q_max, θ, auto-approval days, objection hours) are `pay.*` / `split.*` settings.

DEPOSIT_MIN_PAISA = 10_000  # ৳100 (D183)
DEPOSIT_MAX_PAISA = 100_000_000  # ৳10,00,000 (D183)
DEPOSITS_PER_DAY = 20  # per user, Asia/Dhaka day (D183)
WALLET_MAX_PAISA = 20_000_000_000  # the largest budget (D127) with its fee always fits (D183)
MAX_SPLIT_PROPOSALS = 5  # per milestone (D187)
SPLIT_OBJECTION_MIN = 20  # characters; it becomes the dispute's claim (D187, D189)
SPLIT_OBJECTION_MAX = 1000
DISPUTE_CLAIM_MIN = 20
DISPUTE_CLAIM_MAX = 4000
SUBMISSION_DESCRIPTION_MAX = 4000
SUBMISSION_EVIDENCE_MAX = 50
REVIEW_COMMENT_MAX = 2000
AUTO_APPROVAL_WARNING_HOURS = 48  # "auto-approves in 2 days" (§12, D186)
AUTO_APPROVAL_RATING = 4  # r̂ = 0.75 (§9.12, D186)
