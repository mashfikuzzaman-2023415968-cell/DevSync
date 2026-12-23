/** How a scored coding session ended, in the review queue's words. */
import type { AdminCodingItem } from "@/api/types";
import { formatScore } from "@/lib/format";

type BadgeTone = "success" | "warning" | "danger" | "neutral";

const ENDED: Record<string, { label: string; tone: BadgeTone }> = {
  FOCUS_LIMIT: { label: "Ended (left three times)", tone: "danger" },
  EXPIRED: { label: "Time ran out", tone: "warning" },
  SUBMITTED: { label: "Submitted", tone: "success" },
};

export function codingOutcome(a: AdminCodingItem): { label: string; tone: BadgeTone } {
  if (a.voided) return { label: "Voided", tone: "neutral" };
  if (a.status === "ERROR") return { label: "Couldn’t be judged", tone: "neutral" };
  return ENDED[a.ended_by ?? ""] ?? { label: "In progress", tone: "neutral" };
}

export const codingScore = (a: AdminCodingItem) =>
  a.score === null ? "None" : formatScore(Number(a.score));
