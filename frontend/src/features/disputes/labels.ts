/**
 * The words people see for disputes (D284). The server sends enums; every screen maps them
 * through these functions, which repeat `backend/app/core/dispute_labels.py` word for word. Each
 * `switch` is exhaustive: a new value fails to compile until it has a label. A dispute payment
 * is "Dispute decision" (owned by `features/payments/labels.ts`, D268).
 */
import type {
  DisputeCategory,
  DisputeIn,
  DisputeOutcomeKind,
  DisputeStatus,
  EvidenceKind,
} from "@/api/types";

type Tone = "neutral" | "primary" | "success" | "warning" | "danger" | "info";

function unreachable(value: never): never {
  throw new Error(`No label for ${String(value)}`);
}

export function disputeStatusLabel(value: DisputeStatus): string {
  switch (value) {
    case "OPEN":
      return "Opening";
    case "EVIDENCE":
      return "Collecting evidence";
    case "UNDER_REVIEW":
      return "With an admin";
    case "RESOLVED":
      return "Decided";
    case "WITHDRAWN":
      return "Withdrawn";
    case "NEGOTIATION":
      return "Direct resolution";
    case "SETTLED":
      return "Settled";
    case "APPEAL_WINDOW":
      return "Decided, can be appealed";
    case "APPEALED":
      return "Appeal in progress";
    case "CLOSED":
      return "Closed";
    default:
      return unreachable(value);
  }
}

export function disputeStatusTone(value: DisputeStatus): Tone {
  switch (value) {
    case "OPEN":
    case "NEGOTIATION":
    case "EVIDENCE":
      return "warning";
    case "UNDER_REVIEW":
    case "APPEAL_WINDOW":
    case "APPEALED":
      return "info";
    case "RESOLVED":
    case "SETTLED":
      return "success";
    case "WITHDRAWN":
    case "CLOSED":
      return "neutral";
    default:
      return unreachable(value);
  }
}

export function disputeCategoryLabel(value: DisputeCategory): string {
  switch (value) {
    case "MILESTONE_QUALITY":
      return "Quality of the work";
    case "PAYMENT_SPLIT":
      return "Payment split";
    case "UNFAIR_REVIEW":
      return "Unfair review";
    case "MEMBER_LEFT":
      return "A member left";
    case "OTHER":
      return "Something else";
    case "PAYMENT":
      return "Payment";
    case "SCOPE":
      return "Scope of work";
    case "DEADLINE":
      return "Deadline";
    case "COMMUNICATION":
      return "Communication";
    case "ABANDONMENT":
      return "Abandoned project";
    case "INTELLECTUAL_PROPERTY":
      return "Intellectual property";
    case "CONFIDENTIALITY":
      return "Confidentiality";
    case "MISCONDUCT":
      return "Misconduct";
    default:
      return unreachable(value);
  }
}

export function outcomeLabel(value: DisputeOutcomeKind): string {
  switch (value) {
    case "RELEASE_FULL":
      return "Release the full payment";
    case "PARTIAL":
      return "Release part, refund the rest";
    case "REFUND":
      return "Refund the client";
    case "REQUEST_REVISION":
      return "Revision requested by an admin";
    case "NEW_SPLIT":
      return "Set a new split";
    case "REMOVE_REVIEW":
      return "Remove the review";
    case "KEEP_REVIEW":
      return "Keep the review";
    case "CLAIM_REJECTED":
      return "Claim rejected";
    case "NO_ACTION":
      return "No action";
    default:
      return unreachable(value);
  }
}

export function evidenceLabel(value: EvidenceKind): string {
  switch (value) {
    case "REQUIREMENTS":
      return "Requirements";
    case "SUBMISSIONS":
      return "Submissions and files";
    case "REVISIONS":
      return "Revisions";
    case "DISCUSSION":
      return "Comments and discussion";
    case "APPROVALS":
      return "Approval history";
    case "TASK_BOARD":
      return "Task board";
    case "CHECKINS":
      return "Check-ins";
    case "SPLIT":
      return "Split";
    case "REVIEW":
      return "Review";
    case "GITHUB":
      return "GitHub";
    case "AGREEMENT":
      return "Agreement";
    case "PAYMENTS":
      return "Payments";
    default:
      return unreachable(value);
  }
}

export type Side = "OPENER" | "RESPONDENT" | "SUBJECT";

export function sideLabel(value: Side): string {
  switch (value) {
    case "OPENER":
      return "Opened the dispute";
    case "RESPONDENT":
      return "Other side";
    case "SUBJECT":
      return "The dispute is about them";
    default:
      return unreachable(value);
  }
}

/** The categories a participant may open from the workspace, with one line each. The other
 * two open where they happen: a quality dispute from a milestone in review, a split objection
 * from the Payments tab (D266). */
export const OPENABLE_HERE: {
  value: DisputeIn["category"];
  label: string;
  hint: string;
}[] = [
  {
    value: "MEMBER_LEFT",
    label: "A member left",
    hint: "The client or the lead: what happens to their part and their share. The work pauses until an admin decides.",
  },
  {
    value: "OTHER",
    label: "Something else",
    hint: "Anything about the project, with or without a milestone.",
  },
];
