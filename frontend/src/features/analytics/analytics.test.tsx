/** Client Analytics (screen 28; D231): the four states, the numbers in plain words and the
 * chart's table view. */
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse, type JsonBodyType } from "msw";
import { describe, expect, it } from "vitest";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import ClientAnalyticsPage, { percent, ratingWords } from "./ClientAnalyticsPage";

const API = "https://testserver/api/v1";
const data = (projects: unknown[]) => ({
  projects, started_projects: projects.length, completed_projects: 1, on_time_rate: "0.8333",
  spent_paisa: 12_600_000, budget_paisa: 12_000_000, revisions_per_milestone: "0.1667",
  my_rating: { new_client: false, rating_display: "4.32", completed_projects: 1 },
}); // prettier-ignore
const project = {
  project_id: "p1", title: "Inventory dashboard", status: "COMPLETED", budget_paisa: 12_000_000,
  spent_paisa: 12_600_000, milestones: 6, milestones_finished: 6, milestones_on_time: 5,
  revisions: 1, average_rating: "4.50", completed_at: "2026-12-01T06:00:00Z",
}; // prettier-ignore

function show(body: JsonBodyType, status = 200) {
  server.use(http.get(`${API}/me/client-analytics`, () => HttpResponse.json(body, { status })));
  renderRoutes([{ path: "/client/analytics", element: <ClientAnalyticsPage /> }], "/client/analytics");
} // prettier-ignore

describe("ClientAnalyticsPage", () => {
  it("shows the numbers and the ratings chart, with a table view", async () => {
    show(data([project]));
    expect(await screen.findByText("Milestones on time")).toBeInTheDocument();
    expect(screen.getByText(/5 of 6 finished milestones on time/)).toBeInTheDocument();
    expect(screen.getByText("Developers rate you 4.3 out of 5.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "View as table" }));
    expect(screen.getByRole("table")).toHaveTextContent("4.5 of 5");
  });

  it("invites a client without started projects", async () => {
    show(data([]));
    expect(await screen.findByText("No started projects yet")).toBeInTheDocument();
  });

  it("shows the error state", async () => {
    show({ error: { code: "INTERNAL_ERROR", message: "x" } }, 500);
    expect(await screen.findByText("Analytics didn’t load")).toBeInTheDocument();
  });

  it("words rates and the rating", () => {
    expect(percent("0.8333")).toBe("83%");
    expect(percent(null)).toBe("—");
    expect(ratingWords({ new_client: true, rating_display: null, completed_projects: 0 })).toMatch(
      /New client/,
    );
  });
});
