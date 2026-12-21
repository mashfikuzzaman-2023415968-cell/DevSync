/**
 * One vocabulary for reviews (spec §13.10; the D199 rule, D241). Mirrors
 * `backend/app/core/review_labels.py`; both are tested against every value.
 */
import type { ReviewKind, ReviewView } from "@/api/types";

export const CATEGORIES: Record<ReviewKind, readonly string[]> = {
  CLIENT_TO_DEV: ["communication", "quality", "timeliness"],
  DEV_TO_DEV: ["collaboration", "reliability", "help"],
  DEV_TO_CLIENT: ["payment_reliability", "communication", "requirement_clarity", "fairness"],
};

export const CATEGORY_LABELS: Record<string, string> = {
  communication: "Communication",
  quality: "Quality of work",
  timeliness: "Timeliness",
  collaboration: "Collaboration",
  reliability: "Reliability",
  help: "Helping teammates",
  payment_reliability: "Payment reliability",
  requirement_clarity: "Clear requirements",
  fairness: "Fairness",
};

export const KIND_LABELS: Record<ReviewKind, string> = {
  CLIENT_TO_DEV: "Client about a developer",
  DEV_TO_DEV: "Teammate about a teammate",
  DEV_TO_CLIENT: "Developer about the client",
};

export const VISIBILITY_LABELS: Record<ReviewView["visibility"], string> = {
  HIDDEN: "Hidden until everyone has reviewed",
  VISIBLE: "Revealed",
};

export const STATUS_LABELS: Record<ReviewView["status"], string> = {
  ACTIVE: "Counts",
  CONTESTED: "Contested: not counted until decided",
  INVALIDATED: "Removed",
};

export const CONTEST_LABELS: Record<NonNullable<ReviewView["contest_status"]>, string> = {
  OPEN: "Waiting for an admin",
  UPHELD: "Upheld: the review was removed",
  REJECTED: "Not upheld: the review counts",
};

export const VERBS = {
  submit: "Submit review",
  submitted: "Review submitted",
  contest: "Contest review",
  contested: "Contest sent",
} as const;

/** The prompt for one pending review, in plain words. */
export function reviewPrompt(kind: ReviewKind, name: string): string {
  switch (kind) {
    case "CLIENT_TO_DEV":
      return `How did ${name} do on this project?`;
    case "DEV_TO_DEV":
      return `How was working with ${name}?`;
    case "DEV_TO_CLIENT":
      return `How was working for ${name}?`;
  }
}
