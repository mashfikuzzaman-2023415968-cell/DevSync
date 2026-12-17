/** Fairness analytics (§13.5 screen 52, §19 E3; D280): the last 90 days by default or the URL's
 * days; the newcomer share against picking at random and the Gini ("None" when nothing was
 * formed); each chart switches to a table; the simulation list compares DevSync with top-rated,
 * says when a run hasn't finished, and "Run simulation" queues 300 jobs or says why it didn't. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { FairnessAnalytics, Simulation } from "@/api/types";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";

import AdminFairness from "./AdminFairness";

const API = "https://testserver/api/v1";
const AT = "2026-12-05T06:00:00Z";
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "req_1" } }, { status });

const analytics = (over: Partial<FairnessAnalytics> = {}): FairnessAnalytics => ({
  date_from: "2026-09-07",
  date_to: "2026-12-05",
  baseline_newcomer_share: 0.25,
  snapshot: {
    teams: 12,
    places: 40,
    candidates: 160,
    newcomer_places: 12,
    newcomer_share: 0.3,
    gini: 0.41,
    days: 90,
  },
  selections: [
    { label: "0 places", count: 1200 },
    { label: "1 place", count: 30 },
  ],
  cost_of_fairness: [{ label: "0–1 %", count: 9 }],
  ...over,
});
const simulation: Simulation = {
  id: "s1",
  job_id: "j1",
  created_at: AT,
  params: { jobs: 300, seed: 2026 },
  result: {
    devsync: { newcomer_share: 0.31, gini: 0.38, mean_fitness: 0.712, mean_latent: 0.655 },
    top_rated: { newcomer_share: 0.02, mean_fitness: 0.74 },
  },
};

beforeEach(() => {
  server.use(
    http.get(
      `${API}/auth/csrf`,
      () => new HttpResponse(null, { headers: { "X-CSRF-Token": "t.s" } }),
    ),
  );
});

const show = (path = "/admin/fairness") =>
  renderRoutes([{ path: "/admin/fairness", element: <AdminFairness /> }], path);

describe("fairness analytics", () => {
  it("shows the shares and Gini for the URL's days, and each chart as a table", async () => {
    const user = userEvent.setup();
    const asked: string[] = [];
    server.use(
      http.get(`${API}/admin/analytics/fairness`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json(analytics());
      }),
      http.get(`${API}/admin/analytics/simulations`, () => HttpResponse.json({ items: [] })),
    );
    show("/admin/fairness?from=2026-09-07&to=2026-12-05");
    expect(await screen.findByText("30.0 %")).toBeInTheDocument();
    expect(asked[0]).toBe("?from=2026-09-07&to=2026-12-05");
    expect(
      screen.getByText(
        /12 teams formed from 2026-09-07 to 2026-12-05, 40 places, 160 candidates\./,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/Against 25\.0 % of the candidates/)).toBeInTheDocument();
    expect(screen.getByText("0.41")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Developers by places won" })).toBeInTheDocument();
    expect(await screen.findByText("No simulation yet.")).toBeInTheDocument();

    await user.click(
      screen.getAllByRole("button", { name: "View as a table" }).at(0) as HTMLElement,
    );
    const table = screen.getByRole("table", { name: "Developers by places won" });
    expect(within(table).getByText("1,200")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "View as a chart" }));
    expect(screen.queryByRole("table", { name: "Developers by places won" })).toBeNull();
  });

  it("says None when nothing was formed and asks for the last 90 days by default", async () => {
    const asked: string[] = [];
    server.use(
      http.get(`${API}/admin/analytics/fairness`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json(
          analytics({
            baseline_newcomer_share: null,
            snapshot: {
              teams: 1,
              places: 0,
              candidates: 0,
              newcomer_places: 0,
              newcomer_share: null,
              gini: null,
              days: 90,
            },
            selections: [],
            cost_of_fairness: [],
          }),
        );
      }),
      http.get(`${API}/admin/analytics/simulations`, () => HttpResponse.json({ items: [] })),
    );
    show();
    expect(await screen.findByText(/1 team formed/)).toBeInTheDocument();
    expect(screen.getAllByText("None")).toHaveLength(2);
    expect(screen.getByText(/Against None of the candidates/)).toBeInTheDocument();
    expect(asked[0]).toMatch(/^\?from=\d{4}-\d{2}-\d{2}&to=\d{4}-\d{2}-\d{2}$/);
  });

  it("compares a finished simulation, notes an unfinished one, and queues or refuses a run", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let refused = true;
    server.use(
      http.get(`${API}/admin/analytics/fairness`, () => HttpResponse.json(analytics())),
      http.get(`${API}/admin/analytics/simulations`, () =>
        HttpResponse.json({ items: [simulation, { ...simulation, id: "s2", result: null }] }),
      ),
      http.post(`${API}/admin/analytics/simulate`, async ({ request }) => {
        if (refused) {
          refused = false;
          return refuse(409, "INVALID_STATE", "A simulation is already running.");
        }
        bodies.push(await request.json());
        return HttpResponse.json({ ...simulation, id: "s3", result: null }, { status: 202 });
      }),
    );
    show();
    const compare = (await screen.findAllByRole("table", { name: "DevSync against top-rated" })).at(
      0,
    ) as HTMLElement;
    const devsync = within(compare).getByRole("row", { name: /DevSync/ });
    expect(within(devsync).getByText("31.0 %")).toBeInTheDocument();
    expect(within(devsync).getByText("0.712")).toBeInTheDocument();
    const top = within(compare).getByRole("row", { name: /Top-rated/ });
    expect(within(top).getByText("0.00")).toBeInTheDocument(); // no Gini reported
    expect(within(top).getByText("0.000")).toBeInTheDocument(); // no true quality reported
    expect(screen.getByText("Running, or it didn’t finish.")).toBeInTheDocument();
    expect(screen.getAllByText(/300 simulated jobs, seed 2026/)).toHaveLength(2);

    await user.click(screen.getByRole("button", { name: "Run simulation" }));
    expect(await screen.findByText("A simulation is already running.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Run simulation" }));
    await expect.poll(() => bodies).toEqual([{ jobs: 300, seed: 2026 }]);
  });

  it("retries the analytics and the simulations when they fail", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      http.get(`${API}/admin/analytics/fairness`, () => refuse(500, "INTERNAL_ERROR", "x")),
      http.get(`${API}/admin/analytics/simulations`, () => {
        calls += 1;
        return refuse(500, "INTERNAL_ERROR", "x");
      }),
    );
    show();
    await expect.poll(() => screen.queryAllByRole("button", { name: "Try again" }).length).toBe(2);
    await user.click(screen.getAllByRole("button", { name: "Try again" }).at(1) as HTMLElement);
    await expect.poll(() => calls).toBe(2);
  });
});
