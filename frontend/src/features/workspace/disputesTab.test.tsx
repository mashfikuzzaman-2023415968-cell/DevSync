/** The workspace's Disputes tab (§13.5 screen 42; D266, D300): the project's cases with their
 * status; while the work is on, "Open a dispute" with what happened, dated events and what would
 * put it right, which opens the case page; on hold, the paused notice, and only the disputes a
 * paused project still takes (D289, §25.6.1). */
import { fireEvent, screen, within } from "@testing-library/react";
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
  client_id: "c1",
  members: [
    { id: "m1", developer_id: "d1", developer_name: "Arif Hossain", is_lead: true, status: "ACTIVE" },
  ],
  my_member_id: null, lead_change_requests: [],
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
    http.get(`${API}/projects/${PID}/files`, () =>
      HttpResponse.json({ items: [], next_cursor: null }),
    ),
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
    const dialog = await screen.findByRole("dialog");
    const open = within(dialog).getByRole("button", { name: "Open dispute" });
    expect(open).toBeDisabled();
    await user.click(within(dialog).getByRole("combobox", { name: /What is it about/ }));
    await user.click(await screen.findByRole("option", { name: "Communication" }));
    expect(within(dialog).getByText(/Still needed: what happened/)).toBeInTheDocument();
    await user.type(
      within(dialog).getByRole("textbox", { name: /What happened/ }),
      "The lead stopped answering questions about the release for two weeks.",
    );
    fireEvent.change(within(dialog).getByLabelText("Date of event 1"), {
      target: { value: "2026-12-01" },
    });
    await user.type(within(dialog).getByLabelText("Event 1"), "First unanswered question");
    expect(open).toBeDisabled(); // what would put it right is still missing
    await user.click(within(dialog).getByRole("combobox", { name: /What would put it right/ }));
    await user.click(await screen.findByRole("option", { name: /Clear directions/ }));
    expect(within(dialog).getByText(/three working days to settle it yourselves/)).toBeVisible();
    await user.click(within(dialog).getByRole("checkbox", { name: /threats, harassment/ }));
    expect(within(dialog).getByText(/then an admin investigates/)).toBeVisible();
    await user.click(open);
    expect(await screen.findByText("case page")).toBeInTheDocument();
    expect(sent).toEqual({
      category: "COMMUNICATION",
      project_id: PID,
      milestone_id: null,
      respondent_id: "d1",
      description: "The lead stopped answering questions about the release for two weeks.",
      events: [{ date: "2026-12-01", text: "First unanswered question" }],
      requested_outcome: "DIRECTIONS",
      requested_text: null,
      file_ids: [],
      serious: true,
    });
  });

  it("says the project is paused and offers only what a paused project takes", async () => {
    const user = userEvent.setup();
    show("ON_HOLD", [
      http.get(`${API}/projects/${PID}/payments`, () =>
        HttpResponse.json({ view: "client", milestones: [] }),
      ),
    ]);
    expect(await screen.findByText("The project is paused for a dispute")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Open a dispute" }));
    await user.click(await screen.findByRole("combobox", { name: /What is it about/ }));
    const names = (await screen.findAllByRole("option")).map((o) => o.textContent);
    expect(names).toEqual([
      "Scope of work",
      "Communication",
      "Abandoned project",
      "Intellectual property",
      "Confidentiality",
      "Misconduct",
    ]);
  });

  it("offers no new case before the work starts", async () => {
    show("CLOSED");
    expect(
      (await screen.findAllByRole("link", { name: /payment split dispute/i })).length,
    ).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Open a dispute" })).toBeNull();
  });
});
