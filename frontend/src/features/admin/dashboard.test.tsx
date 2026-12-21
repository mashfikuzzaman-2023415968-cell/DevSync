/** The admin dashboard (§13.5 screen 43; D280): the counts link to their queues, the developer
 * split is a bar with a legend and a table view, the fairness figures explain themselves, and
 * the loading-free empty and error states read well. */
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { AdminDashboard } from "@/api/types";
import { OVERVIEW } from "@/test/disputes";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import AdminHome from "./AdminHome";

const API = "https://testserver/api/v1";
const data = (over: Partial<AdminDashboard> = {}): AdminDashboard => ({
  counts: {
    clients: 12,
    developers: 48,
    admins: 2,
    suspended: 1,
    projects_open_for_bids: 4,
    projects_active: 6,
    projects_completed: 9,
    open_disputes: 1,
    open_flags: 2,
    open_alerts: 0,
  },
  workers: { newcomers: 30, experienced: 18, threshold: 3 },
  fairness: {
    days: 90,
    teams: 8,
    places: 21,
    newcomer_places: 7,
    newcomer_share: 0.3333,
    candidates: 40,
    gini: 0.6125,
  },
  alerts: [
    {
      id: "a1",
      type: "ledger.mismatch",
      severity: "HIGH",
      message: "Escrow balance differs from the ledger.",
      created_at: "2026-12-05T05:00:00Z",
    },
  ],
  as_of: "2026-12-05T06:00:00Z",
  ...over,
});
const show = () => {
  server.use(http.get(`${API}/admin/disputes/overview`, () => HttpResponse.json(OVERVIEW)));
  return renderRoutes([{ path: "/admin", element: <AdminHome /> }], "/admin");
};

describe("the admin dashboard", () => {
  it("links the counts, splits the developers and explains fairness", async () => {
    const user = userEvent.setup();
    server.use(http.get(`${API}/admin/dashboard`, () => HttpResponse.json(data())));
    show();
    expect(await screen.findByRole("link", { name: "Open disputes: 1" })).toHaveAttribute(
      "href",
      "/admin/disputes?status=OPEN",
    );
    expect(screen.getByRole("link", { name: "Open flags: 2" })).toHaveAttribute(
      "href",
      "/admin/flags",
    );
    // The dispute overview (§25.6.7) loads on its own.
    expect(await screen.findByRole("link", { name: "Unassigned: 2" })).toHaveAttribute(
      "href",
      "/admin/disputes?show=UNASSIGNED",
    );
    expect(screen.getByText("12 clients, 48 developers, 1 suspended")).toBeInTheDocument();
    expect(screen.getByTestId("workers-bar").children).toHaveLength(2);
    expect(screen.getByText("(62.5 %)", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("33.3 %")).toBeInTheDocument();
    expect(screen.getByText("0.61")).toBeInTheDocument();
    expect(screen.getByText("7 of 21 places went to newcomers.")).toBeInTheDocument();
    expect(screen.getByText("Escrow balance differs from the ledger.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "View as a table" }));
    expect(
      screen.getByRole("table", { name: "Active developers by experience" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "37.5 %" })).toBeInTheDocument();
  });

  it("says when there is nothing to measure, and offers a retry on an error", async () => {
    server.use(
      http.get(`${API}/admin/dashboard`, () =>
        HttpResponse.json(
          data({
            fairness: {
              days: 90,
              teams: 0,
              places: 0,
              newcomer_places: 0,
              newcomer_share: null,
              candidates: 0,
              gini: null,
            },
            alerts: [],
          }),
        ),
      ),
    );
    const first = show();
    expect(await screen.findByText(/nothing to measure yet/)).toBeInTheDocument();
    expect(screen.getByText("Nothing needs a look right now.")).toBeInTheDocument();
    first.unmount();
    server.use(
      http.get(`${API}/admin/dashboard`, () =>
        HttpResponse.json(
          { error: { code: "INTERNAL_ERROR", message: "x", request_id: "r" } },
          { status: 500 },
        ),
      ),
    );
    show();
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
