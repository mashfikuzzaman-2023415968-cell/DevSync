"""Vocabularies of Phase 14 (spec §25.1): policies, agreements, offers, decisions, appeals,
sanctions and reports. In `core` so models, schemas and services share the same objects; labels
for people are in `app/core/fair_work_labels.py`."""

from __future__ import annotations

import enum


class PolicyKind(enum.StrEnum):
    RIGHTS_POLICY = "RIGHTS_POLICY"
    TERMS_OF_USE = "TERMS_OF_USE"
    PRIVACY_NOTICE = "PRIVACY_NOTICE"


class PolicyStatus(enum.StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"


class LegalReview(enum.StrEnum):
    PENDING = "PENDING"
    REVIEWED = "REVIEWED"


class AgreementStatus(enum.StrEnum):
    PROPOSED = "PROPOSED"
    ACCEPTED = "ACCEPTED"
    SUPERSEDED = "SUPERSEDED"


class AgreementRole(enum.StrEnum):
    CLIENT = "CLIENT"
    MEMBER = "MEMBER"


class IpOwnership(enum.StrEnum):
    CLIENT_ON_FULL_PAYMENT = "CLIENT_ON_FULL_PAYMENT"
    CLIENT_LICENCE_DEVELOPER_OWNS = "CLIENT_LICENCE_DEVELOPER_OWNS"


class PortfolioUse(enum.StrEnum):
    ALLOWED = "ALLOWED"
    ALLOWED_AFTER_PUBLIC_LAUNCH = "ALLOWED_AFTER_PUBLIC_LAUNCH"
    NOT_ALLOWED = "NOT_ALLOWED"


class Confidentiality(enum.StrEnum):
    STANDARD = "STANDARD"
    STRICT = "STRICT"


class PlanChangeKind(enum.StrEnum):
    EXTEND_MILESTONE = "EXTEND_MILESTONE"
    CHANGE_ORDER = "CHANGE_ORDER"


class ThreadKind(enum.StrEnum):
    GENERAL = "GENERAL"
    QUESTION = "QUESTION"


class ResponseStatus(enum.StrEnum):
    VISIBLE = "VISIBLE"
    HIDDEN_BY_ADMIN = "HIDDEN_BY_ADMIN"


class StatementKind(enum.StrEnum):
    STATEMENT = "STATEMENT"
    NEGOTIATION = "NEGOTIATION"
    INFO_ANSWER = "INFO_ANSWER"


class OfferStatus(enum.StrEnum):
    OPEN = "OPEN"
    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    WITHDRAWN = "WITHDRAWN"
    LAPSED = "LAPSED"


class AssignmentAction(enum.StrEnum):
    CLAIMED = "CLAIMED"
    ASSIGNED = "ASSIGNED"
    RECUSED = "RECUSED"
    RELEASED = "RELEASED"


class InfoRequestStatus(enum.StrEnum):
    OPEN = "OPEN"
    ANSWERED = "ANSWERED"
    LAPSED = "LAPSED"


class DecisionKind(enum.StrEnum):
    DECISION = "DECISION"
    APPEAL = "APPEAL"


class FindingAgainst(enum.StrEnum):
    CLIENT = "CLIENT"
    DEVELOPER = "DEVELOPER"
    BOTH = "BOTH"
    NONE = "NONE"


class AppealResult(enum.StrEnum):
    CONFIRMED = "CONFIRMED"
    MODIFIED = "MODIFIED"
    REVERSED = "REVERSED"
    RETURNED = "RETURNED"


class AppealSubject(enum.StrEnum):
    DECISION = "DECISION"
    SANCTION = "SANCTION"


class AppealPart(enum.StrEnum):
    FINDINGS = "FINDINGS"
    OUTCOME = "OUTCOME"
    SANCTION = "SANCTION"
    PROCEDURE = "PROCEDURE"


class AppealStatus(enum.StrEnum):
    FILED = "FILED"
    UNDER_REVIEW = "UNDER_REVIEW"
    DECIDED = "DECIDED"
    WITHDRAWN = "WITHDRAWN"


class SanctionKind(enum.StrEnum):
    INFORMAL_WARNING = "INFORMAL_WARNING"
    FORMAL_WARNING = "FORMAL_WARNING"
    RESTRICTION = "RESTRICTION"
    SUSPENSION = "SUSPENSION"
    BAN = "BAN"


class SanctionScope(enum.StrEnum):
    BIDDING = "BIDDING"
    PUBLISHING = "PUBLISHING"
    MESSAGING = "MESSAGING"
    REVIEWING = "REVIEWING"
    OPENING_CASES = "OPENING_CASES"


class SanctionStatus(enum.StrEnum):
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    LIFTED = "LIFTED"
    OVERTURNED = "OVERTURNED"
    FINAL = "FINAL"


class SanctionSource(enum.StrEnum):
    DISPUTE = "DISPUTE"
    REPORT = "REPORT"
    FLAG = "FLAG"
    DIRECT = "DIRECT"


class BannedKind(enum.StrEnum):
    EMAIL = "EMAIL"
    PHONE = "PHONE"


class ReportTarget(enum.StrEnum):
    USER = "USER"
    REVIEW = "REVIEW"
    REVIEW_RESPONSE = "REVIEW_RESPONSE"
    TASK_COMMENT = "TASK_COMMENT"
    DISCUSSION_POST = "DISCUSSION_POST"
    DISPUTE_STATEMENT = "DISPUTE_STATEMENT"


class ReportCategory(enum.StrEnum):
    """One per item of policy Part 8 (§25.8)."""

    HARASSMENT_OR_THREAT = "HARASSMENT_OR_THREAT"
    DISCRIMINATION = "DISCRIMINATION"
    FAKE_PROFILE_OR_HISTORY = "FAKE_PROFILE_OR_HISTORY"
    PAYMENT_MANIPULATION = "PAYMENT_MANIPULATION"
    PLAGIARISM = "PLAGIARISM"
    UNAUTHORIZED_ACCESS = "UNAUTHORIZED_ACCESS"
    CREDENTIAL_OR_CONFIDENTIAL_SHARING = "CREDENTIAL_OR_CONFIDENTIAL_SHARING"
    RETALIATORY_REVIEW_OR_FALSE_COMPLAINT = "RETALIATORY_REVIEW_OR_FALSE_COMPLAINT"
    RATING_MANIPULATION = "RATING_MANIPULATION"
    PAYMENT_CIRCUMVENTION = "PAYMENT_CIRCUMVENTION"
    MALICIOUS_CODE = "MALICIOUS_CODE"
    IMPERSONATION = "IMPERSONATION"
    INVESTIGATION_INTERFERENCE = "INVESTIGATION_INTERFERENCE"
    REVIEW_CONTENT = "REVIEW_CONTENT"
    OTHER = "OTHER"


class ReportStatus(enum.StrEnum):
    RECEIVED = "RECEIVED"
    UNDER_REVIEW = "UNDER_REVIEW"
    ACTIONED = "ACTIONED"
    NO_ACTION = "NO_ACTION"


class ContentRule(enum.StrEnum):
    """The content rules a hidden review comment or response broke (§25.3.5, policy 12.1)."""

    THREATS = "THREATS"
    PRIVATE_INFORMATION = "PRIVATE_INFORMATION"
    DISCRIMINATION = "DISCRIMINATION"
    ABUSE = "ABUSE"


class ReportAction(enum.StrEnum):
    HIDE_CONTENT = "HIDE_CONTENT"
    SANCTION = "SANCTION"
    MISCONDUCT_CASE = "MISCONDUCT_CASE"
    NONE = "NONE"


# The nine investigation steps of policy 9.4, all ticked before a decision (§25.6.3).
CHECKLIST_KEYS = (
    "agreement",
    "deliverables",
    "task_history",
    "messages",
    "payments",
    "revisions_and_approvals",
    "party_evidence",
    "policy_provisions",
    "reasoning",
)
# The six factors of policy 10.4 (§25.7.2).
SANCTION_FACTORS = ("severity", "intent", "harm", "repeat", "cooperation", "remediation")

PURGED_TEXT = "Removed after the retention period"  # §25.9; the purge trigger checks it


def sql_in(*values: enum.StrEnum | type[enum.StrEnum]) -> str:
    """The body of a constant `IN (…)` check from an enum class (DDL only, no input reaches it)."""
    members: list[str] = []
    for value in values:
        members += [m.value for m in value] if isinstance(value, type) else [value.value]
    return ", ".join(f"'{m}'" for m in members)
