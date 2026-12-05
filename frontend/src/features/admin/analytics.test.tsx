/** Fairness analytics and content on screen (§13.5 screens 52, 53; D280, D281): the real
 * figures with a table view and a simulation run; skills added; a question CSV checked, its
 * problems listed, then imported. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { FairnessAnalytics } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import AdminContent from "./content/AdminContent";
import AdminFairness from "./fairness/AdminFairness";

const API = "https://testserver/api/v1";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });

describe("fairness analytics", () => {
  const data: FairnessAnalytics = {
    date_from: "2026-09-08",
    date_to: "2026-12-06",
    snapshot: {
      days: 90,
      teams: 8,
      places: 21,
      newcomer_places: 7,
      newcomer_share: 0.3333,
      candidates: 40,
      gini: 0.6125,
    },
    baseline_newcomer_share: 0.3,
    selections: [
      { label: "No place", count: 24 },
      { label: "1 place", count: 10 },
      { label: "2 places", count: 4 },
      { label: "3 or more", count: 2 },
    ],
    cost_of_fairness: [{ label: "None", count: 5 }],
  };

  it("shows the share against the candidates', a table view and runs a simulation", async () => {
    const user = userEvent.setup();
    let started = false;
    server.use(
      csrf(),
      http.get(`${API}/admin/analytics/fairness`, () => HttpResponse.json(data)),
      http.get(`${API}/admin/analytics/simulations`, () => HttpResponse.json({ items: [] })),
      http.post(`${API}/admin/analytics/simulate`, () => {
        started = true;
        return HttpResponse.json(
          {
            id: "s1",
            job_id: "j1",
            params: { jobs: 300, seed: 2026 },
            result: null,
            created_at: "2026-12-06T06:00:00Z",
          },
          { status: 202 },
        );
      }),
    );
    renderRoutes(
      [
        {
          path: "/admin/fairness",
          element: (
            <>
              <AdminFairness />
              <Toaster />
            </>
          ),
        },
      ],
      "/admin/fairness",
    );
    expect(await screen.findByText("33.3 %")).toBeInTheDocument();
    expect(screen.getByText(/Against 30\.0 % of the candidates/)).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "View as a table" })[0] as HTMLElement);
    expect(screen.getByRole("table", { name: "Developers by places won" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Run simulation" }));
    expect(await screen.findByText("Simulation queued")).toBeInTheDocument();
    expect(started).toBe(true);
  });
});

describe("content", () => {
  it("checks a question CSV, lists its problems, then imports it", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      csrf(),
      http.get(`${API}/admin/skills`, () => HttpResponse.json([])),
      http.post(`${API}/admin/question-bank/import/preview`, () => {
        calls += 1;
        return HttpResponse.json(
          calls === 1
            ? {
                rows: 2,
                ok: false,
                imported: 0,
                problems: [{ row: 3, errors: ["options must be distinct"] }],
              }
            : { rows: 2, ok: true, imported: 0, problems: [] },
        );
      }),
      http.post(`${API}/admin/question-bank/import`, () =>
        HttpResponse.json({ rows: 2, ok: true, imported: 2, problems: [] }, { status: 201 }),
      ),
    );
    renderRoutes(
      [
        {
          path: "/admin/content",
          element: (
            <>
              <AdminContent />
              <Toaster />
            </>
          ),
        },
      ],
      "/admin/content",
    );
    await user.click(await screen.findByRole("tab", { name: "Question bank" }));
    const input = screen.getByLabelText("CSV file");
    await user.upload(input, new File(["skill,text\n"], "q.csv", { type: "text/csv" }));
    await user.click(screen.getByRole("button", { name: "Check the file" }));
    expect(await screen.findByText(/Line 3: options must be distinct/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import questions" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Check the file" }));
    expect(await screen.findByText("All 2 rows are fine")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Import questions" }));
    expect(await screen.findByText("2 questions imported")).toBeInTheDocument();
  });

  it("adds a skill", async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      csrf(),
      http.get(`${API}/admin/skills`, () => HttpResponse.json([])),
      http.post(`${API}/admin/skills`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(
          { id: "k1", name: "Rust", domain: "BACKEND", active: true, questions: 0, developers: 0 },
          { status: 201 },
        );
      }),
    );
    renderRoutes(
      [
        {
          path: "/admin/content",
          element: (
            <>
              <AdminContent />
              <Toaster />
            </>
          ),
        },
      ],
      "/admin/content",
    );
    await user.click(await screen.findByRole("button", { name: "Add skill" }));
    await user.type(screen.getByLabelText("Name"), "Rust");
    await user.click(screen.getAllByRole("button", { name: "Add skill" }).at(-1) as HTMLElement);
    await waitFor(() => {
      expect(body).toEqual({ name: "Rust", domain: "BACKEND" });
    });
  });
});
