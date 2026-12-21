/**
 * The words people see for disputes (D284). The server sends enums; every screen maps them
 * through these functions, which repeat `backend/app/core/dispute_labels.py` and `fair_work_labels.py` word for word. Each
 * `switch` is exhaustive: a new value fails to compile until it has a label. A dispute payment
 * is "Dispute decision" (owned by `features/payments/labels.ts`, D268).
 */
import type {
  AppealIn,
  CaseAppeal,
  CaseDecision,
  CaseOffer,
  DisputeCategory,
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
      return "Formal case";
    case "UNDER_REVIEW":
      return "Under investigation";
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
      return "Deliverable";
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
    case "UPHOLD_CHANGES":
      return "Uphold the change request";
    case "EXTENSION":
      return "More time";
    case "REVISED_SCOPE":
      return "Agree the new scope first";
    case "FUND_BY":
      return "Pay by a set date";
    case "HANDOVER":
      return "Arrange a handover";
    case "TERMINATION":
      return "End the project";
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

type StatementKind = "NEGOTIATION" | "STATEMENT" | "INFO_ANSWER";

export function statementLabel(value: StatementKind): string {
  switch (value) {
    case "NEGOTIATION":
      return "Direct resolution";
    case "STATEMENT":
      return "Statement";
    case "INFO_ANSWER":
      return "Answer to a question";
    default:
      return unreachable(value);
  }
}

export function offerLabel(value: CaseOffer["status"]): string {
  switch (value) {
    case "OPEN":
      return "Waiting for an answer";
    case "ACCEPTED":
      return "Accepted";
    case "DECLINED":
      return "Declined";
    case "WITHDRAWN":
      return "Withdrawn";
    case "LAPSED":
      return "Ended with the stage";
    default:
      return unreachable(value);
  }
}

export function findingLabel(value: CaseDecision["finding_against"]): string {
  switch (value) {
    case "CLIENT":
      return "The client";
    case "DEVELOPER":
      return "The developer";
    case "BOTH":
      return "Both sides";
    case "NONE":
      return "Nobody";
    default:
      return unreachable(value);
  }
}

export function appealPartLabel(value: AppealIn["parts"][number]): string {
  switch (value) {
    case "FINDINGS":
      return "The findings";
    case "OUTCOME":
      return "The outcome";
    case "SANCTION":
      return "The sanction";
    case "PROCEDURE":
      return "The procedure";
    default:
      return unreachable(value);
  }
}

export function appealResultLabel(value: NonNullable<CaseAppeal["result"]>): string {
  switch (value) {
    case "CONFIRMED":
      return "Confirmed";
    case "MODIFIED":
      return "Changed";
    case "REVERSED":
      return "Reversed";
    case "RETURNED":
      return "Sent back for a new investigation";
    default:
      return unreachable(value);
  }
}

export function appealStatusLabel(value: CaseAppeal["status"]): string {
  switch (value) {
    case "FILED":
      return "Waiting for a senior admin";
    case "UNDER_REVIEW":
      return "Being reviewed";
    case "DECIDED":
      return "Decided";
    case "WITHDRAWN":
      return "Withdrawn";
    default:
      return unreachable(value);
  }
}

/** What an opener asks for: one of the outcomes, or a wish no outcome covers. */
const WISHES: Record<string, string> = {
  DIRECTIONS: "Clear directions for both sides",
  MEASURE: "A warning or another measure",
  OTHER: "Something else",
};

const OUTCOMES: ReadonlySet<string> = new Set<DisputeOutcomeKind>([
  "RELEASE_FULL",
  "PARTIAL",
  "REFUND",
  "REQUEST_REVISION",
  "NEW_SPLIT",
  "REMOVE_REVIEW",
  "KEEP_REVIEW",
  "CLAIM_REJECTED",
  "NO_ACTION",
  "UPHOLD_CHANGES",
  "EXTENSION",
  "REVISED_SCOPE",
  "FUND_BY",
  "HANDOVER",
  "TERMINATION",
]);

/** Cases from before Phase 14 hold the request in the opener's own words: those stay as they
 * are. */
export function wishLabel(value: string): string {
  if (Object.hasOwn(WISHES, value)) return WISHES[value] ?? value;
  return OUTCOMES.has(value) ? outcomeLabel(value as DisputeOutcomeKind) : value;
}

/** `RETURNED` is what an appeal's record says when it sends the case back. */
export function resultLabel(kind: string): string {
  return kind === "RETURNED" ? appealResultLabel("RETURNED") : wishLabel(kind);
}

/** A cited term: `m2.c1` is a criterion of the second milestone, anything else a term's key. */
export function termLabel(key: string): string {
  const item = /^m(\d+)\.([a-z]+)(\d+)$/.exec(key);
  if (!item) return key.charAt(0).toUpperCase() + key.slice(1).replaceAll("_", " ");
  return `Milestone ${item[1] ?? ""}, ${item[2] === "d" ? "deliverable" : "criterion"} ${item[3] ?? ""}`;
}

/** `core/legal_text.py`, word for word: it goes with every decision and appeal (§25.0). */
export const LEGAL_BOUNDARY =
  "DevSync's administrators make platform decisions under these rules. They are not courts and their decisions are not legal judgments. Nothing in this policy waives a right you have under the law of Bangladesh or stops you from seeking a remedy from a court or a competent authority.";
