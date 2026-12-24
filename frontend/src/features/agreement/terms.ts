/** The words and limits of an agreement (§25.5.1), mirroring backend/app/schemas/agreements.py;
 * the server decides. */
import type { AgreementTerms, Project } from "@/api/types";
import { formatDays } from "@/lib/format";
import { textLength } from "@/lib/text";

export const TERM_KEYS = [
  "client_provides",
  "response_hours",
  "review_days",
  "funding_days",
  "notice_days",
  "ip_ownership",
  "source_code_included",
  "portfolio_use",
  "confidentiality",
  "return_or_delete_on_end",
  "confidentiality_notes",
  "extra_terms",
] as const;
export type ProjectTerms = Pick<Project, (typeof TERM_KEYS)[number]>;

/** What a new project starts with, until the draft answers with the platform's own defaults. */
export const DEFAULT_TERMS: ProjectTerms = {
  client_provides: "",
  response_hours: 48,
  review_days: 5,
  funding_days: 3,
  notice_days: 2,
  ip_ownership: "CLIENT_ON_FULL_PAYMENT",
  source_code_included: true,
  portfolio_use: "ALLOWED",
  confidentiality: "STANDARD",
  return_or_delete_on_end: true,
  confidentiality_notes: "",
  extra_terms: "",
};

export function termsOf(source: Project | AgreementTerms): ProjectTerms {
  return Object.fromEntries(TERM_KEYS.map((k) => [k, source[k]])) as unknown as ProjectTerms;
}

export const IP_LABEL: Record<ProjectTerms["ip_ownership"], string> = {
  CLIENT_ON_FULL_PAYMENT: "The client owns each milestone’s work once it is paid",
  CLIENT_LICENCE_DEVELOPER_OWNS:
    "The developers own it; the client gets an exclusive licence once it is paid",
};
export const PORTFOLIO_LABEL: Record<ProjectTerms["portfolio_use"], string> = {
  ALLOWED: "The team may show it in a portfolio",
  ALLOWED_AFTER_PUBLIC_LAUNCH: "The team may show it after the public launch",
  NOT_ALLOWED: "The team may not show it in a portfolio",
};
export const CONFIDENTIALITY_LABEL: Record<ProjectTerms["confidentiality"], string> = {
  STANDARD: "Standard: project information isn’t shared outside the project",
  STRICT: "Strict: also not that the project exists",
};
export const optionsOf = (labels: Record<string, string>) =>
  Object.entries(labels).map(([value, label]) => ({ value, label }));

const days = (from: number, to: number) =>
  Array.from({ length: to - from + 1 }, (_, i) => ({
    value: String(from + i),
    label: formatDays(from + i),
  }));
export const REVIEW_OPTIONS = days(2, 7);
export const FUNDING_OPTIONS = days(1, 7);
export const NOTICE_OPTIONS = days(0, 7);
export const RESPONSE_OPTIONS = [24, 48, 72].map((h) => ({
  value: String(h),
  label: `${String(h)} hours`,
}));
export const REVISION_OPTIONS = [0, 1, 2, 3, 4, 5].map((n) => ({
  value: String(n),
  label: n === 0 ? "None" : String(n),
}));

export const MIN_SCOPE = 50;
export const MAX_ITEMS = 10;
export type ItemKind = "deliverables" | "acceptance_criteria";
export const ITEM_RULES: Record<
  ItemKind,
  { label: string; one: string; min: number; max: number; add: string; example: string }
> = {
  deliverables: {
    label: "Deliverables",
    one: "Deliverable",
    min: 5,
    max: 200,
    add: "Add deliverable",
    example: "e.g. Checkout page with card payment",
  },
  acceptance_criteria: {
    label: "Acceptance criteria",
    one: "Criterion",
    min: 10,
    max: 300,
    add: "Add criterion",
    example: "e.g. A test card payment completes and the order appears in the list",
  },
};

export function itemProblem(kind: ItemKind, text: string): string | undefined {
  const { min, max } = ITEM_RULES[kind];
  const n = textLength(text.trim());
  if (n < min) return `Use at least ${String(min)} characters.`;
  if (n > max) return `Use at most ${String(max)} characters.`;
  return undefined;
}

export const listOk = (kind: ItemKind, texts: string[]): boolean =>
  texts.length >= 1 && texts.length <= MAX_ITEMS && texts.every((t) => !itemProblem(kind, t));

export function statusWords(a: { status: string; legacy: boolean; waiting_for?: unknown[] }): {
  label: string;
  tone: "success" | "warning" | "neutral";
} {
  if (a.legacy) return { label: "Created automatically", tone: "neutral" };
  if (a.status === "ACCEPTED") return { label: "Accepted by everyone", tone: "success" };
  if (a.status === "SUPERSEDED") return { label: "Replaced by a newer version", tone: "neutral" };
  return { label: "Waiting for acceptance", tone: "warning" };
}
