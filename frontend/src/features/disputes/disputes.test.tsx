/** Disputes on screen (§13.5 screens 27, 42, 49; D266–D269, D284, D291, D300): one label per
 * value; the workspace shows the Disputes tab when a project has one or the work is on; the
 * party view (claim, statements, add one, withdraw) and the observer view; the admin queue
 * (four states) and the decision (only the allowed outcomes, the partial amounts, a preview
 * before deciding, step-up, a stale preview asks for a new one). */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { AdminDisputeDetail, DisputeView } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { DisputeCasePage, DisputeQueue } from "@/features/admin/disputes/AdminDisputes";
import { visibleTabs } from "@/features/workspace/context";
import { NO_APPEALS, OVERVIEW } from "@/test/disputes";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import DisputePage from "./DisputePage";
import {
  disputeCategoryLabel,
  disputeStatusLabel,
  evidenceLabel,
  outcomeLabel,
  sideLabel,
} from "./labels";

const API = "https://testserver/api/v1";
const ID = "3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "r" } }, { status });

describe("dispute labels (D284)", () => {
  it("words every value, as the server's dispute_labels.py does", () => {
    expect(disputeStatusLabel("EVIDENCE")).toBe("Formal case");
    expect(disputeStatusLabel("UNDER_REVIEW")).toBe("Under investigation");
    expect(disputeCategoryLabel("MEMBER_LEFT")).toBe("A member left");
    expect(outcomeLabel("REQUEST_REVISION")).toBe("Revision requested by an admin");
    expect(outcomeLabel("PARTIAL")).toBe("Release part, refund the rest");
    expect(evidenceLabel("GITHUB")).toBe("GitHub");
    expect(sideLabel("SUBJECT")).toBe("The dispute is about them");
    const statuses = ["OPEN", "EVIDENCE", "UNDER_REVIEW", "RESOLVED", "WITHDRAWN"] as const;
    expect(new Set(statuses.map(disputeStatusLabel)).size).toBe(statuses.length);
  });
});

describe("the workspace's Disputes tab (D300)", () => {
  const has = (status: string, disputes = 0) =>
    visibleTabs(status, { disputes }).some((t) => t.path === "disputes");
  it("shows while the work is on, or when the project has any dispute", () => {
    expect(has("IN_PROGRESS")).toBe(true);
    expect(has("ON_HOLD")).toBe(true);
    // Conduct and ownership disputes stay open to a finished project for 180 days (§25.6.1).
    expect(has("REVIEW_WINDOW")).toBe(true);
    expect(has("CANCELLED")).toBe(true);
    expect(has("BIDDING")).toBe(false);
    expect(has("COMPLETED", 1)).toBe(true);
    expect(has("TEAM_PENDING")).toBe(false);
  });
});

const view = (over: Partial<DisputeView> = {}): DisputeView => ({
  view: "PARTY",
  id: ID,
  project_id: "p",
  project_title: "Inventory dashboard",
  milestone_id: "m",
  milestone_name: "Inventory API",
  review_id: null,
  category: "MILESTONE_QUALITY",
  status: "EVIDENCE",
  origin: "PARTY",
  side: "OPENER",
  opener: "Rahim Uddin",
  respondent: "Arif Hossain",
  subject: null,
  claim: "The stock screens don’t match the agreed designs.",
  requested_outcome: "A partial refund",
  evidence_deadline: "2026-12-07T06:00:00Z",
  statements: [
    {
      id: "s1",
      author: "Arif Hossain",
      side: "RESPONDENT",
      mine: false,
      kind: "STATEMENT",
      body: "Every screen follows the approved designs.",
      file_ids: [],
      created_at: "2026-12-04T07:00:00Z",
    },
  ],
  statements_left: 20,
  evidence: [{ kind: "SUBMISSIONS", captured: true, total: 1, truncated: false }],
  outcome: null,
  your_amount_paisa: null,
  blocks_project: false,
  can_post_statement: true,
  can_withdraw: true,
  process: null, // opened before Phase 14
  created_at: "2026-12-04T06:00:00Z",
  server_time: "2026-12-04T08:00:00Z",
  ...over,
});

function showParty(v: DisputeView | null, status = 200) {
  server.use(
    csrf(),
    http.get(`${API}/disputes/${ID}`, () =>
      v ? HttpResponse.json(v) : refuse(status, "NOT_FOUND", "Not found."),
    ),
    http.get(`${API}/disputes/${ID}/evidence/SUBMISSIONS`, () =>
      HttpResponse.json({
        kind: "SUBMISSIONS",
        as_of: "2026-12-04T06:00:00Z",
        source: "OPENING",
        total: 1,
        truncated: false,
        note: null,
        items: [{ round: 1, decision: "DISPUTED", description: "Round one delivered." }],
      }),
    ),
    http.get(`${API}/projects/p/files`, () => HttpResponse.json({ items: [], next_cursor: null })),
  );
  return renderRoutes(
    [
      {
        path: "/disputes/:disputeId",
        element: (
          <>
            <DisputePage />
            <Toaster />
          </>
        ),
      },
    ],
    `/disputes/${ID}`,
  );
}

describe("DisputePage", () => {
  it("shows a party the claim, the statements, the evidence and adds a statement", async () => {
    const user = userEvent.setup();
    let sent: unknown = null;
    server.use(
      http.post(`${API}/disputes/${ID}/statements`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(
          { id: "s2", author: "Rahim Uddin", side: "OPENER", mine: true, body: "x",
            file_ids: [], created_at: "2026-12-04T09:00:00Z" },
          { status: 201 },
        ); // prettier-ignore
      }),
    );
    showParty(view());
    expect(
      await screen.findByRole("heading", { name: "Deliverable: Inventory API" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/don’t match the agreed designs/)).toBeInTheDocument();
    expect(screen.getByText("Every screen follows the approved designs.")).toBeInTheDocument();
    expect(await screen.findByText("Round one delivered.")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: /Your statement/ }), "My side of it.");
    await user.click(screen.getByRole("button", { name: "Add statement" }));
    await waitFor(() => {
      expect(sent).toEqual({ body: "My side of it.", file_ids: [] });
    });
    expect(screen.getByRole("button", { name: "Withdraw dispute" })).toBeInTheDocument();
  });

  it("shows an observer the state and the decision only", async () => {
    showParty(
      view({
        view: "OBSERVER", side: null, claim: null, requested_outcome: null, statements: [],
        evidence: [], can_post_statement: false, can_withdraw: false, status: "RESOLVED",
        outcome: { kind: "PARTIAL", release_bp: 6000, reason: "Two screens were missing their filters.",
                   decided_at: "2026-12-08T06:00:00Z", waiting: false },
      }),
    ); // prettier-ignore
    expect(await screen.findByText("Decided: Release part, refund the rest")).toBeInTheDocument();
    expect(screen.getByText("Two screens were missing their filters.")).toBeInTheDocument();
    expect(screen.getByText(/Only the people in this dispute see its details/)).toBeInTheDocument();
    expect(screen.queryByText("The claim")).toBeNull();
    expect(screen.queryByRole("button", { name: "Withdraw dispute" })).toBeNull();
  });

  it("says a dispute isn't available to someone outside it", async () => {
    showParty(null, 404);
    expect(await screen.findByText("This dispute isn’t available")).toBeInTheDocument();
  });
});

const caseView = (over: Partial<AdminDisputeDetail> = {}): AdminDisputeDetail => ({
  id: ID,
  project_id: "p",
  project_title: "Inventory dashboard",
  project_status: "IN_PROGRESS",
  milestone_id: "m",
  milestone_name: "Inventory API",
  milestone_status: "DISPUTED",
  review_id: null,
  category: "MILESTONE_QUALITY",
  status: "UNDER_REVIEW",
  origin: "PARTY",
  opener: "Rahim Uddin",
  respondent: "Arif Hossain",
  subject: null,
  claim: "The stock screens don’t match the agreed designs.",
  requested_outcome: "A partial refund",
  amount_paisa: 2_280_000,
  escrow_status: "FROZEN",
  evidence_deadline: "2026-12-07T06:00:00Z",
  statements: [],
  evidence: [],
  allowed_outcomes: ["RELEASE_FULL", "PARTIAL", "REFUND", "REQUEST_REVISION"],
  split_members: [],
  new_split_note: null,
  outcome: null,
  can_decide: true,
  cannot_decide_reason: null,
  process: null,
  created_at: "2026-12-04T06:00:00Z",
  server_time: "2026-12-08T06:00:00Z",
  ...over,
});

const PREVIEW = {
  outcome: "PARTIAL",
  postings: [
    { account: "ESCROW", user_id: null, name: "Inventory API", amount_paisa: -2_280_000 },
    { account: "MEMBER", user_id: "a", name: "Arif Hossain", amount_paisa: 1_140_000 },
    { account: "CLIENT", user_id: "c", name: "Rahim Uddin", amount_paisa: 1_140_000 },
  ],
  changes: [{ entity: "MILESTONE", before: "DISPUTED", after: "PAID" }],
  released_paisa: 1_140_000,
  refund_paisa: 1_140_000,
  preview_hash: "a".repeat(64),
};

function showCase(c: AdminDisputeDetail) {
  server.use(
    csrf(),
    http.get(`${API}/admin/disputes/${ID}`, () => HttpResponse.json(c)),
  );
  return renderRoutes(
    [
      {
        path: "/admin/disputes/:disputeId",
        element: (
          <>
            <DisputeCasePage />
            <Toaster />
          </>
        ),
      },
    ],
    `/admin/disputes/${ID}`,
  );
}

const REASON = "Two of the agreed screens were missing their filters.";

describe("DisputeCasePage", () => {
  it("previews a partial decision, then decides with step-up and the preview's hash", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const keys: (string | null)[] = [];
    let attempts = 0;
    server.use(
      http.post(`${API}/admin/disputes/${ID}/preview`, () => HttpResponse.json(PREVIEW)),
      http.post(`${API}/admin/disputes/${ID}/resolve`, async ({ request }) => {
        attempts += 1;
        bodies.push(await request.json());
        keys.push(request.headers.get("Idempotency-Key"));
        return attempts === 1
          ? refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code.")
          : HttpResponse.json(caseView({ status: "RESOLVED", can_decide: false }));
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
    );
    showCase(caseView());
    const outcomes = await screen.findByRole("radiogroup");
    expect(within(outcomes).getAllByRole("radio")).toHaveLength(4);
    await user.click(screen.getByText("Release part, refund the rest"));
    expect(screen.getByText(/to the team, .* back to the client/)).toBeInTheDocument();
    const decide = screen.getByRole("button", { name: "Decide" });
    expect(decide).toBeDisabled(); // a reason and a preview first
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getByRole("button", { name: "Preview the effect" }));
    expect(await screen.findByText("Escrow of “Inventory API”")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Decide" }));
    const confirm = await screen.findByRole("button", { name: "Confirm and decide" });
    await user.keyboard("123456");
    await user.click(confirm);
    await waitFor(() => {
      expect(attempts).toBe(2);
    });
    expect(keys[0]).toBe(keys[1]); // the retry is the same intent
    expect(bodies[1]).toMatchObject({
      outcome: "PARTIAL",
      release_bp: 5000,
      reason: REASON,
      preview_hash: PREVIEW.preview_hash,
    });
  });

  it("asks for a new preview when the case changed", async () => {
    const user = userEvent.setup();
    server.use(
      http.post(`${API}/admin/disputes/${ID}/preview`, () => HttpResponse.json(PREVIEW)),
      http.post(`${API}/admin/disputes/${ID}/resolve`, () =>
        refuse(409, "PREVIEW_STALE", "The case changed since the preview."),
      ),
    );
    showCase(caseView({ allowed_outcomes: ["REFUND"] }));
    await user.type(await screen.findByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getByRole("button", { name: "Preview the effect" }));
    await screen.findByText("Escrow of “Inventory API”");
    await user.click(screen.getByRole("button", { name: "Decide" }));
    expect(await screen.findByText(/Preview it again before confirming/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Decide" })).toBeDisabled();
  });

  it("explains why an admin can't decide their own case", async () => {
    showCase(
      caseView({
        can_decide: false,
        cannot_decide_reason: "You are part of this dispute, so another admin decides it.",
      }),
    );
    expect(await screen.findByText(/another admin decides it/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Decide" })).toBeNull();
  });
});

describe("DisputeQueue", () => {
  const show = () => {
    server.use(
      http.get(`${API}/admin/disputes/overview`, () => HttpResponse.json(OVERVIEW)),
      http.get(`${API}/admin/appeals`, () => HttpResponse.json(NO_APPEALS)),
    );
    return renderRoutes(
      [{ path: "/admin/disputes", element: <DisputeQueue /> }],
      "/admin/disputes",
    );
  };

  it("lists cases with links to each, and says when there are none", async () => {
    server.use(
      csrf(),
      http.get(`${API}/admin/disputes`, () =>
        HttpResponse.json({
          items: [
            { id: ID, project_id: "p", project_title: "Inventory dashboard",
              milestone_name: "Inventory API", category: "PAYMENT_SPLIT", status: "UNDER_REVIEW",
              origin: "PARTY", opener: "Imran Kabir", amount_paisa: 2_280_000,
              evidence_deadline: null, created_at: "2026-12-04T06:00:00Z" },
          ],
          total: 1,
          next_cursor: null,
        }),
      ),
    ); // prettier-ignore
    show();
    const links = await screen.findAllByRole("link", {
      name: "Open the payment split dispute on Inventory dashboard",
    });
    expect(links[0]).toHaveAttribute("href", `/admin/disputes/${ID}`);
    expect(screen.getByText("1 dispute")).toBeInTheDocument();
  });

  it("shows the empty and error states", async () => {
    server.use(
      csrf(),
      http.get(`${API}/admin/disputes`, () =>
        HttpResponse.json({ items: [], total: 0, next_cursor: null }),
      ),
    );
    show();
    expect(await screen.findByText("No disputes")).toBeInTheDocument();
  });

  it("offers a retry when the queue doesn't load", async () => {
    server.use(
      csrf(),
      http.get(`${API}/admin/disputes`, () => refuse(500, "INTERNAL", "Something went wrong.")),
    );
    show();
    expect(await screen.findByRole("button", { name: /Try again/ })).toBeInTheDocument();
  });
});
