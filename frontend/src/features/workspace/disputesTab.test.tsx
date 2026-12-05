/** The workspace's Disputes tab (§13.5 screen 42; D266, D300): the project's cases with their
 * status; while the work is on, "Open a dispute" with a claim and what would put it right, which
 * opens the case page; on hold, the paused notice and no new case (D289). */
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { Toaster } from "@/components/ui/Toaster";
import DisputesTab from "@/features/workspace/DisputesTab";
import WorkspaceLayout from "@/features/workspace/WorkspaceLayout";
import { Probe, renderRoutes } from "@/test/render";
import { server } from "@/test/server";

const API = "https://testserver/api/v1";
const PID = "7a0f6b2c-1d3e-4f5a-8b6c-9d0e1f2a3b4c";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const team = (status: string) => ({
  project_id: PID, project_title: "Company website", project_status: status,
  project_version: 3, team_id: "t", team_status: "ACTIVE", lead_member_id: "m1", view: "client",
  members: [], my_member_id: null, lead_change_requests: [],
}); // prettier-ignore
const listing = {
  items: [
    {
      id: "d1", project_id: PID, project_title: "Company website", category: "PAYMENT_SPLIT",
      status: "EVIDENCE", side: "OPENER", milestone_name: "Inventory API",
      evidence_deadline: "2026-12-09T06:00:00Z", created_at: "2026-12-06T06:00:00Z", resolved_at: null,
    },
  ],
  next_cursor: null,
  open_count: 1,
}; // prettier-ignore

function show(status: string, handlers: Parameters<typeof server.use> = []) {
  server.use(
    csrf(),
    http.get(`${API}/projects/${PID}/team`, () => HttpResponse.json(team(status))),
    http.get(`${API}/projects/${PID}/disputes`, () => HttpResponse.json(listing)),
    ...handlers,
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
        children: [{ path: "disputes", element: <DisputesTab /> }],
      },
      { path: "/disputes/:id", element: <Probe label="case page" /> },
    ],
    `/w/${PID}/disputes`,
  );
}

describe("the workspace Disputes tab", () => {
  it("lists the cases and opens a new one from the work", async () => {
    const user = userEvent.setup();
    let sent: unknown = null;
    show("IN_PROGRESS", [
      http.get(`${API}/projects/${PID}/payments`, () =>
        HttpResponse.json({ view: "client", milestones: [] }),
      ),
      http.post(`${API}/disputes`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ id: "d2", project_id: PID, milestone_id: null, category: "OTHER", status: "EVIDENCE",
          claim: "x", requested_outcome: "y", opened_by_you: true, evidence_deadline: null, created_at: "2026-12-06T06:00:00Z" }, { status: 201 }); // prettier-ignore
      }),
    ]);
    expect(
      (await screen.findAllByRole("link", { name: /payment split dispute/i })).length,
    ).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: "Open a dispute" }));
    const open = screen.getByRole("button", { name: "Open dispute" });
    expect(open).toBeDisabled();
    await user.type(
      screen.getByRole("textbox", { name: /What happened/ }),
      "The client stopped answering for two weeks.",
    );
    await user.type(
      screen.getByRole("textbox", { name: /What would put it right/ }),
      "Extend the deadline",
    );
    await user.click(open);
    expect(await screen.findByText("case page")).toBeInTheDocument();
    expect(sent).toMatchObject({
      category: "OTHER",
      project_id: PID,
      milestone_id: null,
      requested_outcome: "Extend the deadline",
    });
  });

  it("says the project is paused and offers no new case on hold", async () => {
    show("ON_HOLD");
    expect(await screen.findByText("The project is paused for a dispute")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open a dispute" })).toBeNull();
  });
});
