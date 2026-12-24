/**
 * Who may open which dispute against whom, and what they may ask for (§25.6.1). It repeats
 * `backend/app/core/dispute_cases.py` so the form offers only what the server accepts; the server
 * checks it again. A review dispute opens from the review, a split one from the Payments tab.
 */
import type { DisputeCategory, MilestoneMoney } from "@/api/types";
import type { WorkspaceContext } from "@/features/workspace/context";

export type Role = "CLIENT" | "LEAD" | "MEMBER" | "PAST_MEMBER";
export interface Person {
  id: string;
  name: string;
  role: Role;
}
export type OpenableCategory = Exclude<DisputeCategory, "UNFAIR_REVIEW" | "PAYMENT_SPLIT">;

interface Rule {
  against: Partial<Record<Role, readonly Role[]>>;
  /** Project states besides IN_PROGRESS. */
  also?: readonly string[];
  milestone?: "required" | "optional";
  /** The milestone's payment waits while the case is open. */
  holds?: true;
  /** The two sides first try to settle it. */
  direct: boolean;
  asks: readonly string[];
  hint: string;
}

const PEOPLE: readonly Role[] = ["CLIENT", "LEAD", "MEMBER"];
const ANYONE: Rule["against"] = { CLIENT: PEOPLE, LEAD: PEOPLE, MEMBER: PEOPLE };
const PAUSED = ["ON_HOLD"];
const ENDED = ["ON_HOLD", "REVIEW_WINDOW", "COMPLETED", "CANCELLED"];
const CONDUCT = ["DIRECTIONS", "MEASURE"];

export const RULES: Record<OpenableCategory, Rule> = {
  MILESTONE_QUALITY: {
    against: { CLIENT: ["LEAD"] },
    milestone: "required",
    holds: true,
    direct: true,
    asks: ["REQUEST_REVISION", "PARTIAL", "REFUND", "TERMINATION"],
    hint: "Submitted work doesn’t match the agreement.",
  },
  PAYMENT: {
    against: { LEAD: ["CLIENT"] },
    milestone: "required",
    holds: true,
    direct: true,
    asks: ["RELEASE_FULL", "PARTIAL", "FUND_BY", "TERMINATION"],
    hint: "An unfair change request, a review that is late, or a milestone waiting for its funding. Automatic approval pauses while the case is open.",
  },
  MEMBER_LEFT: {
    against: { CLIENT: ["PAST_MEMBER"], LEAD: ["PAST_MEMBER"] },
    milestone: "optional",
    holds: true,
    direct: false,
    asks: ["RELEASE_FULL", "PARTIAL", "REFUND", "NEW_SPLIT"],
    hint: "What happens to their part and their share. The project pauses until the decision.",
  },
  SCOPE: {
    against: { LEAD: ["CLIENT"], CLIENT: ["LEAD"] },
    also: PAUSED,
    milestone: "optional",
    direct: true,
    asks: ["REVISED_SCOPE", "EXTENSION"],
    hint: "Work was asked for that the agreement doesn’t cover, or agreed work is refused.",
  },
  DEADLINE: {
    against: { CLIENT: ["LEAD"] },
    milestone: "optional",
    direct: true,
    asks: ["EXTENSION", "HANDOVER", "TERMINATION"],
    hint: "Agreed dates were missed.",
  },
  COMMUNICATION: {
    against: ANYONE,
    also: PAUSED,
    direct: true,
    asks: CONDUCT,
    hint: "Questions stay unanswered, or messages make the work harder.",
  },
  ABANDONMENT: {
    against: { LEAD: ["CLIENT", "MEMBER"], CLIENT: ["LEAD", "MEMBER"] },
    also: PAUSED,
    direct: false,
    asks: ["HANDOVER", "TERMINATION"],
    hint: "Someone took no part in the project for 7 days or more. DevSync checks this when you open it.",
  },
  INTELLECTUAL_PROPERTY: {
    against: ANYONE,
    also: ENDED,
    direct: false,
    asks: CONDUCT,
    hint: "Who owns the work, or how it was used. Open until 180 days after the project ends.",
  },
  CONFIDENTIALITY: {
    against: ANYONE,
    also: ENDED,
    direct: false,
    asks: CONDUCT,
    hint: "Confidential information was shared. Open until 180 days after the project ends.",
  },
  MISCONDUCT: {
    against: ANYONE,
    also: ENDED,
    direct: false,
    asks: CONDUCT,
    hint: "Harassment, threats, fraud or another serious breach. Open until 180 days after the project ends.",
  },
  OTHER: {
    against: { CLIENT: ["LEAD"], LEAD: ["CLIENT"], MEMBER: ["CLIENT"] },
    milestone: "optional",
    holds: true,
    direct: true,
    asks: ["RELEASE_FULL", "PARTIAL", "REFUND", "REQUEST_REVISION"],
    hint: "Anything else about the project.",
  },
};

export const OPENABLE = Object.keys(RULES) as OpenableCategory[];

/** Everyone the caller can name, with their place in the project; the caller left out. */
export function peopleOf(ws: WorkspaceContext): { role: Role | null; people: Person[] } {
  const people: Person[] = ws.team.members.flatMap((m): Person[] => {
    if (m.status === "ACTIVE" || m.status === "COMPLETED")
      return [
        {
          id: m.developer_id,
          name: m.developer_name,
          role: m.is_lead || m.id === ws.team.lead_member_id ? "LEAD" : "MEMBER",
        },
      ];
    return m.status === "LEFT" || m.status === "REMOVED"
      ? [{ id: m.developer_id, name: m.developer_name, role: "PAST_MEMBER" }]
      : [];
  });
  if (ws.isClient) return { role: "CLIENT", people };
  const me = people.find((p) => p.id === ws.myUserId);
  return {
    role: me && me.role !== "PAST_MEMBER" ? me.role : null,
    people: [
      { id: ws.team.client_id, name: "The client", role: "CLIENT" },
      ...people.filter((p) => p.id !== ws.myUserId),
    ],
  };
}

export function respondents(category: OpenableCategory, role: Role, people: Person[]): Person[] {
  const allowed = RULES[category].against[role] ?? [];
  return people.filter((p) => allowed.includes(p.role));
}

export function openable(status: string, role: Role | null, people: Person[]): OpenableCategory[] {
  if (role === null) return [];
  return OPENABLE.filter(
    (c) =>
      (status === "IN_PROGRESS" || (RULES[c].also?.includes(status) ?? false)) &&
      respondents(c, role, people).length > 0,
  );
}

export function milestonesFor(category: OpenableCategory, all: MilestoneMoney[]): MilestoneMoney[] {
  switch (category) {
    case "MILESTONE_QUALITY":
      return all.filter((m) => m.status === "SUBMITTED");
    case "PAYMENT":
      return all.filter(
        (m) =>
          m.status === "SUBMITTED" || m.status === "CHANGES_REQUESTED" || m.waiting_for_funding,
      );
    default:
      return all.filter((m) => ["PLANNED", "FUNDED", "ACTIVE", "SUBMITTED"].includes(m.status));
  }
}

/** Today in Bangladesh, as the date fields write it. */
export function today(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Dhaka" }).format(now);
}
