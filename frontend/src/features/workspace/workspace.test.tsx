/** Workspace layout and Team tab (screens 29–39, 33; D120, D130, D160): the §13.4 tab bar with
 * eleven tabs (all of them links since Phase 10), members without anyone's price, leaving with a reason of
 * the right length, asking for a lead change; 404 for others; a project that hasn't started
 * shows only the Team and Agreement tabs. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { agreement } from "@/test/agreement";
import { server } from "@/test/server";
import { statusLine } from "./context";
import WorkspaceLayout from "./WorkspaceLayout";
import WorkspaceTeamPage from "./WorkspaceTeamPage";

const API = "https://testserver/api/v1";
const PID = "7a0f6b2c-1d3e-4f5a-8b6c-9d0e1f2a3b4c";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const agreed = () =>
  http.get(`${API}/projects/${PID}/agreement`, () => HttpResponse.json(agreement()));
const member = (over: Record<string, unknown> = {}) => ({
  id: "m1", developer_id: "d1", developer_name: "Nusrat Jahan", slot_id: "s1",
  slot_label: "React developer", status: "ACTIVE", is_lead: true, is_newcomer: false,
  competency: 0.74, teamwork: 0.66, hours_per_week: 20, joined_at: null, invitation: null,
  is_you: false, ...over,
}); // prettier-ignore
const view = {
  project_id: PID, project_title: "Online ordering system", project_status: "IN_PROGRESS",
  project_version: 6, team_id: "t", team_status: "ACTIVE", lead_member_id: "m1", view: "member",
  members: [member(), member({ id: "m2", developer_id: "d2", developer_name: "Arif Hasan",
                               is_lead: false, is_you: true })],
  my_member_id: "m2", lead_change_requests: [],
}; // prettier-ignore

const show = () =>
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
          { path: "team", element: <WorkspaceTeamPage /> },
          { path: "tasks", element: <p>The board</p> },
        ],
      },
    ],
    `/w/${PID}/team`,
  );

describe("WorkspaceTeamPage", () => {
  it("lists members without prices under the §13.4 tab bar", async () => {
    server.use(
      http.get(`${API}/projects/${PID}/team`, () => HttpResponse.json(view)),
      http.get(`${API}/projects/${PID}/disputes`, () =>
        HttpResponse.json({ items: [], open_count: 0, next_cursor: null }),
      ),
    );
    show();
    expect(
      await screen.findByRole("heading", { level: 1, name: "Online ordering system" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Lead")).toBeInTheDocument();
    expect(screen.getByText("(you)")).toBeInTheDocument();
    expect(screen.queryByText(/৳/)).not.toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Workspace" });
    // §13.4's eleven, Disputes (Phase 12, D300), Agreement and Plan changes (§25.5).
    expect(within(nav).getAllByRole("listitem")).toHaveLength(14);
    expect(within(nav).getByRole("link", { name: "Disputes" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Team" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Tasks" })).toBeInTheDocument();
    // Phase 10 opens Payments: every tab is now a link, none "arrives" later.
    expect(within(nav).getByRole("link", { name: "Payments" })).toBeInTheDocument();
    expect(within(nav).getAllByRole("link")).toHaveLength(14);
    expect(within(nav).queryByText(/arrives in Phase/)).not.toBeInTheDocument();
  });

  it("scrolls the tab bar to the open tab", async () => {
    const at = vi.spyOn(HTMLElement.prototype, "offsetLeft", "get").mockReturnValue(900);
    const wide = vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(100);
    const seen = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
    server.use(http.get(`${API}/projects/${PID}/team`, () => HttpResponse.json(view)));
    show();
    const nav = await screen.findByRole("navigation", { name: "Workspace" });
    await waitFor(() => {
      expect(nav.scrollLeft).toBe(750); // the tab in the middle: 900 - (400 - 100) / 2
    });
    [at, wide, seen].forEach((spy) => {
      spy.mockRestore();
    });
  });

  it("shows only the Team and Agreement tabs before the project starts", async () => {
    server.use(
      http.get(`${API}/projects/${PID}/team`, () =>
        HttpResponse.json({ ...view, project_status: "TEAM_PENDING" }),
      ),
    );
    show();
    const nav = await screen.findByRole("navigation", { name: "Workspace" });
    expect(
      within(nav)
        .getAllByRole("link")
        .map((a) => a.textContent),
    ).toEqual(["Team", "Agreement"]);
    // Every other tab, Payments included now (it was "arrives in Phase 10" before).
    expect(within(nav).getAllByText("(opens when the project starts)")).toHaveLength(11);
  });

  it("leaves only with a reason of 20–500 characters", async () => {
    let body: unknown = null;
    server.use(
      csrf(),
      agreed(),
      http.get(`${API}/projects/${PID}/team`, () => HttpResponse.json(view)),
      http.post(`${API}/team-members/m2/leave`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ status: "LEFT", message: "ok" });
      }),
    );
    show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Leave project" }));
    const dialog = await screen.findByRole("dialog", { name: "Leave this project?" });
    // The notice the agreement asks for (§25.5.1); nobody is stopped from leaving.
    expect(await within(dialog).findByText(/asks for 2 days’ notice/)).toBeInTheDocument();
    const box = within(dialog).getByRole("textbox");
    const leave = within(dialog).getByRole("button", { name: "Leave project" });
    await user.type(box, "x".repeat(19));
    expect(leave).toBeDisabled();
    await user.type(box, "x");
    expect(leave).toBeEnabled();
    await user.click(leave);
    expect(await screen.findByText("You left the project")).toBeInTheDocument();
    expect(body).toEqual({ reason: "x".repeat(20) });
  });

  it("asks for a lead change", async () => {
    let body: unknown = null;
    server.use(
      csrf(),
      agreed(),
      http.get(`${API}/projects/${PID}/team`, () => HttpResponse.json(view)),
      http.post(`${API}/projects/${PID}/lead-change-requests`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({}, { status: 201 });
      }),
    );
    show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Ask for a lead change" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByRole("textbox"), "The lead hasn't answered for a week.");
    await user.click(within(dialog).getByRole("button", { name: "Send request" }));
    expect(await screen.findByText("Request sent")).toBeInTheDocument();
    expect(body).toEqual({ reason: "The lead hasn't answered for a week." });
  });

  it("says not found for anyone outside the team", async () => {
    server.use(
      http.get(`${API}/projects/${PID}/team`, () =>
        HttpResponse.json({ error: { code: "NOT_FOUND", request_id: "r" } }, { status: 404 }),
      ),
    );
    show();
    expect(await screen.findByText("We couldn’t find that workspace")).toBeInTheDocument();
  });
});

describe("statusLine", () => {
  it("says where the project is, for every state the workspace opens in", () => {
    expect(statusLine("TEAM_PENDING")).toMatch(/^Waiting to start/);
    expect(statusLine("IN_PROGRESS")).toBe("In progress.");
    expect(statusLine("REVIEW_WINDOW")).toMatch(/Reviews are open/);
    expect(statusLine("COMPLETED")).toBe("Completed.");
  });

  it("never calls a running project “waiting to start” for a state it doesn’t know", () => {
    expect(statusLine("SOMETHING_NEW")).toBe("In progress.");
    expect(statusLine("")).toBe("In progress.");
  });

  it("words Phase 12’s states (D264 item 5): paused for a dispute, cancelled", () => {
    expect(statusLine("ON_HOLD")).toMatch(/^Paused while an admin decides a dispute/);
    expect(statusLine("ON_HOLD")).toMatch(/read-only/);
    expect(statusLine("CANCELLED")).toBe("Cancelled.");
  });
});
