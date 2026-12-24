"""One vocabulary for Phase 14's records, from the database to the screen (spec §13.10, the D199
rule). The frontend repeats these words in each feature's `labels.ts`; tests compare both with
every enum value. The words for dispute categories and stages are in `dispute_labels.py`."""

from __future__ import annotations

import enum
from collections.abc import Mapping
from typing import Any

from app.core.fair_work_types import (
    AgreementStatus,
    AppealPart,
    AppealResult,
    AppealStatus,
    Confidentiality,
    ContentRule,
    FindingAgainst,
    IpOwnership,
    OfferStatus,
    PlanChangeKind,
    PolicyKind,
    PortfolioUse,
    ReportAction,
    ReportCategory,
    ReportStatus,
    SanctionKind,
    SanctionScope,
    SanctionStatus,
)

POLICY_LABELS: dict[PolicyKind, str] = {
    PolicyKind.RIGHTS_POLICY: "Rights and dispute policy",
    PolicyKind.TERMS_OF_USE: "Terms of use",
    PolicyKind.PRIVACY_NOTICE: "Privacy notice",
}

AGREEMENT_LABELS: dict[AgreementStatus, str] = {
    AgreementStatus.PROPOSED: "Waiting for acceptance",
    AgreementStatus.ACCEPTED: "Accepted by everyone",
    AgreementStatus.SUPERSEDED: "Replaced by a newer version",
}

IP_LABELS: dict[IpOwnership, str] = {
    IpOwnership.CLIENT_ON_FULL_PAYMENT: "The client owns the work once it is fully paid",
    IpOwnership.CLIENT_LICENCE_DEVELOPER_OWNS: "The developers own the work, the client may use it",
}

PORTFOLIO_LABELS: dict[PortfolioUse, str] = {
    PortfolioUse.ALLOWED: "Allowed",
    PortfolioUse.ALLOWED_AFTER_PUBLIC_LAUNCH: "Allowed after the public launch",
    PortfolioUse.NOT_ALLOWED: "Not allowed",
}

CONFIDENTIALITY_LABELS: dict[Confidentiality, str] = {
    Confidentiality.STANDARD: "Standard",
    Confidentiality.STRICT: "Strict",
}

PLAN_CHANGE_LABELS: dict[PlanChangeKind, str] = {
    PlanChangeKind.EXTEND_MILESTONE: "More time for a milestone",
    PlanChangeKind.CHANGE_ORDER: "Extra paid work",
}

OFFER_LABELS: dict[OfferStatus, str] = {
    OfferStatus.OPEN: "Waiting for an answer",
    OfferStatus.ACCEPTED: "Accepted",
    OfferStatus.DECLINED: "Declined",
    OfferStatus.WITHDRAWN: "Withdrawn",
    OfferStatus.LAPSED: "Ended with the stage",
}

FINDING_LABELS: dict[FindingAgainst, str] = {
    FindingAgainst.CLIENT: "The client",
    FindingAgainst.DEVELOPER: "The developer",
    FindingAgainst.BOTH: "Both sides",
    FindingAgainst.NONE: "Nobody",
}

APPEAL_PART_LABELS: dict[AppealPart, str] = {
    AppealPart.FINDINGS: "The findings",
    AppealPart.OUTCOME: "The outcome",
    AppealPart.SANCTION: "The sanction",
    AppealPart.PROCEDURE: "The procedure",
}

APPEAL_STATUS_LABELS: dict[AppealStatus, str] = {
    AppealStatus.FILED: "Waiting for a senior admin",
    AppealStatus.UNDER_REVIEW: "Being reviewed",
    AppealStatus.DECIDED: "Decided",
    AppealStatus.WITHDRAWN: "Withdrawn",
}

APPEAL_RESULT_LABELS: dict[AppealResult, str] = {
    AppealResult.CONFIRMED: "Confirmed",
    AppealResult.MODIFIED: "Changed",
    AppealResult.REVERSED: "Reversed",
    AppealResult.RETURNED: "Sent back for a new investigation",
}

SANCTION_LABELS: dict[SanctionKind, str] = {
    SanctionKind.INFORMAL_WARNING: "Informal warning",
    SanctionKind.FORMAL_WARNING: "Formal warning",
    SanctionKind.RESTRICTION: "Restriction",
    SanctionKind.SUSPENSION: "Suspension",
    SanctionKind.BAN: "Ban",
}

SCOPE_LABELS: dict[SanctionScope, str] = {
    SanctionScope.BIDDING: "Bidding",
    SanctionScope.PUBLISHING: "Publishing projects",
    SanctionScope.MESSAGING: "Messages",
    SanctionScope.REVIEWING: "Reviews",
    SanctionScope.OPENING_CASES: "Opening disputes",
}

SANCTION_STATUS_LABELS: dict[SanctionStatus, str] = {
    SanctionStatus.ACTIVE: "Active",
    SanctionStatus.EXPIRED: "Ended",
    SanctionStatus.LIFTED: "Lifted by an admin",
    SanctionStatus.OVERTURNED: "Overturned on appeal",
    SanctionStatus.FINAL: "Final",
}

REPORT_CATEGORY_LABELS: dict[ReportCategory, str] = {
    ReportCategory.HARASSMENT_OR_THREAT: "Harassment or threats",
    ReportCategory.DISCRIMINATION: "Discrimination",
    ReportCategory.FAKE_PROFILE_OR_HISTORY: "False profile or history",
    ReportCategory.PAYMENT_MANIPULATION: "Payment manipulation",
    ReportCategory.PLAGIARISM: "Plagiarism",
    ReportCategory.UNAUTHORIZED_ACCESS: "Unauthorised access",
    ReportCategory.CREDENTIAL_OR_CONFIDENTIAL_SHARING: "Shared credentials or confidential data",
    ReportCategory.RETALIATORY_REVIEW_OR_FALSE_COMPLAINT: "Retaliation or a false complaint",
    ReportCategory.RATING_MANIPULATION: "Rating manipulation",
    ReportCategory.PAYMENT_CIRCUMVENTION: "Payment outside DevSync",
    ReportCategory.MALICIOUS_CODE: "Malicious code",
    ReportCategory.IMPERSONATION: "Impersonation",
    ReportCategory.INVESTIGATION_INTERFERENCE: "Interfering with an investigation",
    ReportCategory.REVIEW_CONTENT: "Review content",
    ReportCategory.OTHER: "Something else",
}

REPORT_STATUS_LABELS: dict[ReportStatus, str] = {
    ReportStatus.RECEIVED: "Received",
    ReportStatus.UNDER_REVIEW: "Under review",
    ReportStatus.ACTIONED: "Action taken",
    ReportStatus.NO_ACTION: "No breach found",
}

REPORT_ACTION_LABELS: dict[ReportAction, str] = {
    ReportAction.HIDE_CONTENT: "Content hidden",
    ReportAction.SANCTION: "Sanction issued",
    ReportAction.MISCONDUCT_CASE: "Misconduct case opened",
    ReportAction.NONE: "No action",
}

# Shown after "Hidden by an administrator: ", and kept as the public reason (20 or more characters).
CONTENT_RULE_LABELS: dict[ContentRule, str] = {
    ContentRule.THREATS: "Threats or harassment",
    ContentRule.PRIVATE_INFORMATION: "Private information about someone",
    ContentRule.DISCRIMINATION: "Discriminatory language",
    ContentRule.ABUSE: "Abusive or insulting language",
}

ALL: tuple[tuple[type[enum.StrEnum], Mapping[Any, str]], ...] = (
    (PolicyKind, POLICY_LABELS),
    (AgreementStatus, AGREEMENT_LABELS),
    (IpOwnership, IP_LABELS),
    (PortfolioUse, PORTFOLIO_LABELS),
    (Confidentiality, CONFIDENTIALITY_LABELS),
    (PlanChangeKind, PLAN_CHANGE_LABELS),
    (OfferStatus, OFFER_LABELS),
    (FindingAgainst, FINDING_LABELS),
    (AppealPart, APPEAL_PART_LABELS),
    (AppealStatus, APPEAL_STATUS_LABELS),
    (AppealResult, APPEAL_RESULT_LABELS),
    (SanctionKind, SANCTION_LABELS),
    (SanctionScope, SCOPE_LABELS),
    (SanctionStatus, SANCTION_STATUS_LABELS),
    (ReportCategory, REPORT_CATEGORY_LABELS),
    (ReportStatus, REPORT_STATUS_LABELS),
    (ReportAction, REPORT_ACTION_LABELS),
    (ContentRule, CONTENT_RULE_LABELS),
)

if any(set(labels) != set(kind) for kind, labels in ALL):  # import-time guard
    raise RuntimeError("a Phase 14 value has no label")
