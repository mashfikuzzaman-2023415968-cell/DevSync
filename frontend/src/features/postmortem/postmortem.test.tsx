/** Post-mortem tab (screen 41; D151, D233): the +2-day delay and its cause, the duration in
 * words, reputation changes with reasons, the client's budget with a table view, and a member
 * who sees only their own payments. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { PostMortem } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import WorkspaceLayout from "@/features/workspace/WorkspaceLayout";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import PostMortemTab, { delaySentence, durationSentence } from "./PostMortemTab";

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
        children: [{ path: "post-mortem", element: <PostMortemTab /> }],
      },
    ],
    `/w/${PID}/${tab}`,
  );
}

const pm = (role: "CLIENT" | "MEMBER"): PostMortem =>
  ({
    project_id: PID, title: "Company website", completed_at: "2026-12-05T06:00:00Z", role,
    duration: { planned_days: 20, actual_days: 22, deadline_days: 30, start_date: "2026-11-05",
                finished_on: "2026-11-26" },
    milestones: [{ id: "m1", name: "Dashboard frontend", planned_start: "2026-11-05",
                   planned_finish: "2026-11-15", actual_start: "2026-11-05",
                   actual_finish: "2026-11-17", days_late: 2, revisions: 1, rating: 4,
                   critical: true }],
    delays: [{ day: "2026-11-16", added_days: 2, total_days: 2,
               causes: [{ milestone_id: "m1", name: "Dashboard frontend", days_late: 2 }] }],
    team_changes: [],
    reputation: [{ developer_id: "d", name: "Arif Hossain", slot_label: "Frontend developer",
                   changes: [{ parameter: "t", label: "Punctuality", old: "0.620", new: "0.600",
                               reason: "Finished in 22 of 20 planned days." }] }],
    reviews_submitted: 6, reviews_expected: 6,
    ...(role === "CLIENT"
      ? { budget: { budget_paisa: 10_000_000, funded_paisa: 10_500_000,
                    paid_to_members_paisa: 9_800_000, fees_paisa: 500_000,
                    refunded_paisa: 200_000, bonus_funded_paisa: 0, bonus_rewards_paisa: 0,
                    bonus_returned_paisa: 0 } }
      : { my_paid_paisa: 4_900_000 }),
  }) as PostMortem; // prettier-ignore

describe("PostMortemTab", () => {
  it("explains the +2 days and its cause, the reputation change and the client's budget", async () => {
    show("COMPLETED", "post-mortem", [
      http.get(`${API}/projects/${PID}/post-mortem`, () => HttpResponse.json(pm("CLIENT"))),
    ]);
    expect(
      await screen.findByText("+2 days because Dashboard frontend finished late"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Finished in 22 days, 2 days later/)).toBeInTheDocument();
    expect(screen.getByText(/Finished in 22 of 20 planned days/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Budget" })).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("radio", { name: "View as table" }));
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  it("shows a member their own payments, never the budget", async () => {
    show("COMPLETED", "post-mortem", [
      http.get(`${API}/projects/${PID}/post-mortem`, () => HttpResponse.json(pm("MEMBER"))),
    ]);
    expect(await screen.findByText("Your payments")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Budget" })).not.toBeInTheDocument();
    expect(screen.queryByText("Paid to the team")).not.toBeInTheDocument();
  });

  it("says when nothing slipped, reputations are still updating, and who left the team", async () => {
    const base = pm("CLIENT");
    const onTime = {
      ...base.milestones[0], id: "m2", name: "Requirements", days_late: 0, rating: null,
      planned_start: null, planned_finish: null, actual_start: null, actual_finish: null,
    }; // prettier-ignore
    show("COMPLETED", "post-mortem", [
      http.get(`${API}/projects/${PID}/post-mortem`, () =>
        HttpResponse.json({
          ...base,
          milestones: [{ ...base.milestones[0], days_late: 1 }, onTime],
          delays: [],
          reputation: [{ ...base.reputation[0], changes: [] }],
          team_changes: [
            { name: "Imran", kind: "REPLACED", slot_label: "Tester", at: "2026-11-10T06:00:00Z" },
            { name: "Sadia", kind: "REMOVED", slot_label: "", at: "2026-11-11T06:00:00Z" },
            { name: "Rafi", kind: "LEFT", slot_label: "Backend", at: "2026-11-12T06:00:00Z" },
          ],
        }),
      ),
    ]);
    expect(await screen.findByText(/The forecast never slipped/)).toBeInTheDocument();
    expect(screen.getByText(/Reputations are being updated/)).toBeInTheDocument();
    expect(screen.getByText("1 day late")).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "Requirements: planned day 0 to 0" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Imran was replaced \(Tester\)/)).toBeInTheDocument();
    expect(screen.getByText("Sadia was removed")).toBeInTheDocument();
    expect(screen.getByText(/Rafi left \(Backend\)/)).toBeInTheDocument();
    expect(screen.queryByText("The team stayed together")).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("radio", { name: "View as table" }));
    const row = screen.getByRole("row", { name: /Requirements/ });
    // No dates and no rating show as dashes: planned, actual, revisions, rating.
    const cells = within(row)
      .getAllByRole("cell")
      .map((c) => c.textContent);
    expect(cells).toEqual(["— to —", "— to —", "1", "—"]);
  });

  it("shows an error with Try again when the post-mortem fails", async () => {
    show("COMPLETED", "post-mortem", [
      http.get(`${API}/projects/${PID}/post-mortem`, () =>
        HttpResponse.json({ error: { code: "INTERNAL", message: "x" } }, { status: 500 }),
      ),
    ]);
    expect(await screen.findByText("The post-mortem didn’t load")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Try again/ })).toBeInTheDocument();
  });

  it("words durations and delays", () => {
    const base = pm("MEMBER");
    expect(durationSentence({ ...base, duration: { ...base.duration, actual_days: 20 } })).toBe(
      "Finished in 20 days, exactly as planned.",
    );
    expect(durationSentence({ ...base, duration: { ...base.duration, actual_days: 19 } })).toMatch(
      /1 day earlier/,
    );
    expect(delaySentence({ day: "2026-11-01", added_days: 1, total_days: 1, causes: [] })).toBe(
      "+1 day",
    );
  });

  it("says “1 day”, never “1 days”", () => {
    const base = pm("MEMBER");
    expect(durationSentence({ ...base, duration: { ...base.duration, actual_days: 1 } })).toBe(
      "Finished in 1 day, 19 days earlier than the 20 planned.",
    );
    expect(
      durationSentence({
        ...base,
        duration: { ...base.duration, planned_days: 1, actual_days: null },
      }),
    ).toBe("Planned for 1 day.");
  });
});
