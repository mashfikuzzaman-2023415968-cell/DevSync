/** One vocabulary for client trust (spec §25.3; plan section 7). */
import type { ClientTrust, PaymentRecord } from "@/api/types";
import type { Tone } from "@/components/ui/Display";

export const CATEGORY_ORDER = [
  "payment_reliability",
  "communication",
  "requirement_clarity",
  "fairness",
] as const;

const count = (n: number, one: string, many: string) => `${String(n)} ${n === 1 ? one : many}`;

export const projectsWords = (n: number) => count(n, "completed project", "completed projects");
export const reviewsWords = (n: number) => count(n, "review", "reviews");

/** "4.3 out of 5 from 6 reviews", or "New client". Stars are smoothed for display only. */
export function starsSentence(t: Pick<ClientTrust, "new_client" | "stars" | "review_count">) {
  if (t.new_client) return "New client";
  if (t.stars === null) return "No reviews yet";
  return `${stars(t.stars)} out of 5 from ${reviewsWords(t.review_count)}`;
}

export const stars = (value: string | number) => Number(value).toFixed(1);

export function reliabilityWords(t: Pick<ClientTrust, "payment_reliability_percent">): string {
  return t.payment_reliability_percent === null
    ? "Not enough records yet"
    : `${String(t.payment_reliability_percent)}% on time`;
}

export function againWords(
  t: Pick<ClientTrust, "would_work_again_percent" | "would_work_again_answers">,
): string {
  return t.would_work_again_percent === null
    ? "Not enough answers yet"
    : `${String(t.would_work_again_percent)}% of ${String(t.would_work_again_answers)} developers`;
}

export const RECORD_KINDS: Record<PaymentRecord["kind"], string> = {
  FUNDING: "Funding",
  RELEASE: "Payment",
};

export const RECORD_STATUS: Record<PaymentRecord["status"], { label: string; tone: Tone }> = {
  ON_TIME: { label: "On time", tone: "success" },
  LATE: { label: "Late", tone: "danger" },
  PENDING: { label: "Waiting", tone: "neutral" },
  DISPUTED: { label: "Disputed", tone: "warning" },
  RESOLVED_DISPUTE: { label: "Resolved dispute", tone: "neutral" },
};

export const RECORD_NOTES: Record<NonNullable<PaymentRecord["note"]>, string> = {
  OVERDUE: "Overdue",
  AUTO_RELEASED: "Released automatically",
  CHANGES_ASKED_LATE: "Changes were asked for after the review period",
  PAID_AFTER_DECISION: "Paid after a dispute decision",
};
