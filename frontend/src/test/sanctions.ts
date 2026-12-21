/** Sanctions as the API sends them, and the fields of a complete one. */
import { screen } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import type { AdminSanction, AdminUserSanctions, MySanctions, Sanction } from "@/api/types";

export const REASON_TEXT = "Repeated insulting messages to two teammates after a formal warning.";
const FACTORS = {
  severity: "Serious",
  intent: "On purpose",
  harm: "Two people left the chat",
  repeat: "Second time",
  cooperation: "Answered late",
  remediation: "None so far",
};

export const sanction = (over: Partial<Sanction> = {}): Sanction => ({
  id: "s1",
  kind: "SUSPENSION",
  scopes: [],
  status: "ACTIVE",
  protective: false,
  reason: REASON_TEXT,
  policy_sections: [{ id: "10.4", heading: "Proportionality" }],
  source: "DIRECT",
  dispute_id: null,
  starts_at: "2026-12-14T06:00:00Z",
  ends_at: "2026-12-28T06:00:00Z",
  final_at: null,
  lifted_reason: null,
  can_appeal: true,
  appeal_until: "2026-12-21T06:00:00Z",
  appeal_with_case: false,
  appeal: null,
  ...over,
});

export const mySanctions = (over: Partial<MySanctions> = {}): MySanctions => ({
  restricted: true,
  final: false,
  items: [sanction()],
  legal_boundary: "They are not courts and their decisions are not legal judgments.",
  ...over,
});

export const adminSanction = (over: Partial<AdminSanction> = {}): AdminSanction => ({
  ...sanction(),
  factors: FACTORS,
  decided_by: "Nadia Karim",
  can_lift: true,
  can_claim_appeal: false,
  can_decide_appeal: false,
  appeal_conflict: null,
  ...over,
});

export const userSanctions = (over: Partial<AdminUserSanctions> = {}): AdminUserSanctions => ({
  user_id: "u1",
  display_name: "Arif Hossain",
  senior: false,
  items: [],
  findings: [],
  policy_sections: [
    { id: "8.1", heading: "Conduct" },
    { id: "10.4", heading: "Proportionality" },
  ],
  max_days: 90,
  can_issue: true,
  can_ban: false,
  can_change_senior: false,
  cannot_reason: null,
  ...over,
});

/** Fill in every field but the kind and what it stops; returns the body's part. */
export async function fillSanction(user: UserEvent, days?: string) {
  if (days) await user.type(screen.getByRole("textbox", { name: "Length in days" }), days);
  await user.click(screen.getByRole("textbox", { name: /Reason for the sanction/ }));
  await user.paste(REASON_TEXT);
  await user.click(screen.getByRole("combobox", { name: /Policy sections it rests on/ }));
  await user.click(await screen.findByRole("option", { name: /10\.4/ }));
  const words = [
    "How serious it was",
    "Whether it was intended",
    "The harm it did",
    "Whether it happened before",
    "How they cooperated",
    "What they did to put it right",
  ];
  for (const [i, label] of words.entries()) {
    await user.click(screen.getByRole("textbox", { name: label }));
    await user.paste(Object.values(FACTORS)[i] ?? "");
  }
  return { reason: REASON_TEXT, policy_sections: ["10.4"], factors: FACTORS };
}
