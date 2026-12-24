/** Shared dispute pieces (§13.5 screens 42 and 49): every evidence kind is worded for people,
 * read only when its tab opens (from /admin for admins), with the capture note, the empty and
 * truncated cases and a retry; statements show who and which side; the decision shows the
 * released share for a partial outcome and your part. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { DisputeEvidence, EvidenceKind, EvidenceTabInfo } from "@/api/types";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";

import { EvidenceTabs, OutcomeCard, StatementsThread } from "./CaseParts";

const API = "https://testserver/api/v1";
const ID = "d1";
const AT = "2026-12-05T06:00:00Z";

const ITEMS: Record<EvidenceKind, Record<string, unknown>[]> = {
  REQUIREMENTS: [
    {
      milestone_name: "Build",
      milestone_description: "The API and screens.",
      share_bp: 4000,
      duration_days: 10,
    },
    { project_title: "Shop", project_summary: "A small shop.", share_bp: null },
  ],
  SUBMISSIONS: [
    {
      round: 2,
      decision: "CHANGES_REQUESTED",
      submitted_at: AT,
      description: "Second try.",
      comment: "Fix the cart.",
      files: [{ id: "f1", name: "build.zip" }],
    },
    { round: 1, decision: "PENDING", submitted_at: null, description: "First try." },
  ],
  REVISIONS: [{ round: 1, comment: "The cart is empty.", decided_at: AT }],
  DISCUSSION: [
    {
      author: "Nadia",
      thread: "Cart",
      created_at: AT,
      edited_at: AT,
      deleted_at: AT,
      body: "Now fixed.",
      history: [{ body: "Not fixed" }],
    },
    { author: "Rafi", body: "Thanks", created_at: AT },
  ],
  APPROVALS: [
    { round: 1, decision: "APPROVED", decided_at: AT, auto: true },
    { milestone_status: "IN_REVIEW", revision_count: 2 },
  ],
  TASK_BOARD: [
    { title: "Cart page", status: "IN_PROGRESS", assignee: "Nadia", estimate_hours: 6 },
    { title: "Checkout", status: "TODO", estimate_hours: 4 },
  ],
  CHECKINS: [
    {
      member: "Nadia",
      week_start: "2026-11-30",
      done: "Cart",
      next: "Checkout",
      blockers: "API down",
    },
    { member: "Rafi", week_start: "2026-11-30", done: "Tests", next: "More tests" },
  ],
  SPLIT: [
    {
      status: "LOCKED",
      shares: [
        { member: "Nadia", share_bp: 6000 },
        { member: "Rafi", share_bp: 4000 },
      ],
    },
    { status: "DRAFT", shares: null },
  ],
  REVIEW: [
    { reviewer: "Client", reviewee: "Nadia", overall: 2, comment: "Late.", weight: 0.5 },
    { reviewer: "Rafi", reviewee: "Nadia", overall: 5, comment: { text: "Great" } },
  ],
  GITHUB: [
    { kind: "PULL_REQUEST", id: "12", author: "nadia-dev", member: "Nadia", at: AT, state: "MERGED",
      merged_at: AT },
    { kind: "PULL_REQUEST", id: "13", author: "stranger", member: null, at: AT, state: "OPEN",
      merged_at: null },
    { kind: "PULL_REQUEST", id: "14", author: "stranger", member: null, at: AT, state: "CLOSED",
      merged_at: null },
    { kind: "COMMIT", id: "a1b2c3d4e5f6", author: null, member: null, at: AT, state: null,
      merged_at: null },
  ], // prettier-ignore
  AGREEMENT: [{ version: 2, status: "ACCEPTED", accepted_at: AT, reason: "More time" }],
  PAYMENTS: [{ milestone_name: "Build", kind: "ESCROW_FUNDED", at: AT, amount_paisa: 3_000_000 }],
};

const evidence = (kind: EvidenceKind, over: Partial<DisputeEvidence> = {}): DisputeEvidence => ({
  kind,
  as_of: AT,
  source: "OPENING",
  items: ITEMS[kind],
  note: null,
  total: ITEMS[kind].length,
  truncated: false,
  ...over,
});
const tab = (kind: EvidenceKind, total = 2): EvidenceTabInfo => ({
  kind,
  captured: true,
  total,
  truncated: false,
});
const show = (tabs: EvidenceTabInfo[], admin = false) =>
  renderRoutes(
    [{ path: "/", element: <EvidenceTabs disputeId={ID} tabs={tabs} admin={admin} /> }],
    "/",
  );

describe("evidence tabs", () => {
  it("words every kind for people and reads each one only when its tab opens", async () => {
    const user = userEvent.setup();
    const asked: string[] = [];
    server.use(
      http.get(`${API}/disputes/${ID}/evidence/:kind`, ({ params }) => {
        const kind = params.kind as EvidenceKind;
        asked.push(kind);
        return HttpResponse.json(evidence(kind));
      }),
    );
    const kinds = Object.keys(ITEMS) as EvidenceKind[];
    show(kinds.map((k) => tab(k, k === "REVISIONS" ? 0 : 2)));
    expect(await screen.findByText("Build")).toBeInTheDocument();
    expect(asked).toEqual(["REQUIREMENTS"]);
    expect(screen.getByText(/Share of the budget: 40 %; planned 10 days\./)).toBeInTheDocument();
    expect(screen.getByText("Shop")).toBeInTheDocument();
    expect(screen.getByText(/Captured .*, when the dispute opened/)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Revisions" })).toBeInTheDocument(); // no count at 0

    const open = async (name: RegExp) => {
      await user.click(screen.getByRole("tab", { name }));
      return screen.findByRole("tabpanel");
    };
    let panel = await open(/^Submissions and files/);
    expect(await within(panel).findByText("Round 2: changes requested")).toBeInTheDocument();
    expect(within(panel).getByText(/Comment: Fix the cart\./)).toBeInTheDocument();
    expect(within(panel).getByText("build.zip")).toBeInTheDocument();
    expect(within(panel).getByText("Round 1: pending")).toBeInTheDocument();

    panel = await open(/^Revisions/);
    expect(await within(panel).findByText("Round 1: changes asked")).toBeInTheDocument();

    panel = await open(/^Comments and discussion/);
    expect(await within(panel).findByText("Nadia in “Cart”")).toBeInTheDocument();
    expect(within(panel).getByText(/, edited, deleted$/)).toBeInTheDocument();
    expect(within(panel).getByText(/Earlier versions: “Not fixed”/)).toBeInTheDocument();
    expect(within(panel).getByText("Rafi")).toBeInTheDocument();

    panel = await open(/^Approval history/);
    expect(await within(panel).findByText("Round 1: approved (automatic)")).toBeInTheDocument();
    expect(within(panel).getByText("Milestone now in review")).toBeInTheDocument();
    expect(within(panel).getByText("Revisions so far: 2")).toBeInTheDocument();

    panel = await open(/^Task board/);
    expect(await within(panel).findByText("in progress, Nadia, 6 h")).toBeInTheDocument();
    expect(within(panel).getByText("todo, 4 h")).toBeInTheDocument();

    panel = await open(/^Check-ins/);
    expect(await within(panel).findByText(/Blockers: API down/)).toBeInTheDocument();
    expect(within(panel).getByText("Rafi, week of 2026-11-30")).toBeInTheDocument();

    panel = await open(/^Split/);
    expect(await within(panel).findByText("Nadia 60 %, Rafi 40 %")).toBeInTheDocument();
    expect(within(panel).getByText("Split: draft")).toBeInTheDocument();

    panel = await open(/^Review/);
    expect(await within(panel).findByText("Client about Nadia: 2 of 5")).toBeInTheDocument();
    expect(within(panel).getByText(/Weight 0\.5/)).toBeInTheDocument();
    expect(within(panel).getByText('{"text":"Great"}')).toBeInTheDocument();

    panel = await open(/^GitHub/);
    expect(await within(panel).findByText("Pull request #12")).toBeInTheDocument();
    const rows = within(panel)
      .getAllByRole("listitem")
      .map((row) => row.textContent);
    expect(rows[0]).toMatch(/Nadia \(@nadia-dev\), merged /);
    expect(rows[1]).toMatch(/@stranger, open$/);
    expect(rows[2]).toMatch(/@stranger, closed without merging$/);
    expect(rows[3]).toMatch(/^Commit a1b2c3d.*Someone without a GitHub account$/);

    panel = await open(/^Agreement/);
    expect(await within(panel).findByText("Version 2: accepted")).toBeInTheDocument();
    expect(within(panel).getByText("Changed because: More time")).toBeInTheDocument();

    panel = await open(/^Payments/);
    expect(await within(panel).findByText("Build: escrow funded")).toBeInTheDocument();
    expect(within(panel).getByText(/^৳30,000/)).toBeInTheDocument();
    expect(new Set(asked).size).toBe(kinds.length);
  });

  it("says what the capture was, when it is empty or cut short, and reads from /admin for admins", async () => {
    const user = userEvent.setup();
    let mode: "migration" | "empty" | "note" | "long" | "broken" = "migration";
    server.use(
      http.get(`${API}/admin/disputes/${ID}/evidence/:kind`, () => {
        if (mode === "broken") {
          return HttpResponse.json(
            { error: { code: "INTERNAL_ERROR", message: "x", request_id: "req_e" } },
            { status: 500 },
          );
        }
        if (mode === "migration")
          return HttpResponse.json(evidence("REVISIONS", { source: "MIGRATION" }));
        if (mode === "empty")
          return HttpResponse.json(evidence("TASK_BOARD", { items: [], as_of: null, total: 0 }));
        if (mode === "note")
          return HttpResponse.json(
            evidence("CHECKINS", { items: [], note: "Check-ins weren’t kept then." }),
          );
        return HttpResponse.json(evidence("SPLIT", { total: 40, truncated: true }));
      }),
    );
    show([tab("REVISIONS"), tab("TASK_BOARD"), tab("CHECKINS"), tab("SPLIT"), tab("REVIEW")], true);
    expect(
      await screen.findByText(/Captured when disputes were added to DevSync/),
    ).toBeInTheDocument();
    mode = "empty";
    await user.click(screen.getByRole("tab", { name: /^Task board/ }));
    expect(await screen.findByText("Nothing of this kind.")).toBeInTheDocument();
    mode = "note";
    await user.click(screen.getByRole("tab", { name: /^Check-ins/ }));
    expect(await screen.findByText("Check-ins weren’t kept then.")).toBeInTheDocument();
    mode = "long";
    await user.click(screen.getByRole("tab", { name: /^Split/ }));
    expect(await screen.findByText(/Showing 2 of 40/)).toBeInTheDocument();
    mode = "broken";
    await user.click(screen.getByRole("tab", { name: /^Review/ }));
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("shows nothing when there is no evidence", () => {
    const { container } = show([]);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("statements and the decision", () => {
  const show2 = (el: React.ReactElement) => renderRoutes([{ path: "/", element: el }], "/");

  it("lists statements with who, which side and attached files, or says there are none", () => {
    const { unmount } = show2(
      <StatementsThread
        empty="Statements arrive here."
        statements={[
          {
            id: "1",
            author: "Nadia",
            side: "OPENER",
            mine: true,
            body: "It was late.",
            created_at: AT,
            file_ids: ["a"],
          },
          {
            id: "2",
            author: "Rafi",
            side: "RESPONDENT",
            body: "It wasn’t.",
            created_at: AT,
            file_ids: ["a", "b"],
          },
          { id: "3", author: "Mita", side: null, body: "Noted.", created_at: AT, file_ids: null },
        ]}
      />,
    );
    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.getByText("Opened the dispute")).toBeInTheDocument();
    expect(screen.getByText("Other side")).toBeInTheDocument();
    expect(screen.getByText("1 file attached")).toBeInTheDocument();
    expect(screen.getByText("2 files attached")).toBeInTheDocument();
    expect(screen.getByText("Mita")).toBeInTheDocument();
    unmount();
    show2(<StatementsThread empty="Statements arrive here." statements={[]} />);
    expect(screen.getByText("No statements yet")).toBeInTheDocument();
    expect(screen.getByText("Statements arrive here.")).toBeInTheDocument();
  });

  it("shows the released share only for a partial decision, and your part when there is one", () => {
    const { unmount } = show2(
      <OutcomeCard
        outcome={{ kind: "PARTIAL", release_bp: 6000, reason: "Half done.", decided_at: AT }}
        yourAmount={500000}
      />,
    );
    expect(screen.getByText("Decided: Release part, refund the rest")).toBeInTheDocument();
    expect(screen.getByText(/60 % released\. Your part: ৳5,000\. Decided/)).toBeInTheDocument();
    unmount();
    show2(
      <OutcomeCard
        outcome={{ kind: "REFUND", release_bp: 0, reason: "Not done.", decided_at: AT }}
      />,
    );
    expect(screen.getByText("Decided: Refund the client")).toBeInTheDocument();
    expect(screen.queryByText(/released/)).toBeNull();
    expect(screen.queryByText(/Your part/)).toBeNull();
  });
});
