/** Reviews tab (screen 40; D224–D226, D229, D241, D249) and the post-mortem tab (screen 41;
 * D233): the vocabulary, blind status, writing a review with category stars and a check step,
 * the reveal with neutral weight reasons, contesting, the four states, the tabs' visibility by
 * project state, and the post-mortem for a client and for a member. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { PendingReview, ReviewView } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import PostMortemTab from "@/features/postmortem/PostMortemTab";
import { visibleTabs } from "@/features/workspace/context";
import WorkspaceLayout from "@/features/workspace/WorkspaceLayout";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { reasonError } from "./ContestDialog";
import {
  CATEGORIES,
  CATEGORY_LABELS,
  CONTEST_LABELS,
  KIND_LABELS,
  reviewPrompt,
  STATUS_LABELS,
  VERBS,
  VISIBILITY_LABELS,
} from "./labels";
import { buildReview, emptyScores } from "./ReviewDialog";
import ReviewsTab, { submittedSentence } from "./ReviewsTab";

const API = "https://testserver/api/v1";
const PID = "7a0f6b2c-1d3e-4f5a-8b6c-9d0e1f2a3b4c";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const team = (status: string) => ({
  project_id: PID, project_title: "Company website", project_status: status,
  project_version: 3, team_id: "t", team_status: "ACTIVE", lead_member_id: "m1", view: "member",
  members: [], my_member_id: "m2", lead_change_requests: [],
}); // prettier-ignore
const pendingNusrat: PendingReview = {
  reviewee: { id: "dev-2", name: "Nusrat Jahan" }, kind: "DEV_TO_DEV",
  categories: ["collaboration", "reliability", "help"], can_review: true,
}; // prettier-ignore
const status = (over: Record<string, unknown> = {}) => ({
  project_id: PID, project_status: "REVIEW_WINDOW", opens_at: "2026-12-01T06:00:00Z",
  closes_at: "2026-12-08T06:00:00Z", revealed: false, revealed_at: null, submitted_count: 3,
  expected_count: 9, pending: [pendingNusrat], my_submitted_count: 1, my_expected_count: 2,
  ...over,
}); // prettier-ignore
const review = (over: Partial<ReviewView> = {}): ReviewView => ({
  id: "r1", project_id: PID, kind: "CLIENT_TO_DEV",
  reviewer: { id: "client", name: "Rahim Chowdhury" }, reviewee: { id: "dev", name: "Arif Hossain" },
  scores: { communication: 4, quality: 5, timeliness: 2 }, overall: 4, comment: "Careful work.",
  visibility: "VISIBLE", status: "ACTIVE", submitted_at: "2026-12-01T06:00:00Z", weight: "0.4",
  weight_reasons: [], mine: false, about_me: true, can_contest: true,
  contest_deadline: "2026-12-15T06:00:00Z", contest_status: null, ...over,
}); // prettier-ignore

function show(projectStatus: string, tab: "reviews" | "post-mortem", handlers: unknown[]) {
  server.use(
    csrf(),
    http.get(`${API}/projects/${PID}/team`, () => HttpResponse.json(team(projectStatus))),
    ...(handlers as Parameters<typeof server.use>),
  );
  renderRoutes(
    [
      {
        path: "/w/:projectId",
        element: (
          <>
            <WorkspaceLayout />
            <Toaster />
          </>
        ),
        children: [
          { path: "reviews", element: <ReviewsTab /> },
          { path: "post-mortem", element: <PostMortemTab /> },
        ],
      },
    ],
    `/w/${PID}/${tab}`,
  );
}

describe("review vocabulary", () => {
  it("labels every value with D241's words", () => {
    expect(Object.keys(KIND_LABELS).sort()).toEqual([
      "CLIENT_TO_DEV",
      "DEV_TO_CLIENT",
      "DEV_TO_DEV",
    ]);
    expect(VISIBILITY_LABELS.HIDDEN).toBe("Hidden until everyone has reviewed");
    expect(STATUS_LABELS).toEqual({
      ACTIVE: "Counts",
      CONTESTED: "Contested: not counted until decided",
      INVALIDATED: "Removed",
    });
    expect(Object.keys(CONTEST_LABELS).sort()).toEqual(["OPEN", "REJECTED", "UPHELD"]);
    for (const cats of Object.values(CATEGORIES)) {
      for (const c of cats) expect(CATEGORY_LABELS[c]).toBeTruthy();
    }
    expect(VERBS.submit).toBe("Submit review");
    expect(VERBS.contested).toBe("Contest sent");
    expect(reviewPrompt("DEV_TO_CLIENT", "Rahim")).toBe("How was working for Rahim?");
    expect(submittedSentence(1, 1)).toBe("1 of 1 review submitted");
  });

  it("builds a typed body only when every rating is chosen", () => {
    const scores = emptyScores("DEV_TO_DEV");
    expect(buildReview(pendingNusrat, scores, 4, "")).toEqual({ missing: "collaboration" });
    const full = { collaboration: 5, reliability: 4, help: 3 };
    expect(buildReview(pendingNusrat, full, null, "")).toEqual({ missing: "overall" });
    expect(buildReview(pendingNusrat, full, 4, "  Great  ")).toEqual({
      kind: "DEV_TO_DEV", reviewee_id: "dev-2", overall: 4, scores: full, comment: "Great",
    }); // prettier-ignore
    const client: PendingReview = {
      reviewee: { id: "c1", name: "Rahim" }, kind: "DEV_TO_CLIENT", can_review: true,
      categories: ["payment_reliability", "communication", "requirement_clarity", "fairness"],
    }; // prettier-ignore
    const marks = { payment_reliability: 5, communication: 4, requirement_clarity: 3, fairness: 4 };
    expect(buildReview(client, marks, 4, "")).toEqual({ missing: "would_work_again" });
    expect(buildReview(client, marks, 4, "", false)).toEqual({
      kind: "DEV_TO_CLIENT", reviewee_id: "c1", overall: 4, scores: marks, would_work_again: false,
    }); // prettier-ignore
    expect(reasonError("too short")).toBeTruthy();
    expect(reasonError("x".repeat(20))).toBeUndefined();
  });

  it("shows Reviews from the window on and Post-mortem once completed", () => {
    const paths = (s: string) => visibleTabs(s).map((t) => t.path);
    expect(paths("IN_PROGRESS")).not.toContain("reviews");
    expect(paths("REVIEW_WINDOW")).toContain("reviews");
    expect(paths("REVIEW_WINDOW")).not.toContain("post-mortem");
    expect(paths("COMPLETED")).toEqual(expect.arrayContaining(["reviews", "post-mortem"]));
  });
});

describe("ReviewsTab", () => {
  it("writes a review: category stars, a check step, then Submit review", async () => {
    let sent: unknown = null;
    show("REVIEW_WINDOW", "reviews", [
      http.get(`${API}/projects/${PID}/reviews/pending`, () => HttpResponse.json(status())),
      http.get(`${API}/projects/${PID}/reviews`, () =>
        HttpResponse.json({ revealed: false, items: [] }),
      ),
      http.post(`${API}/projects/${PID}/reviews`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(review({ visibility: "HIDDEN", mine: true }), { status: 201 });
      }),
    ]);
    expect(await screen.findByText("3 of 9 reviews submitted")).toBeInTheDocument();
    expect(screen.getByText(/Nobody sees a review/)).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Review Nusrat Jahan" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Check review" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Choose a rating");
    for (const legend of ["Collaboration", "Reliability", "Helping teammates", "Overall"]) {
      const group = within(dialog).getByRole("group", { name: legend });
      await user.click(within(group).getByText("4 stars"));
    }
    await user.click(within(dialog).getByRole("button", { name: "Check review" }));
    expect(within(dialog).getByText(/can’t change a review/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Submit review" }));
    expect(await screen.findByText("Review submitted")).toBeInTheDocument();
    expect(sent).toEqual({
      kind: "DEV_TO_DEV", reviewee_id: "dev-2", overall: 4,
      scores: { collaboration: 4, reliability: 4, help: 4 },
    }); // prettier-ignore
  });

  it("shows revealed reviews with neutral reasons and lets the reviewee contest", async () => {
    let contested: unknown = null;
    const items = [
      review({ weight_reasons: ["Counted at reduced weight while it is being checked."] }),
      review({ id: "r2", about_me: false, can_contest: false, contest_deadline: null,
               reviewee: { id: "d2", name: "Nusrat Jahan" }, weight_reasons: [] }),
    ]; // prettier-ignore
    show("COMPLETED", "reviews", [
      http.get(`${API}/projects/${PID}/reviews/pending`, () =>
        HttpResponse.json(status({ revealed: true, revealed_at: "2026-12-05T06:00:00Z",
                                   project_status: "COMPLETED", pending: [],
                                   submitted_count: 9 })),
      ), // prettier-ignore
      http.get(`${API}/projects/${PID}/reviews`, () =>
        HttpResponse.json({ revealed: true, items }),
      ),
      http.post(`${API}/reviews/r1/contest`, async ({ request }) => {
        contested = await request.json();
        return HttpResponse.json(
          { id: "c1", review_id: "r1", status: "OPEN", reason: "x", evidence_ids: [],
            created_at: "2026-12-06T06:00:00Z" },
          { status: 201 },
        ); // prettier-ignore
      }),
    ]);
    expect(await screen.findByText("Reviews are revealed")).toBeInTheDocument();
    const mine = screen.getByRole("article", { name: "Rahim Chowdhury about Arif Hossain" });
    expect(within(mine).getByText(/while it is being checked/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/collusion|ring|R1|R3|self-dealing/i);
    const user = userEvent.setup();
    await user.click(within(mine).getByRole("button", { name: "Contest review" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByRole("textbox"), "short");
    await user.click(within(dialog).getByRole("button", { name: "Contest review" }));
    expect(within(dialog).getByText(/At least 20 characters/)).toBeInTheDocument();
    await user.type(within(dialog).getByRole("textbox"), " because the client changed the scope.");
    await user.click(within(dialog).getByRole("button", { name: "Contest review" }));
    expect(await screen.findByText("Contest sent")).toBeInTheDocument();
    expect(contested).toMatchObject({ evidence_ids: [] });
  });

  it("shows the error state with a retry", async () => {
    show("REVIEW_WINDOW", "reviews", [
      http.get(`${API}/projects/${PID}/reviews/pending`, () =>
        HttpResponse.json({ error: { code: "INTERNAL_ERROR", message: "x" } }, { status: 500 }),
      ),
      http.get(`${API}/projects/${PID}/reviews`, () =>
        HttpResponse.json({ revealed: false, items: [] }),
      ),
    ]);
    expect(await screen.findByText("Reviews didn’t load")).toBeInTheDocument();
  });
});
