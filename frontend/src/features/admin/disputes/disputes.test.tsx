/** Admin disputes (§13.5 screen 49; D268–D271, D287, D291). The queue: rows link to cases, the
 * empty and filtered-empty states, a retry. A case: who, the claim, statements and evidence; the
 * decision offers only the allowed outcomes, shows a partial's amounts, previews the postings,
 * refuses a stale preview, asks for an authenticator code when the step-up lapsed and sends the
 * preview's hash; a member-left case sets a new split; a case still collecting evidence says when
 * it closes; a decided case shows its outcome. */
import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { AdminDisputeDetail, AdminDisputeItem, DisputePreview } from "@/api/types";
import { NO_APPEALS, OVERVIEW } from "@/test/disputes";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";

import { DisputeCasePage, DisputeQueue } from "./AdminDisputes";

const API = "https://testserver/api/v1";
const AT = "2026-12-05T06:00:00Z";
const REASON = "The screens match the brief only in part; half of the work is usable.";
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "req_1" } }, { status });

const item: AdminDisputeItem = {
  id: "d1",
  project_id: "p1",
  project_title: "Shop",
  milestone_name: "Build",
  category: "MILESTONE_QUALITY",
  status: "UNDER_REVIEW",
  opener: "Client One",
  amount_paisa: 1_000_000,
  created_at: AT,
  evidence_deadline: AT,
  origin: "PARTY",
  senior_review: false,
};
const detail = (over: Partial<AdminDisputeDetail> = {}): AdminDisputeDetail => ({
  id: "d1",
  project_id: "p1",
  project_title: "Shop",
  project_status: "IN_PROGRESS",
  milestone_id: "m1",
  milestone_name: "Build",
  milestone_status: "DISPUTED",
  escrow_status: "FROZEN",
  category: "MILESTONE_QUALITY",
  status: "UNDER_REVIEW",
  origin: "PARTY",
  opener: "Client One",
  respondent: "Lead Dev",
  subject: null,
  claim: "The screens don't match the brief.",
  requested_outcome: "A refund",
  amount_paisa: 1_000_000,
  created_at: AT,
  evidence_deadline: AT,
  server_time: AT,
  can_decide: true,
  cannot_decide_reason: null,
  allowed_outcomes: ["RELEASE_FULL", "PARTIAL", "REFUND"],
  split_members: [],
  new_split_note: null,
  statements: [
    {
      id: "s1",
      author: "Client One",
      side: "OPENER",
      kind: "STATEMENT",
      body: "Half is missing.",
      created_at: AT,
      file_ids: [],
    },
  ],
  evidence: [{ kind: "REQUIREMENTS", captured: true, total: 1, truncated: false }],
  outcome: null,
  review_id: null,
  process: null, // opened before Phase 14: one evidence window, one decision (D409)
  ...over,
});
const preview: DisputePreview = {
  outcome: "PARTIAL",
  released_paisa: 500_000,
  refund_paisa: 500_000,
  preview_hash: "h1",
  postings: [
    { account: "ESCROW", name: "Build", amount_paisa: -1_000_000, user_id: null },
    { account: "CLIENT", name: "Client One", amount_paisa: 500_000, user_id: "u1" },
  ],
  changes: [{ entity: "MILESTONE", before: "DISPUTED", after: "APPROVED" }],
};

beforeEach(() => {
  server.use(
    http.get(
      `${API}/auth/csrf`,
      () => new HttpResponse(null, { headers: { "X-CSRF-Token": "t.s" } }),
    ),
    http.get(`${API}/admin/disputes/overview`, () => HttpResponse.json(OVERVIEW)),
    http.get(`${API}/admin/appeals`, () => HttpResponse.json(NO_APPEALS)),
    http.get(`${API}/admin/retention/upcoming`, () => HttpResponse.json({ years: 5, items: [] })),
  );
});

const queue = (path = "/admin/disputes") =>
  renderRoutes(
    [
      { path: "/admin/disputes", element: <DisputeQueue /> },
      { path: "/admin/disputes/:disputeId", element: <p>case page</p> },
    ],
    path,
  );
const casePage = () =>
  renderRoutes(
    [{ path: "/admin/disputes/:disputeId", element: <DisputeCasePage /> }],
    "/admin/disputes/d1",
  );

describe("the dispute queue", () => {
  it("lists cases oldest first and opens one", async () => {
    const user = userEvent.setup();
    server.use(
      http.get(`${API}/admin/disputes`, () =>
        HttpResponse.json({
          items: [
            item,
            { ...item, id: "d2", milestone_name: null, amount_paisa: null, category: "OTHER" },
          ],
          next_cursor: null,
          total: 2,
        }),
      ),
    );
    const { router } = queue();
    expect((await screen.findAllByText("Build")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("None").length).toBeGreaterThan(0); // nothing held
    await user.click(
      screen
        .getAllByRole("link", { name: /Open the deliverable dispute on Shop/ })
        .at(0) as HTMLElement,
    );
    await expect.poll(() => router.state.location.pathname).toBe("/admin/disputes/d1");
  });

  it("says when there are no cases, or none for the filters, and retries a failed load", async () => {
    const user = userEvent.setup();
    let broken = false;
    server.use(
      http.get(`${API}/admin/disputes`, () =>
        broken
          ? refuse(500, "INTERNAL_ERROR", "x")
          : HttpResponse.json({ items: [], next_cursor: null, total: 0 }),
      ),
    );
    const first = queue();
    expect(await screen.findByText("No disputes")).toBeInTheDocument();
    first.unmount();
    const second = queue("/admin/disputes?status=RESOLVED");
    expect(await screen.findByText("No disputes match these filters")).toBeInTheDocument();
    second.unmount();
    broken = true;
    queue();
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("a dispute case", () => {
  it("previews a partial release, refuses a stale preview, asks for a code and decides", async () => {
    const user = userEvent.setup();
    const resolved: unknown[] = [];
    let stale = true;
    let stepUp = true;
    let previews = 0;
    server.use(
      http.get(`${API}/admin/disputes/d1`, () => HttpResponse.json(detail())),
      http.post(`${API}/admin/disputes/d1/preview`, () => {
        previews += 1;
        return HttpResponse.json(preview);
      }),
      http.post(`${API}/admin/disputes/d1/resolve`, async ({ request }) => {
        if (stale) {
          stale = false;
          return refuse(409, "PREVIEW_STALE", "The case changed.");
        }
        if (stepUp) {
          stepUp = false;
          return refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code.");
        }
        resolved.push({ body: await request.json(), key: request.headers.get("Idempotency-Key") });
        return HttpResponse.json(detail({ status: "RESOLVED" }));
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
    );
    casePage();
    expect(await screen.findByRole("heading", { name: "Deliverable: Shop" })).toBeInTheDocument();
    expect(screen.getByText("About “Build”, ৳10,000 held.")).toBeInTheDocument();
    expect(screen.getByText("Lead Dev")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Shop" })).toHaveAttribute(
      "href",
      "/admin/projects/p1",
    );
    expect(screen.getByText("Half is missing.")).toBeInTheDocument();

    const outcome = screen.getByRole("group", { name: "Outcome" });
    expect(within(outcome).getAllByRole("radio")).toHaveLength(3); // only the allowed outcomes
    await user.click(within(outcome).getByRole("radio", { name: "Release part, refund the rest" }));
    expect(screen.getByText("৳5,000 to the team, ৳5,000 back to the client.")).toBeInTheDocument();
    const slider = screen.getByRole("slider", { name: "Released to the team" });
    act(() => {
      slider.focus();
    });
    fireEvent.keyDown(slider, { key: "ArrowRight" });
    expect(screen.getByText("৳5,100 to the team, ৳4,900 back to the client.")).toBeInTheDocument();

    const previewButton = screen.getByRole("button", { name: "Preview the effect" });
    const decide = screen.getByRole("button", { name: "Decide" });
    expect(previewButton).toBeDisabled(); // the reason is too short
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    expect(decide).toBeDisabled(); // nothing previewed yet
    await user.click(previewButton);
    expect(await screen.findByText("Escrow of “Build”")).toBeInTheDocument();
    expect(screen.getByText("−৳10,000")).toBeInTheDocument();
    expect(screen.getByText("+৳5,000")).toBeInTheDocument();
    expect(screen.getByText("Milestone: disputed to approved")).toBeInTheDocument();

    await user.click(decide);
    expect(await screen.findByText(/The case changed since the preview/)).toBeInTheDocument();
    expect(screen.queryByText("Escrow of “Build”")).toBeNull();
    await user.click(previewButton);
    await screen.findByText("Escrow of “Build”");
    await user.click(screen.getByRole("button", { name: "Decide" }));
    const confirm = await screen.findByRole("button", { name: "Confirm and decide" });
    expect(confirm).toBeDisabled(); // needs six digits
    await user.keyboard("123456");
    await user.click(confirm);
    await expect.poll(() => resolved.length).toBe(1);
    expect(previews).toBe(2);
    expect(resolved[0]).toMatchObject({
      body: { outcome: "PARTIAL", release_bp: 5100, reason: REASON, preview_hash: "h1" },
    });
    expect((resolved[0] as { key: string | null }).key).toBeTruthy();
  });

  it("says why a preview or a decision failed", async () => {
    const user = userEvent.setup();
    let previewFails = true;
    server.use(
      http.get(`${API}/admin/disputes/d1`, () =>
        HttpResponse.json(
          detail({ allowed_outcomes: ["REFUND"], amount_paisa: null, milestone_name: null }),
        ),
      ),
      http.post(`${API}/admin/disputes/d1/preview`, () =>
        previewFails
          ? refuse(422, "VALIDATION_ERROR", "The reason is too vague.")
          : HttpResponse.json({ ...preview, outcome: "REFUND", postings: [], changes: [] }),
      ),
      http.post(`${API}/admin/disputes/d1/resolve`, () =>
        refuse(409, "INVALID_STATE", "Already decided."),
      ),
    );
    casePage();
    expect(await screen.findByText("About the project; no milestone named.")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getByRole("button", { name: "Preview the effect" }));
    expect(await screen.findByText("The reason is too vague.")).toBeInTheDocument();
    previewFails = false;
    await user.click(screen.getByRole("button", { name: "Preview the effect" }));
    expect(await screen.findByText("No money moves.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Decide" }));
    expect(await screen.findByText("Already decided.")).toBeInTheDocument();
  });

  it("sets a new split for a member who left", async () => {
    const user = userEvent.setup();
    const previews: unknown[] = [];
    server.use(
      http.get(`${API}/admin/disputes/d1`, () =>
        HttpResponse.json(
          detail({
            category: "MEMBER_LEFT",
            subject: "Gone Dev",
            origin: "CANCELLATION",
            allowed_outcomes: ["NEW_SPLIT", "RELEASE_FULL"],
            split_members: [
              { member_id: "a", name: "Nadia", proposed_share_bp: null },
              { member_id: "b", name: "Rafi", proposed_share_bp: null },
            ],
          }),
        ),
      ),
      http.post(`${API}/admin/disputes/d1/preview`, async ({ request }) => {
        previews.push(await request.json());
        return HttpResponse.json(preview);
      }),
    );
    casePage();
    expect(await screen.findByText("Gone Dev")).toBeInTheDocument();
    expect(screen.getByText(/, when the project was cancelled/)).toBeInTheDocument();
    expect(screen.getByText("New split")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    expect(screen.getByRole("button", { name: "Preview the effect" })).toBeDisabled(); // no shares
    await user.click(screen.getByRole("button", { name: "Use these shares" }));
    expect(await screen.findByText("Shares set.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Preview the effect" }));
    await expect.poll(() => previews.length).toBe(1);
    expect(previews[0]).toMatchObject({
      outcome: "NEW_SPLIT",
      shares: [
        { member_id: "a", share_bp: 5000 },
        { member_id: "b", share_bp: 5000 },
      ],
    });
    await user.click(screen.getByRole("radio", { name: "Release the full payment" }));
    expect(screen.getByText("New split (optional)")).toBeInTheDocument();
  });

  it("explains a case that can't be decided yet, shows a decision, and retries a failed load", async () => {
    const user = userEvent.setup();
    let mode: "waiting" | "decided" | "noted" | "broken" = "waiting";
    server.use(
      http.get(`${API}/admin/disputes/d1`, () => {
        if (mode === "broken") return refuse(500, "INTERNAL_ERROR", "x");
        if (mode === "noted")
          return HttpResponse.json(
            detail({
              category: "MEMBER_LEFT",
              allowed_outcomes: ["PARTIAL"],
              split_members: [{ member_id: "a", name: "Nadia", proposed_share_bp: 10000 }],
              new_split_note: "The split was already reset by the lead.",
            }),
          );
        return HttpResponse.json(
          mode === "waiting"
            ? detail({
                status: "EVIDENCE",
                can_decide: false,
                cannot_decide_reason: "The evidence window is open.",
              })
            : detail({
                status: "RESOLVED",
                can_decide: false,
                cannot_decide_reason: "Already decided.",
                outcome: {
                  kind: "REFUND",
                  reason: "Nothing usable.",
                  decided_at: AT,
                  waiting: false,
                },
              }),
        );
      }),
    );
    let view = casePage();
    expect(await screen.findByText("The evidence window is open.")).toBeInTheDocument();
    expect(screen.getByText(/Evidence closes/)).toBeInTheDocument();
    view.unmount();
    mode = "decided";
    view = casePage();
    expect(await screen.findByText("Decided: Refund the client")).toBeInTheDocument();
    expect(screen.queryByText(/Evidence closes/)).toBeNull();
    view.unmount();
    mode = "noted";
    view = casePage();
    expect(await screen.findByText("The split was already reset by the lead.")).toBeInTheDocument();
    view.unmount();
    mode = "broken";
    casePage();
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
