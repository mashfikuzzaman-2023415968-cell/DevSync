/** The dispute rules on screen repeat the server's (§25.6.1): who opens what against whom, which
 * milestone, what may be asked; and the words repeat the label files'. The Python files are
 * read here, so a change on one side alone fails. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { TeamView } from "@/api/types";
import { milestoneMoney } from "@/test/money";
import { workspaceContext } from "@/features/workspace/context";
import * as labels from "./labels";
import { newDraft, toOutcome, type OutcomeCase } from "./OutcomeFields";
import { RULES, milestonesFor, openable, peopleOf, respondents, today } from "./rules";

const python = (name: string) =>
  readFileSync(resolve(process.cwd(), "../backend/app/core", name), "utf8");

const member = (id: string, name: string, status = "ACTIVE", is_lead = false) => ({
  id: `m-${id}`, developer_id: id, developer_name: name, status, is_lead,
}); // prettier-ignore
const team = (over: object) =>
  workspaceContext({
    project_id: "p", project_status: "IN_PROGRESS", client_id: "c", lead_member_id: "m-a",
    members: [
      member("a", "Arif", "ACTIVE", true), member("n", "Nusrat"), member("x", "Gone", "LEFT"),
      member("i", "Invited", "INVITED"),
    ],
    ...over,
  } as unknown as TeamView); // prettier-ignore
const client = team({ view: "client" });
const lead = team({ view: "member", my_member_id: "m-a" });
const nusrat = team({ view: "member", my_member_id: "m-n" });

describe("who opens what against whom", () => {
  it("knows everyone’s place in the project", () => {
    expect(peopleOf(client).people.map((p) => p.role)).toEqual(["LEAD", "MEMBER", "PAST_MEMBER"]);
    expect(peopleOf(lead)).toMatchObject({ role: "LEAD", people: [{ id: "c", role: "CLIENT" }, { id: "n" }, { id: "x" }] }); // prettier-ignore
    expect(peopleOf(nusrat).role).toBe("MEMBER");
    expect(peopleOf(team({ view: "member", my_member_id: "m-x" })).role).toBeNull();
  });

  it("offers each side only its categories, in the project’s state", () => {
    const at = (ws: typeof client, status: string) => {
      const { role, people } = peopleOf(ws);
      return openable(status, role, people);
    };
    expect(at(client, "IN_PROGRESS")).toContain("MILESTONE_QUALITY");
    expect(at(client, "IN_PROGRESS")).not.toContain("PAYMENT");
    expect(at(lead, "IN_PROGRESS")).toContain("PAYMENT");
    expect(at(nusrat, "IN_PROGRESS")).not.toContain("SCOPE");
    expect(at(client, "COMPLETED")).toEqual(["INTELLECTUAL_PROPERTY", "CONFIDENTIALITY", "MISCONDUCT"]); // prettier-ignore
    expect(at(client, "TEAM_PENDING")).toEqual([]);
    expect(openable("IN_PROGRESS", null, [])).toEqual([]);
    const { people } = peopleOf(client);
    expect(respondents("MEMBER_LEFT", "CLIENT", people).map((p) => p.name)).toEqual(["Gone"]);
    expect(respondents("PAYMENT", "CLIENT", people)).toEqual([]);
  });

  it("lists the milestones a category can be about", () => {
    const all = [
      milestoneMoney({ milestone_id: "1", status: "SUBMITTED" }),
      milestoneMoney({ milestone_id: "2", status: "CHANGES_REQUESTED" }),
      milestoneMoney({ milestone_id: "3", status: "PLANNED", waiting_for_funding: true }),
      milestoneMoney({ milestone_id: "4", status: "PAID" }),
    ];
    const ids = (c: Parameters<typeof milestonesFor>[0]) =>
      milestonesFor(c, all).map((m) => m.milestone_id);
    expect(ids("MILESTONE_QUALITY")).toEqual(["1"]);
    expect(ids("PAYMENT")).toEqual(["1", "2", "3"]);
    expect(ids("DEADLINE")).toEqual(["1", "3"]);
  });

  it("uses Bangladesh’s day", () => {
    expect(today(new Date("2026-12-20T18:30:00Z"))).toBe("2026-12-21");
  });
});

describe("the same words as the server", () => {
  const disputes = python("dispute_labels.py");
  const fairWork = python("fair_work_labels.py");
  const table = (source: string, name: string) => {
    const start = source.indexOf(`\n${name}: `);
    expect(start, name).toBeGreaterThan(-1);
    const body = source.slice(start, source.indexOf("\n}", start));
    return [...body.matchAll(/(?:\.|")([A-Z_]+)"?:\s*"([^"]+)"/g)].map(
      (m) => [m[1] ?? "", m[2] ?? ""] as const,
    );
  };
  it.each([
    ["STATEMENT_LABELS", disputes, labels.statementLabel],
    ["OFFER_LABELS", fairWork, labels.offerLabel],
    ["FINDING_LABELS", fairWork, labels.findingLabel],
    ["APPEAL_PART_LABELS", fairWork, labels.appealPartLabel],
    ["APPEAL_RESULT_LABELS", fairWork, labels.appealResultLabel],
    ["APPEAL_STATUS_LABELS", fairWork, labels.appealStatusLabel],
    ["EVIDENCE_LABELS", disputes, labels.evidenceLabel],
    ["STATUS_LABELS", disputes, labels.disputeStatusLabel],
    ["CATEGORY_LABELS", disputes, labels.disputeCategoryLabel],
    ["OUTCOME_LABELS", disputes, labels.outcomeLabel],
  ])("%s", (name, source, fn) => {
    const rows = table(source, name);
    expect(rows.length).toBeGreaterThan(2);
    for (const [value, words] of rows) expect((fn as (v: string) => string)(value)).toBe(words);
  });

  it("words the wishes no outcome covers", () => {
    const rows = table(disputes, "WISH_LABELS");
    expect(rows).toHaveLength(3);
    for (const [value, words] of rows) expect(labels.wishLabel(value)).toBe(words);
  });

  it("gives the same legal boundary", () => {
    const text = python("legal_text.py").replace(/"\s*\n\s*"/g, "");
    expect(text).toContain(labels.LEGAL_BOUNDARY);
  });

  it("knows the server’s categories", () => {
    const rules = python("dispute_cases.py");
    for (const c of Object.keys(RULES)) expect(rules).toContain(c);
  });
});

describe("one result with its details", () => {
  const c: OutcomeCase = {
    outcomes: ["PARTIAL", "EXTENSION", "FUND_BY", "REQUEST_REVISION", "NEW_SPLIT", "TERMINATION"],
    amount: 100, hasMilestone: false, splitWithRelease: true,
    members: [{ member_id: "m", name: "Arif", proposed_share_bp: null }],
    milestones: [{ id: "a", name: "API" }], criteria: [{ id: "c1", text: "Totals" }],
  }; // prettier-ignore

  it("sends only the fields of the chosen result", () => {
    const d = { ...newDraft("PARTIAL"), days: "4", due: "2026-12-30" };
    expect(toOutcome(d, c)).toEqual({ kind: "PARTIAL", release_bp: 5000 });
    expect(toOutcome({ ...d, shares: { m: 10_000 } }, c)).toEqual({ kind: "PARTIAL", release_bp: 5000, shares: [{ member_id: "m", share_bp: 10_000 }] }); // prettier-ignore
    expect(toOutcome({ ...d, kind: "TERMINATION" }, c)).toEqual({ kind: "TERMINATION", release_bp: 5000 }); // prettier-ignore
    expect(toOutcome({ ...d, kind: "TERMINATION" }, { ...c, outcomes: ["TERMINATION"] })).toEqual({ kind: "TERMINATION" }); // prettier-ignore
    expect(toOutcome({ ...d, kind: "FUND_BY" }, c)).toEqual({ kind: "FUND_BY", due_date: "2026-12-30" }); // prettier-ignore
  });

  it("is incomplete until its details are right", () => {
    const at = (over: object) => toOutcome({ ...newDraft("EXTENSION"), ...over }, c);
    expect(at({})).toBeNull();
    for (const days of ["0", "61", "1.5", "-3", "x"])
      expect(at({ days, milestone: "a" })).toBeNull();
    expect(at({ days: "60" })).toBeNull(); // which milestone?
    expect(at({ days: "60", milestone: "a" })).toEqual({ kind: "EXTENSION", extra_days: 60, milestone_id: "a" }); // prettier-ignore
    expect(at({ kind: "NEW_SPLIT" })).toBeNull();
    expect(at({ kind: "FUND_BY" })).toBeNull();
    expect(at({ kind: "REQUEST_REVISION" })).toEqual({ kind: "REQUEST_REVISION" });
    expect(at({ kind: "REQUEST_REVISION", unmet: { c1: "x".repeat(19) } })).toBeNull();
    expect(at({ kind: "REQUEST_REVISION", unmet: { c1: "x".repeat(20) } })).toEqual({
      kind: "REQUEST_REVISION",
      unmet_criteria: [{ criterion_id: "c1", explanation: "x".repeat(20) }],
    });
  });
});
