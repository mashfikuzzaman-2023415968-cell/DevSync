/** Integrity flags and contests on screen (§13.5 screen 47; D229, D270–D272, D302): every rule
 * has its words; the queue asks for open flags first, "All" sends no status, and has its empty
 * and error states; a flag shows what was detected, the R3 circle as a picture or a table, the
 * effect of confirming; Confirm asks for an authenticator code when the server wants one and
 * carries the sanction choice; a flag about the admin can't be decided; a contest is kept with a
 * reason and a code. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { ContestDetail, FlagDetail, FlagRule } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { policy } from "@/test/policies";
import { fillSanction } from "@/test/sanctions";
import { server } from "@/test/server";
import { FLAG_RULE_LABELS } from "../labels";
import { ContestPage, FlagPage, FlagQueue } from "./AdminFlags";

const API = "https://testserver/api/v1";
const FID = "2c4e6a8b-0d1f-4a3c-8e5b-7d9f1a3c5e7b";
const CID = "8d0f2b4c-6e8a-4b1d-9f3c-5e7a9b1d3f5a";
const A = "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f";
const B = "6b4e7d9f-2a8c-4d0e-9f1a-4b5c6d7e8f9a";
const C = "7c5f8e0a-3b9d-4e1f-8a2b-5c6d7e8f9a0b";
const REASON = "The three accounts belong to one agency's staff.";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "req_1" } }, { status });

const item = (over: Partial<FlagDetail["flag"]> = {}): FlagDetail["flag"] => ({
  id: FID,
  rule: "R3",
  rule_label: FLAG_RULE_LABELS.R3,
  status: "OPEN",
  subjects: [
    { id: A, kind: "USER", name: "Arif Hossain" },
    { id: B, kind: "USER", name: "Imran Kabir" },
    { id: C, kind: "USER", name: "Nadia Rahman" },
  ],
  created_at: "2026-12-01T06:00:00Z",
  last_seen_at: "2026-12-04T06:00:00Z",
  ...over,
});

const detail = (over: Partial<FlagDetail> = {}): FlagDetail => ({
  flag: item(),
  details: {
    size: 3,
    edges: [
      [A, B],
      [B, C],
      [C, A],
    ],
    mean_rating: "4.9333",
    lowest_inside_share: "0.9",
  },
  reviews: [
    {
      id: "r1",
      project_title: "Inventory dashboard",
      reviewer: "Arif Hossain",
      reviewee: "Imran Kabir",
      overall: 5,
      comment: "Brilliant as always.",
      status: "ACTIVE",
      weight: "0",
    },
  ],
  hidden_reviews: 2,
  effect: [{ developer_id: B, name: "Imran Kabir", before: { p: "0.71" }, after: { p: "0.64" } }],
  decided_by: null,
  reason: null,
  decided_at: null,
  can_decide: true,
  cannot_reason: null,
  ...over,
});

function showFlag(f: FlagDetail) {
  server.use(
    csrf(),
    http.get(`${API}/admin/flags/${FID}`, () => HttpResponse.json(f)),
  );
  return renderRoutes(
    [
      {
        path: "/admin/flags/:flagId",
        element: (
          <>
            <FlagPage />
            <Toaster />
          </>
        ),
      },
    ],
    `/admin/flags/${FID}`,
  );
}

describe("flag words (D229, D284)", () => {
  it("names every rule as the server's review_labels.py does", () => {
    const rules: FlagRule[] = [
      "R1",
      "R2",
      "R3",
      "R4",
      "CONSISTENCY",
      "OUTLIER",
      "B1",
      "B2",
      "B3",
      "SELF_DEALING",
      "CODE_SIMILARITY",
    ];
    expect(Object.keys(FLAG_RULE_LABELS).sort()).toEqual([...rules].sort());
    expect(FLAG_RULE_LABELS.SELF_DEALING).toBe("The client and a developer may be the same person");
    expect(new Set(Object.values(FLAG_RULE_LABELS)).size).toBe(rules.length);
  });
});

describe("a coding flag (D331)", () => {
  it("links the comparison and says nothing about reputation or reviews", async () => {
    showFlag(
      detail({
        flag: { ...item(), rule: "CODE_SIMILARITY", rule_label: "Two solutions are alike" },
        details: {
          challenge: "Balanced brackets",
          challenge_id: "c1",
          attempt_id: "s1",
          other_attempt_id: "s2",
          similarity: "0.9310",
        },
        reviews: [],
        effect: [],
        effect_note: "No effect on reputation. Confirming voids the coding session.",
      }),
    );
    expect(await screen.findByRole("link", { name: "Compare the two solutions" })).toHaveAttribute(
      "href",
      "/admin/assessments/coding/s1",
    );
    expect(screen.getByText("93%")).toBeInTheDocument();
    expect(screen.queryByText("s2")).toBeNull();
    expect(
      screen.getByText("No effect on reputation. Confirming voids the coding session."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Reviews it concerns")).toBeNull();
    expect(screen.getByText(/Dismissing changes nothing/)).toBeInTheDocument();
  });
});

describe("the flag queue", () => {
  it("asks for open flags first and sends no status for All (D302)", async () => {
    const user = userEvent.setup();
    const asked: string[] = [];
    server.use(
      http.get(`${API}/admin/flags`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json({
          items: [item()],
          open_by_rule: { R3: 1 },
          total: 1,
          next_cursor: null,
        });
      }),
    );
    renderRoutes([{ path: "/admin/flags", element: <FlagQueue /> }], "/admin/flags");
    // The table and, for phones, the cards: both link to the flag.
    expect(
      await screen.findAllByRole("link", {
        name: "Open the flag about Arif Hossain, Imran Kabir, Nadia Rahman",
      }),
    ).not.toHaveLength(0);
    expect(asked[0]).toBe("?status=OPEN");
    await user.click(screen.getByRole("radio", { name: "All" }));
    await waitFor(() => {
      expect(asked.at(-1)).toBe("");
    });
  });

  it("explains an empty queue and an error", async () => {
    server.use(
      http.get(`${API}/admin/flags`, () =>
        HttpResponse.json({ items: [], open_by_rule: {}, total: 0, next_cursor: null }),
      ),
    );
    const first = renderRoutes([{ path: "/admin/flags", element: <FlagQueue /> }], "/admin/flags");
    expect(await screen.findByText("No open flags")).toBeInTheDocument();
    first.unmount();
    server.use(http.get(`${API}/admin/flags`, () => refuse(500, "INTERNAL_ERROR", "Broken")));
    renderRoutes([{ path: "/admin/flags", element: <FlagQueue /> }], "/admin/flags");
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("a flag", () => {
  it("shows what was detected, the circle both ways, hidden reviews only as a count", async () => {
    const user = userEvent.setup();
    showFlag(detail());
    expect(await screen.findByText("Accounts in the circle")).toBeInTheDocument();
    expect(screen.getByText("4.93")).toBeInTheDocument();
    expect(screen.getByText("90 of 100")).toBeInTheDocument();
    expect(screen.getByTestId("ring-svg")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "View as a table" }));
    expect(screen.getByRole("table", { name: "Who rated whom highly" })).toBeInTheDocument();
    expect(screen.getAllByRole("row")).toHaveLength(1 + 3 + 2); // + the effect table
    expect(screen.getByText(/2 more are still hidden/)).toBeInTheDocument();
    expect(screen.getByText("71")).toBeInTheDocument();
    expect(screen.getByText("64")).toBeInTheDocument();
  });

  it("confirms with a reason, the sanction and an authenticator code", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      http.post(`${API}/admin/flags/${FID}/confirm`, async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code.")
          : HttpResponse.json({
              flag_id: FID,
              status: "CONFIRMED",
              projects_rerun: 1,
              suspended: 3,
            });
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
      http.get(`${API}/policies/RIGHTS_POLICY`, () =>
        HttpResponse.json(
          policy("RIGHTS_POLICY", {
            sections: [{ id: "10.4", heading: "Proportionality", blocks: [] }],
          }),
        ),
      ),
    );
    showFlag(detail());
    await user.click(await screen.findByRole("button", { name: "Confirm flag" }));
    await user.click(screen.getByRole("checkbox", { name: /Also suspend the accounts it names/ }));
    await user.type(screen.getByRole("textbox", { name: "Reason" }), "Too short");
    expect(screen.getByRole("button", { name: "Confirm flag" })).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: "Reason" }), ` ${REASON}`);
    // A suspension needs its own basis before the flag can be confirmed with it (D386).
    expect(screen.getByRole("button", { name: "Confirm flag" })).toBeDisabled();
    const basis = await fillSanction(user, "14");
    await user.click(screen.getByRole("button", { name: "Confirm flag" }));
    const go = await screen.findByRole("button", { name: "Confirm and continue" });
    await user.keyboard("123456");
    await user.click(go);
    expect(await screen.findByText("Flag confirmed")).toBeInTheDocument();
    expect(screen.getByText("3 accounts suspended.")).toBeInTheDocument();
    expect(bodies).toHaveLength(2);
    expect(bodies[1]).toEqual({
      reason: `Too short ${REASON}`,
      suspension: { days: 14, ...basis },
    });
  });

  it("can't be decided by the admin it is about", async () => {
    showFlag(
      detail({
        can_decide: false,
        cannot_reason: "This flag is about you, so another admin decides it.",
      }),
    );
    expect(
      await screen.findByText("This flag is about you, so another admin decides it."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm flag" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Dismiss flag" })).toBeNull();
  });
});

describe("a contest", () => {
  const contest: ContestDetail = {
    contest: {
      id: CID,
      review_id: "r1",
      project_title: "Inventory dashboard",
      reviewer: "Rahim Uddin",
      reviewee: "Arif Hossain",
      status: "OPEN",
      dispute_id: null,
      dispute_status: null,
      created_at: "2026-12-04T06:00:00Z",
    },
    review: {
      id: "r1",
      project_title: "Inventory dashboard",
      reviewer: "Rahim Uddin",
      reviewee: "Arif Hossain",
      overall: 2,
      comment: "Late on everything.",
      status: "CONTESTED",
      weight: "0",
    },
    reason: "The delay came from the client’s late answers.",
    evidence_ids: [],
    evidence_closes_at: null,
    decision_reason: null,
    decided_at: null,
    can_decide: true,
    cannot_reason: null,
  };

  it("keeps the review with a reason and a code", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      csrf(),
      http.get(`${API}/admin/contests/${CID}`, () => HttpResponse.json(contest)),
      http.post(`${API}/admin/contests/${CID}/decide`, async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code.")
          : HttpResponse.json({
              ...contest,
              contest: { ...contest.contest, status: "REJECTED" },
              can_decide: false,
            });
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
    );
    renderRoutes(
      [
        {
          path: "/admin/contests/:contestId",
          element: (
            <>
              <ContestPage />
              <Toaster />
            </>
          ),
        },
      ],
      `/admin/contests/${CID}`,
    );
    expect(await screen.findByText("Late on everything.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Keep the review" }));
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getByRole("button", { name: "Keep review" }));
    const go = await screen.findByRole("button", { name: "Confirm and continue" });
    await user.keyboard("123456");
    await user.click(go);
    expect(await screen.findByText("Review kept")).toBeInTheDocument();
    expect(bodies[1]).toEqual({ outcome: "REJECTED", reason: REASON });
  });
});
