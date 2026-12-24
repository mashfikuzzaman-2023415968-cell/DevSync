/** The words for sanctions (§25.7). They repeat backend/app/core/fair_work_labels.py (D199). */
import type { SanctionFactors, SanctionKind, SanctionScope, SanctionStatus } from "@/api/types";
import { formatDateTime } from "@/lib/format";

export const SANCTION_LABELS: Record<SanctionKind, string> = {
  INFORMAL_WARNING: "Informal warning",
  FORMAL_WARNING: "Formal warning",
  RESTRICTION: "Restriction",
  SUSPENSION: "Suspension",
  BAN: "Ban",
};
export const SANCTION_KINDS = Object.keys(SANCTION_LABELS) as SanctionKind[];

export const SCOPE_LABELS: Record<SanctionScope, string> = {
  BIDDING: "Bidding",
  PUBLISHING: "Publishing projects",
  MESSAGING: "Messages",
  REVIEWING: "Reviews",
  OPENING_CASES: "Opening disputes",
};
export const SCOPES = Object.keys(SCOPE_LABELS) as SanctionScope[];

export const SANCTION_STATUS_LABELS: Record<SanctionStatus, string> = {
  ACTIVE: "Active",
  EXPIRED: "Ended",
  LIFTED: "Lifted by an admin",
  OVERTURNED: "Overturned on appeal",
  FINAL: "Final",
};

/** What each kind does, for the admin who chooses it. */
export const SANCTION_EFFECTS: Record<SanctionKind, string> = {
  INFORMAL_WARNING: "A note to the person. It changes nothing on their account.",
  FORMAL_WARNING: "Recorded on their account. They can keep working.",
  RESTRICTION: "Stops the actions you choose, for a set time.",
  SUSPENSION:
    "Signs them out everywhere. They can sign in only to read this, appeal, answer an open case and get their data.",
  BAN: "Works like a suspension while they can appeal, then becomes final.",
};

/** The six factors of policy 10.4: each is weighed in words. */
export const FACTORS: [keyof SanctionFactors, string][] = [
  ["severity", "How serious it was"],
  ["intent", "Whether it was intended"],
  ["harm", "The harm it did"],
  ["repeat", "Whether it happened before"],
  ["cooperation", "How they cooperated"],
  ["remediation", "What they did to put it right"],
];

/** "Restriction: messages, reviews". */
export function sanctionTitle(kind: SanctionKind, scopes: readonly SanctionScope[]): string {
  const limits = scopes.map((s) => SCOPE_LABELS[s].toLowerCase()).join(", ");
  return limits ? `${SANCTION_LABELS[kind]}: ${limits}` : SANCTION_LABELS[kind];
}

export function untilText(endsAt: string | null): string {
  return endsAt ? `Until ${formatDateTime(endsAt)}` : "No end date";
}
