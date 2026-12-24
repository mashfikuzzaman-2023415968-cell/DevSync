"""One catalogue of notification types and their §12 categories (spec §12; D162, D163).

Every in-app notification and every non-account email names a `NotificationType`; each type
belongs to exactly one `Category` — a §12 row — and the user's switches are kept per category
(`notification_preferences.type`). Defaults follow §12's columns; mentions have an email that is
off by default (D153). Account and security emails are not here: they can't be switched off.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Category(StrEnum):
    BIDS_RECEIVED = "bids_received"
    BIDDING_OUTCOME = "bidding_outcome"
    FORMATION = "formation"
    SELECTED = "selected"
    BID_UPDATES = "bid_updates"
    INVITATION_RESPONSES = "invitation_responses"
    TEAM = "team"
    TASK_ASSIGNED = "task_assigned"
    MENTIONS = "mentions"
    BLOCKERS = "blockers"
    CHECKIN_REMINDER = "checkin_reminder"
    CRITICAL_RISK = "critical_risk"
    VERIFICATION = "verification"
    PLATFORM_ALERTS = "platform_alerts"
    MILESTONE_REVIEW = "milestone_review"
    MILESTONE_DECISION = "milestone_decision"
    PAYMENTS = "payments"
    SPLITS = "splits"
    DISPUTES = "disputes"
    FUNDING = "funding"
    REVIEWS = "reviews"
    REPUTATION = "reputation"
    POLICIES = "policies"
    AGREEMENT = "agreement"
    QUESTIONS = "questions"
    SANCTIONS = "sanctions"
    REPORTS = "reports"


@dataclass(frozen=True)
class CategoryInfo:
    label: str
    in_app: bool  # default
    email: bool  # default
    email_available: bool  # §12 has an email for this row (mentions: opt-in, D153)
    always_on: bool = False  # can't be switched off (D416)


CATEGORIES: dict[Category, CategoryInfo] = {
    Category.BIDS_RECEIVED: CategoryInfo(
        "New bids on your projects (daily email digest)", True, True, True
    ),
    Category.BIDDING_OUTCOME: CategoryInfo("Bidding closed or too few bids", True, True, True),
    Category.FORMATION: CategoryInfo(
        "Team formation finished and repairs ready", True, False, False
    ),
    Category.SELECTED: CategoryInfo("You were selected for a team", True, True, True),
    Category.BID_UPDATES: CategoryInfo("Changes to your bids", True, False, False),
    Category.INVITATION_RESPONSES: CategoryInfo(
        "Invitations accepted, declined or expired", True, False, False
    ),
    Category.TEAM: CategoryInfo("Project started, team lead and team changes", True, True, True),
    Category.TASK_ASSIGNED: CategoryInfo("A task was assigned to you", True, False, False),
    Category.MENTIONS: CategoryInfo("Someone mentioned you", True, False, True),
    Category.BLOCKERS: CategoryInfo("A teammate reported a blocker", True, False, False),
    Category.CHECKIN_REMINDER: CategoryInfo("Weekly check-in reminder", True, True, True),
    Category.CRITICAL_RISK: CategoryInfo(
        "A critical risk opened on your project", True, True, True
    ),
    Category.VERIFICATION: CategoryInfo("Assessment and verification results", True, False, False),
    # §12 "Integrity flag / platform alert": admins, in-app (D190).
    Category.PLATFORM_ALERTS: CategoryInfo("Platform alerts (admins)", True, False, False),
    # Phase 10: money (D192).
    Category.MILESTONE_REVIEW: CategoryInfo(
        "A milestone was submitted or approves itself in 2 days", True, True, True
    ),
    Category.MILESTONE_DECISION: CategoryInfo(
        "Milestone approved or changes requested", True, True, True
    ),
    Category.PAYMENTS: CategoryInfo("Payments released, rewards and reductions", True, True, True),
    Category.SPLITS: CategoryInfo("Split proposed or objected to", True, False, False),
    # §12 "Dispute opened / statement added / resolved" (D283).
    Category.DISPUTES: CategoryInfo(
        "A dispute was opened, answered, paused the project or decided", True, True, True
    ),
    Category.FUNDING: CategoryInfo("A milestone is waiting for funding", True, False, False),
    # Phase 11: reviews and reputation (§12 rows "Review window opened / reviews revealed /
    # review contested" and "Reputation updated": in-app only, D236).
    Category.REVIEWS: CategoryInfo(
        "Review window opened, reviews revealed or contested", True, False, False
    ),
    Category.REPUTATION: CategoryInfo("Your reputation was updated", True, False, False),
    # Phase 14 (§25.13).
    Category.SANCTIONS: CategoryInfo(
        "Warnings, limits and suspensions of your account", True, True, True, always_on=True
    ),
    Category.POLICIES: CategoryInfo("Policy updates", True, True, True, always_on=True),
    Category.REPORTS: CategoryInfo("What happened to your reports", True, True, True),
    Category.AGREEMENT: CategoryInfo(
        "Changes to the project agreement and plan changes", True, True, True
    ),
    Category.QUESTIONS: CategoryInfo("A question for you with a due time", True, True, True),
}


class NotificationType(StrEnum):
    # Phase 5–6: bidding
    NEW_BIDS = "NEW_BIDS"
    BIDDING_CLOSED = "BIDDING_CLOSED"
    TOO_FEW_BIDS = "TOO_FEW_BIDS"
    TOO_FEW_BIDS_REMINDER = "TOO_FEW_BIDS_REMINDER"
    PROJECT_CANCELLED = "PROJECT_CANCELLED"
    PROJECT_TERMS_CHANGED = "PROJECT_TERMS_CHANGED"
    BID_INELIGIBLE = "BID_INELIGIBLE"
    BIDDING_REOPENED = "BIDDING_REOPENED"
    SLOT_CLOSED = "SLOT_CLOSED"
    ROLE_ASSESSMENT_VOIDED = "ROLE_ASSESSMENT_VOIDED"
    CODING_ASSESSMENT_VOIDED = "CODING_ASSESSMENT_VOIDED"  # Phase 13 (D331)
    # Phase 7–8: formation and the team
    FORMATION_FINISHED = "FORMATION_FINISHED"
    REPAIR_READY = "REPAIR_READY"
    BID_NOT_SELECTED = "BID_NOT_SELECTED"
    INVITATION_SELECTED = "INVITATION_SELECTED"
    INVITATION_ACCEPTED = "INVITATION_ACCEPTED"
    INVITATION_DECLINED = "INVITATION_DECLINED"
    INVITATION_EXPIRED = "INVITATION_EXPIRED"
    PROJECT_STARTED = "PROJECT_STARTED"
    LEAD_CHOSEN = "LEAD_CHOSEN"
    LEAD_CHANGED = "LEAD_CHANGED"
    LEAD_DECLINED = "LEAD_DECLINED"
    LEAD_CHANGE_REQUESTED = "LEAD_CHANGE_REQUESTED"
    LEAD_CHANGE_DECIDED = "LEAD_CHANGE_DECIDED"
    MEMBER_LEFT = "MEMBER_LEFT"
    MEMBER_REMOVED = "MEMBER_REMOVED"
    REMOVAL_DECIDED = "REMOVAL_DECIDED"
    # Phase 9: the workspace
    TASK_ASSIGNED = "TASK_ASSIGNED"
    TASKS_UNASSIGNED = "TASKS_UNASSIGNED"
    MENTIONED = "MENTIONED"
    BLOCKER_REPORTED = "BLOCKER_REPORTED"
    CHECKIN_REMINDER = "CHECKIN_REMINDER"
    RISK_CRITICAL = "RISK_CRITICAL"
    # Phase 10: money
    PLATFORM_ALERT = "PLATFORM_ALERT"
    MILESTONE_SUBMITTED = "MILESTONE_SUBMITTED"
    AUTO_APPROVAL_SOON = "AUTO_APPROVAL_SOON"
    MILESTONE_APPROVED = "MILESTONE_APPROVED"
    MILESTONE_CHANGES_REQUESTED = "MILESTONE_CHANGES_REQUESTED"
    MILESTONE_AUTO_APPROVED = "MILESTONE_AUTO_APPROVED"
    PAYMENT_RELEASED = "PAYMENT_RELEASED"
    PAYMENT_REWARD = "PAYMENT_REWARD"
    PAYMENT_PENALTY = "PAYMENT_PENALTY"
    PAYMENTS_RELEASED_CLIENT = "PAYMENTS_RELEASED_CLIENT"
    SPLIT_PROPOSED = "SPLIT_PROPOSED"
    SPLIT_OBJECTION = "SPLIT_OBJECTION"
    DISPUTE_OPENED = "DISPUTE_OPENED"
    # Phase 12 (D283): statements, the window closing, withdrawal, decisions and the pause.
    DISPUTE_STATEMENT = "DISPUTE_STATEMENT"
    DISPUTE_UNDER_REVIEW = "DISPUTE_UNDER_REVIEW"
    DISPUTE_WITHDRAWN = "DISPUTE_WITHDRAWN"
    DISPUTE_RESOLVED = "DISPUTE_RESOLVED"
    # Phase 14 (§25.15): the five stages.
    DISPUTE_FORMAL_STAGE = "DISPUTE_FORMAL_STAGE"
    SETTLEMENT_OFFERED = "SETTLEMENT_OFFERED"
    SETTLEMENT_ACCEPTED = "SETTLEMENT_ACCEPTED"
    SETTLEMENT_DECLINED = "SETTLEMENT_DECLINED"
    INFO_REQUESTED = "INFO_REQUESTED"
    DISPUTE_DECISION = "DISPUTE_DECISION"
    DECISION_ACCEPTED = "DECISION_ACCEPTED"
    APPEAL_FILED = "APPEAL_FILED"
    APPEAL_DECIDED = "APPEAL_DECIDED"
    OUTCOME_EXECUTED = "OUTCOME_EXECUTED"
    DISPUTE_CLOSED = "DISPUTE_CLOSED"
    PROJECT_ON_HOLD = "PROJECT_ON_HOLD"
    PROJECT_RESUMED = "PROJECT_RESUMED"
    # Phase 12 (D275, §12 "Certificate verified/rejected"): admins' decisions about people.
    MEMBER_SUSPENDED = "MEMBER_SUSPENDED"
    CERTIFICATE_VERIFIED = "CERTIFICATE_VERIFIED"
    CERTIFICATE_REJECTED = "CERTIFICATE_REJECTED"
    MILESTONE_WAITING_FUNDING = "MILESTONE_WAITING_FUNDING"
    # Phase 11: reviews, reputation and integrity
    REVIEW_WINDOW_OPENED = "REVIEW_WINDOW_OPENED"
    REVIEWS_REVEALED = "REVIEWS_REVEALED"
    REVIEW_CONTESTED = "REVIEW_CONTESTED"
    REPUTATION_UPDATED = "REPUTATION_UPDATED"
    INTEGRITY_FLAG = "INTEGRITY_FLAG"
    # Phase 14: policies
    POLICY_UPDATED = "POLICY_UPDATED"
    SANCTION_ISSUED = "SANCTION_ISSUED"
    SANCTION_LIFTED = "SANCTION_LIFTED"
    SANCTION_ENDING = "SANCTION_ENDING"
    SANCTION_ENDED = "SANCTION_ENDED"
    AGREEMENT_CHANGED = "AGREEMENT_CHANGED"
    AGREEMENT_ACCEPTED = "AGREEMENT_ACCEPTED"
    PLAN_CHANGE_PROPOSED = "PLAN_CHANGE_PROPOSED"
    PLAN_CHANGE_APPROVED = "PLAN_CHANGE_APPROVED"
    PLAN_CHANGE_REJECTED = "PLAN_CHANGE_REJECTED"
    PLAN_CHANGE_EXPIRED = "PLAN_CHANGE_EXPIRED"
    QUESTION_ASKED = "QUESTION_ASKED"
    REVISION_LIMIT_REACHED = "REVISION_LIMIT_REACHED"
    REVIEW_RESPONSE = "REVIEW_RESPONSE"
    REPORT_RECEIVED = "REPORT_RECEIVED"
    REPORT_OUTCOME = "REPORT_OUTCOME"


CATEGORY_OF: dict[NotificationType, Category] = {
    NotificationType.NEW_BIDS: Category.BIDS_RECEIVED,
    NotificationType.BIDDING_CLOSED: Category.BIDDING_OUTCOME,
    NotificationType.TOO_FEW_BIDS: Category.BIDDING_OUTCOME,
    NotificationType.TOO_FEW_BIDS_REMINDER: Category.BIDDING_OUTCOME,
    NotificationType.PROJECT_CANCELLED: Category.BIDDING_OUTCOME,
    NotificationType.PROJECT_TERMS_CHANGED: Category.BID_UPDATES,
    NotificationType.BID_INELIGIBLE: Category.BID_UPDATES,
    NotificationType.BIDDING_REOPENED: Category.BID_UPDATES,
    NotificationType.SLOT_CLOSED: Category.BID_UPDATES,
    NotificationType.BID_NOT_SELECTED: Category.BID_UPDATES,
    NotificationType.ROLE_ASSESSMENT_VOIDED: Category.VERIFICATION,
    NotificationType.CODING_ASSESSMENT_VOIDED: Category.VERIFICATION,
    NotificationType.FORMATION_FINISHED: Category.FORMATION,
    NotificationType.REPAIR_READY: Category.FORMATION,
    NotificationType.INVITATION_SELECTED: Category.SELECTED,
    NotificationType.INVITATION_ACCEPTED: Category.INVITATION_RESPONSES,
    NotificationType.INVITATION_DECLINED: Category.INVITATION_RESPONSES,
    NotificationType.INVITATION_EXPIRED: Category.INVITATION_RESPONSES,
    NotificationType.PROJECT_STARTED: Category.TEAM,
    NotificationType.LEAD_CHOSEN: Category.TEAM,
    NotificationType.LEAD_CHANGED: Category.TEAM,
    NotificationType.LEAD_DECLINED: Category.TEAM,
    NotificationType.LEAD_CHANGE_REQUESTED: Category.TEAM,
    NotificationType.LEAD_CHANGE_DECIDED: Category.TEAM,
    NotificationType.MEMBER_LEFT: Category.TEAM,
    NotificationType.MEMBER_REMOVED: Category.TEAM,
    NotificationType.REMOVAL_DECIDED: Category.TEAM,
    NotificationType.TASK_ASSIGNED: Category.TASK_ASSIGNED,
    NotificationType.TASKS_UNASSIGNED: Category.TASK_ASSIGNED,
    NotificationType.MENTIONED: Category.MENTIONS,
    NotificationType.BLOCKER_REPORTED: Category.BLOCKERS,
    NotificationType.CHECKIN_REMINDER: Category.CHECKIN_REMINDER,
    NotificationType.RISK_CRITICAL: Category.CRITICAL_RISK,
    NotificationType.PLATFORM_ALERT: Category.PLATFORM_ALERTS,
    NotificationType.MILESTONE_SUBMITTED: Category.MILESTONE_REVIEW,
    NotificationType.AUTO_APPROVAL_SOON: Category.MILESTONE_REVIEW,
    NotificationType.MILESTONE_APPROVED: Category.MILESTONE_DECISION,
    NotificationType.MILESTONE_CHANGES_REQUESTED: Category.MILESTONE_DECISION,
    NotificationType.MILESTONE_AUTO_APPROVED: Category.MILESTONE_DECISION,
    NotificationType.PAYMENT_RELEASED: Category.PAYMENTS,
    NotificationType.PAYMENT_REWARD: Category.PAYMENTS,
    NotificationType.PAYMENT_PENALTY: Category.PAYMENTS,
    NotificationType.PAYMENTS_RELEASED_CLIENT: Category.PAYMENTS,
    NotificationType.SPLIT_PROPOSED: Category.SPLITS,
    NotificationType.SPLIT_OBJECTION: Category.SPLITS,
    NotificationType.DISPUTE_OPENED: Category.DISPUTES,
    NotificationType.DISPUTE_STATEMENT: Category.DISPUTES,
    NotificationType.DISPUTE_UNDER_REVIEW: Category.DISPUTES,
    NotificationType.DISPUTE_WITHDRAWN: Category.DISPUTES,
    NotificationType.DISPUTE_RESOLVED: Category.DISPUTES,
    NotificationType.DISPUTE_FORMAL_STAGE: Category.DISPUTES,
    NotificationType.SETTLEMENT_OFFERED: Category.DISPUTES,
    NotificationType.SETTLEMENT_ACCEPTED: Category.DISPUTES,
    NotificationType.SETTLEMENT_DECLINED: Category.DISPUTES,
    NotificationType.INFO_REQUESTED: Category.DISPUTES,
    NotificationType.DISPUTE_DECISION: Category.DISPUTES,
    NotificationType.DECISION_ACCEPTED: Category.DISPUTES,
    NotificationType.APPEAL_FILED: Category.DISPUTES,
    NotificationType.APPEAL_DECIDED: Category.DISPUTES,
    NotificationType.OUTCOME_EXECUTED: Category.DISPUTES,
    NotificationType.DISPUTE_CLOSED: Category.DISPUTES,
    NotificationType.PROJECT_ON_HOLD: Category.DISPUTES,
    NotificationType.PROJECT_RESUMED: Category.DISPUTES,
    NotificationType.MEMBER_SUSPENDED: Category.TEAM,
    NotificationType.CERTIFICATE_VERIFIED: Category.VERIFICATION,
    NotificationType.CERTIFICATE_REJECTED: Category.VERIFICATION,
    NotificationType.MILESTONE_WAITING_FUNDING: Category.FUNDING,
    NotificationType.REVIEW_WINDOW_OPENED: Category.REVIEWS,
    NotificationType.REVIEWS_REVEALED: Category.REVIEWS,
    NotificationType.REVIEW_CONTESTED: Category.REVIEWS,
    NotificationType.REPUTATION_UPDATED: Category.REPUTATION,
    # §12 "Integrity flag / platform alert": admins, in-app.
    NotificationType.INTEGRITY_FLAG: Category.PLATFORM_ALERTS,
    NotificationType.POLICY_UPDATED: Category.POLICIES,
    NotificationType.SANCTION_ISSUED: Category.SANCTIONS,
    NotificationType.SANCTION_LIFTED: Category.SANCTIONS,
    NotificationType.SANCTION_ENDING: Category.SANCTIONS,
    NotificationType.SANCTION_ENDED: Category.SANCTIONS,
    NotificationType.AGREEMENT_CHANGED: Category.AGREEMENT,
    NotificationType.AGREEMENT_ACCEPTED: Category.AGREEMENT,
    NotificationType.PLAN_CHANGE_PROPOSED: Category.AGREEMENT,
    NotificationType.PLAN_CHANGE_APPROVED: Category.AGREEMENT,
    NotificationType.PLAN_CHANGE_REJECTED: Category.AGREEMENT,
    NotificationType.PLAN_CHANGE_EXPIRED: Category.AGREEMENT,
    NotificationType.QUESTION_ASKED: Category.QUESTIONS,
    NotificationType.REVISION_LIMIT_REACHED: Category.MILESTONE_DECISION,
    NotificationType.REVIEW_RESPONSE: Category.REVIEWS,
    NotificationType.REPORT_RECEIVED: Category.REPORTS,
    NotificationType.REPORT_OUTCOME: Category.REPORTS,
}

if set(CATEGORY_OF) != set(NotificationType):  # import-time guard: every type has its row
    raise RuntimeError("a notification type has no §12 category")

# D416: a person must learn about these whatever their switches say. A type in a category that is
# always on counts too, so a category can mix switchable and fixed types.
ALWAYS_SENT: frozenset[NotificationType] = frozenset(
    kind for kind, cat in CATEGORY_OF.items() if CATEGORIES[cat].always_on
) | {NotificationType.DISPUTE_DECISION, NotificationType.APPEAL_DECIDED}

# Account and security emails (§12 row 1): always sent, never switchable (D163).
ACCOUNT_TEMPLATES = frozenset(
    {"verify_email", "reset_password", "account_exists", "account_locked", "new_device",
     "password_changed", "admin_invite"}
)  # fmt: skip
# Every other email template names the type whose category switch governs it.
TEMPLATE_TYPE: dict[str, NotificationType] = {
    "bidding_closed": NotificationType.BIDDING_CLOSED,
    "too_few_bids": NotificationType.TOO_FEW_BIDS,
    "new_bids_digest": NotificationType.NEW_BIDS,
    "invitation_selected": NotificationType.INVITATION_SELECTED,
    "invitation_replacement": NotificationType.INVITATION_SELECTED,
    "project_started": NotificationType.PROJECT_STARTED,
    "team_lead": NotificationType.LEAD_CHOSEN,
    "lead_changed": NotificationType.LEAD_CHANGED,
    "mentioned": NotificationType.MENTIONED,
    "checkin_reminder": NotificationType.CHECKIN_REMINDER,
    "risk_critical": NotificationType.RISK_CRITICAL,
    "milestone_submitted": NotificationType.MILESTONE_SUBMITTED,
    "auto_approval_soon": NotificationType.AUTO_APPROVAL_SOON,
    "milestone_decision": NotificationType.MILESTONE_APPROVED,
    "payment_member": NotificationType.PAYMENT_RELEASED,
    "payments_client": NotificationType.PAYMENTS_RELEASED_CLIENT,
    "dispute_opened": NotificationType.DISPUTE_OPENED,
    "dispute_statement": NotificationType.DISPUTE_STATEMENT,
    "dispute_resolved": NotificationType.DISPUTE_RESOLVED,
    "dispute_update": NotificationType.DISPUTE_FORMAL_STAGE,
    "policy_updated": NotificationType.POLICY_UPDATED,
    "sanction_notice": NotificationType.SANCTION_ISSUED,
    "agreement_changed": NotificationType.AGREEMENT_CHANGED,
    "plan_change": NotificationType.PLAN_CHANGE_PROPOSED,
    "question_asked": NotificationType.QUESTION_ASKED,
    "report_notice": NotificationType.REPORT_RECEIVED,
}


def category(kind: NotificationType | str) -> Category:
    """The §12 row of a type; anything outside the catalogue is refused (D162)."""
    return CATEGORY_OF[NotificationType(kind)]
