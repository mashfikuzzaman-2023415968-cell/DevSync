/** The words for reports (§25.8). They repeat backend/app/core/fair_work_labels.py (D199). */
import type {
  ContentRule,
  MyReport,
  ReportAction,
  ReportCategory,
  ReportTarget,
} from "@/api/types";

export const REPORT_CATEGORY_LABELS: Record<ReportCategory, string> = {
  HARASSMENT_OR_THREAT: "Harassment or threats",
  DISCRIMINATION: "Discrimination",
  FAKE_PROFILE_OR_HISTORY: "False profile or history",
  PAYMENT_MANIPULATION: "Payment manipulation",
  PLAGIARISM: "Plagiarism",
  UNAUTHORIZED_ACCESS: "Unauthorised access",
  CREDENTIAL_OR_CONFIDENTIAL_SHARING: "Shared credentials or confidential data",
  RETALIATORY_REVIEW_OR_FALSE_COMPLAINT: "Retaliation or a false complaint",
  RATING_MANIPULATION: "Rating manipulation",
  PAYMENT_CIRCUMVENTION: "Payment outside DevSync",
  MALICIOUS_CODE: "Malicious code",
  IMPERSONATION: "Impersonation",
  INVESTIGATION_INTERFERENCE: "Interfering with an investigation",
  REVIEW_CONTENT: "Review content",
  OTHER: "Something else",
};
export const REPORT_CATEGORIES = Object.keys(REPORT_CATEGORY_LABELS) as ReportCategory[];

export const REPORT_STATUS_LABELS: Record<MyReport["status"], string> = {
  RECEIVED: "Received",
  UNDER_REVIEW: "Under review",
  ACTIONED: "Action taken",
  NO_ACTION: "No breach found",
};

export const REPORT_ACTION_LABELS: Record<ReportAction, string> = {
  HIDE_CONTENT: "Content hidden",
  SANCTION: "Sanction issued",
  MISCONDUCT_CASE: "Misconduct case opened",
  NONE: "No action",
};

export const CONTENT_RULE_LABELS: Record<ContentRule, string> = {
  THREATS: "Threats or harassment",
  PRIVATE_INFORMATION: "Private information about someone",
  DISCRIMINATION: "Discriminatory language",
  ABUSE: "Abusive or insulting language",
};

export const TARGET_LABELS: Record<ReportTarget, string> = {
  USER: "Person",
  REVIEW: "Review",
  REVIEW_RESPONSE: "Response to a review",
  TASK_COMMENT: "Task comment",
  DISCUSSION_POST: "Discussion post",
  DISPUTE_STATEMENT: "Dispute statement",
};

/** What the reporter reads about the outcome: general terms only (§25.8). */
export const OUTCOME_TEXT: Record<MyReport["status"], string> = {
  RECEIVED: "Waiting for an admin.",
  UNDER_REVIEW: "An admin is looking at it.",
  ACTIONED: "We took action under the rules. For privacy we don’t share the details.",
  NO_ACTION: "We found no breach of the rules.",
};
