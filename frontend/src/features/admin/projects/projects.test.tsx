/** Projects for admins on screen (§13.5 screen 45; D276, D303): the list sends its filters and
 * has its empty and error states; a project shows its milestones, team and disputes; when it
 * can't be cancelled the card says what to finish first; cancelling needs a reason, the title
 * typed and a code, and the retry after the code carries the same Idempotency-Key. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { AdminProjectDetail } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { ProjectList, ProjectPage } from "./AdminProjects";

const API = "https://testserver/api/v1";
const PID = "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a";
const REASON = "The client's company closed; nothing more can be delivered.";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "req_1" } }, { status });

const item = {
  id: PID,
  title: "Inventory dashboard",
  client: "Rahim Uddin",
  status: "IN_PROGRESS" as const,
  budget_paisa: 12_000_000,
  team_size: 2,
  open_disputes: 0,
  created_at: "2026-11-20T06:00:00Z",
};

const detail = (over: Partial<AdminProjectDetail> = {}): AdminProjectDetail => ({
  project: item,
  client_id: "c1",
  start_date: "2026-11-25",
  deadline_days: 30,
  cancel_reason: null,
  cancelled_at: null,
  on_hold_since: null,
  team: [{ user_id: "u1", name: "Arif Hossain", skill: "React", status: "ACTIVE", is_lead: true }],
  milestones: [
    {
      id: "m1",
      name: "Inventory API",
      status: "ACTIVE",
      payment_stage: "FUNDED",
      escrow_status: "FUNDED",
      amount_paisa: 2_280_000,
    },
  ],
  disputes: [],
  released_paisa: 0,
  committed_paisa: 2_280_000,
  bonus_remaining_paisa: 0,
  can_cancel: true,
  cannot_cancel_reason: null,
  ...over,
});

function showProject(p: AdminProjectDetail) {
  server.use(
    csrf(),
    http.get(`${API}/admin/projects/${PID}`, () => HttpResponse.json(p)),
  );
  return renderRoutes(
    [
      {
        path: "/admin/projects/:projectId",
        element: (
          <>
            <ProjectPage />
            <Toaster />
          </>
        ),
      },
    ],
    `/admin/projects/${PID}`,
  );
}

describe("the project list", () => {
  it("sends the URL's filters, and explains an empty result and an error", async () => {
    const asked: string[] = [];
    server.use(
      http.get(`${API}/admin/projects`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json({ items: [item], total: 1, next_cursor: null });
      }),
    );
    const first = renderRoutes(
      [{ path: "/admin/projects", element: <ProjectList /> }],
      "/admin/projects?q=inventory&status=IN_PROGRESS",
    );
    expect(
      await screen.findAllByRole("link", { name: "Open Inventory dashboard" }),
    ).not.toHaveLength(0);
    expect(asked[0]).toBe("?q=inventory&status=IN_PROGRESS");
    first.unmount();
    server.use(
      http.get(`${API}/admin/projects`, () =>
        HttpResponse.json({ items: [], total: 0, next_cursor: null }),
      ),
    );
    const second = renderRoutes(
      [{ path: "/admin/projects", element: <ProjectList /> }],
      "/admin/projects",
    );
    expect(await screen.findByText("No projects match")).toBeInTheDocument();
    second.unmount();
    server.use(http.get(`${API}/admin/projects`, () => refuse(500, "INTERNAL_ERROR", "Broken")));
    renderRoutes([{ path: "/admin/projects", element: <ProjectList /> }], "/admin/projects");
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("a project", () => {
  it("says what to finish first when it can't be cancelled", async () => {
    showProject(
      detail({
        can_cancel: false,
        cannot_cancel_reason: "Finish these first: “Inventory API” is in review.",
      }),
    );
    expect(
      await screen.findByText("Finish these first: “Inventory API” is in review."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel project" })).toBeNull();
    expect(screen.getByText("Inventory API")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Arif Hossain" })).toHaveAttribute(
      "href",
      "/admin/users/u1",
    );
  });

  it("cancels with a reason, the typed title and a code, retrying with the same key", async () => {
    const u = userEvent.setup();
    const keys: (string | null)[] = [];
    const bodies: unknown[] = [];
    server.use(
      http.post(`${API}/admin/projects/${PID}/cancel`, async ({ request }) => {
        keys.push(request.headers.get("Idempotency-Key"));
        bodies.push(await request.json());
        return keys.length === 1
          ? refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code.")
          : HttpResponse.json({
              project_id: PID,
              status: "CANCELLED",
              refunded_milestones: 1,
              refunded_paisa: 4_560_000,
              disputes: ["d1"],
              bonus_returned_paisa: 0,
              team_released: false,
            });
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
    );
    showProject(detail());
    expect(await screen.findByText(/becomes a dispute for an admin to decide/)).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Cancel project" }));
    await u.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    const go = screen.getByRole("button", { name: "Cancel project" });
    expect(go).toBeDisabled();
    await u.type(
      screen.getByRole("textbox", { name: /Type “Inventory dashboard”/ }),
      "Inventory dashboard",
    );
    await u.click(go);
    const confirm = await screen.findByRole("button", { name: "Confirm and continue" });
    await u.keyboard("123456");
    await u.click(confirm);
    expect(await screen.findByText("Project cancelled")).toBeInTheDocument();
    expect(screen.getByText(/৳45,600 refunded; 1 case opened/)).toBeInTheDocument();
    await waitFor(() => {
      expect(keys).toHaveLength(2);
    });
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);
    expect(bodies[1]).toEqual({ reason: REASON });
  });
});
