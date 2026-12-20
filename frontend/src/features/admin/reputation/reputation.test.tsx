/** Reputation tools (§13.5 screen 50; D279, D305): finding a developer (prompt, no match, a
 * retry, the results link to the breakdown); the breakdown with the paper's terms and "None yet",
 * the newcomer note or the no-profile note, the change log or its empty state; recalculating one
 * developer or everyone asks for an authenticator code when the step-up lapsed. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { AdminReputation } from "@/api/types";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";

import { ReputationPage, ReputationSearch } from "./AdminReputation";

const API = "https://testserver/api/v1";
const AT = "2026-12-05T06:00:00Z";
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "req_1" } }, { status });

const rep = (over: Partial<AdminReputation> = {}): AdminReputation =>
  ({
    developer_id: "u1",
    name: "Nadia Islam",
    reputation: { completed_projects: 3, distinct_clients: 2, is_newcomer: true },
    terms: [
      { parameter: "omega", name: "Reliability", symbol: "ω", equations: "Eq. 11", value: "0.82" },
      { parameter: "beta", name: "Review", symbol: "β", equations: "Eq. 14", value: null },
    ],
    log: [
      {
        at: AT,
        project_label: "Shop",
        change: {
          parameter: "omega",
          old: "0.80",
          new: "0.82",
          raw_new: "0.9",
          capped: true,
          reason: "Delivered on time.",
        },
      },
      {
        at: AT,
        project_label: "Blog",
        change: {
          parameter: "beta",
          old: "0.5",
          new: "0.6",
          raw_new: "0.6",
          capped: false,
          reason: "A good review.",
        },
      },
    ],
    ...over,
  }) as AdminReputation;

beforeEach(() => {
  server.use(
    http.get(
      `${API}/auth/csrf`,
      () => new HttpResponse(null, { headers: { "X-CSRF-Token": "t.s" } }),
    ),
  );
});

const search = (path = "/admin/reputation") =>
  renderRoutes(
    [
      { path: "/admin/reputation", element: <ReputationSearch /> },
      { path: "/admin/reputation/:userId", element: <p>breakdown</p> },
    ],
    path,
  );
const page = () =>
  renderRoutes(
    [{ path: "/admin/reputation/:userId", element: <ReputationPage /> }],
    "/admin/reputation/u1",
  );

describe("finding a developer", () => {
  it("prompts, lists matches that open the breakdown, says when none match, and retries", async () => {
    const user = userEvent.setup();
    let mode: "found" | "none" | "broken" = "found";
    const asked: string[] = [];
    server.use(
      http.get(`${API}/admin/users`, ({ request }) => {
        asked.push(new URL(request.url).search);
        if (mode === "broken") return refuse(500, "INTERNAL_ERROR", "x");
        return HttpResponse.json({
          items:
            mode === "found"
              ? [
                  {
                    id: "u1",
                    display_name: "Nadia Islam",
                    email: "nadia@example.com",
                    role: "DEVELOPER",
                    status: "ACTIVE",
                    phone: null,
                    created_at: AT,
                    last_seen_at: null,
                  },
                ]
              : [],
          next_cursor: null,
          total: mode === "found" ? 1 : 0,
        });
      }),
    );
    let view = search();
    expect(screen.getByText("Find a developer")).toBeInTheDocument();
    expect(asked).toEqual([]); // nothing is searched until there is a query
    view.unmount();

    view = search("/admin/reputation?q=nadia");
    await user.click(await screen.findByRole("link", { name: /Nadia Islam/ }));
    await expect.poll(() => view.router.state.location.pathname).toBe("/admin/reputation/u1");
    expect(asked[0]).toBe("?role=DEVELOPER&q=nadia");
    view.unmount();

    mode = "none";
    view = search("/admin/reputation?q=zzz");
    expect(await screen.findByText("No developer matches")).toBeInTheDocument();
    view.unmount();

    mode = "broken";
    search("/admin/reputation?q=x");
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("recalculates everyone after an authenticator code", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let stepUp = true;
    server.use(
      http.post(`${API}/admin/reputation/recalculate`, async ({ request }) => {
        if (stepUp) {
          stepUp = false;
          return refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code.");
        }
        bodies.push(await request.json());
        return HttpResponse.json({ job_id: "j1", status: "QUEUED" }, { status: 202 });
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
    );
    search();
    await user.click(screen.getByRole("button", { name: "Recalculate everyone" }));
    await user.click(await screen.findByRole("button", { name: "Start recalculation" }));
    const confirm = await screen.findByRole("button", { name: "Confirm and continue" });
    await user.keyboard("123456");
    await user.click(confirm);
    await expect.poll(() => screen.queryByRole("dialog")).toBeNull();
    expect(bodies).toEqual([{}]);
  });
});

describe("a developer's breakdown", () => {
  it("shows the terms, the newcomer note and the change log, and recalculates them", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let refused = true;
    server.use(
      http.get(`${API}/admin/reputation/u1`, () => HttpResponse.json(rep())),
      http.post(`${API}/admin/reputation/recalculate`, async ({ request }) => {
        if (refused) {
          refused = false;
          return refuse(409, "INVALID_STATE", "A recalculation is already running.");
        }
        bodies.push(await request.json());
        return HttpResponse.json({ job_id: "j1", status: "QUEUED" }, { status: 202 });
      }),
    );
    page();
    expect(await screen.findByRole("heading", { name: "Nadia Islam" })).toBeInTheDocument();
    expect(
      screen.getByText("3 completed projects for 2 clients; still a newcomer."),
    ).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Reputation parameters" });
    expect(within(table).getByText("ω")).toBeInTheDocument();
    expect(within(table).getByText("None yet")).toBeInTheDocument();
    expect(screen.getByText("(limited)")).toBeInTheDocument();
    expect(screen.getByText("Delivered on time.")).toBeInTheDocument();
    expect(screen.getAllByText("(limited)")).toHaveLength(1); // only the capped change

    await user.click(screen.getByRole("button", { name: "Recalculate" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Recalculate" }));
    expect(
      await within(dialog).findByText("A recalculation is already running."),
    ).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Recalculate" }));
    await expect.poll(() => bodies).toEqual([{ user_id: "u1" }]);
  });

  it("explains a developer without a profile or changes, and retries a failed load", async () => {
    const user = userEvent.setup();
    let broken = false;
    server.use(
      http.get(`${API}/admin/reputation/u1`, () =>
        broken
          ? refuse(500, "INTERNAL_ERROR", "x")
          : HttpResponse.json(
              rep({
                reputation: {
                  completed_projects: 1,
                  distinct_clients: 1,
                  is_newcomer: false,
                } as AdminReputation["reputation"],
                log: [],
              }),
            ),
      ),
    );
    let view = page();
    expect(await screen.findByText("1 completed projects for 1 clients.")).toBeInTheDocument();
    expect(screen.getByText("No changes yet: no completed project.")).toBeInTheDocument();
    view.unmount();
    server.use(
      http.get(`${API}/admin/reputation/u1`, () => HttpResponse.json(rep({ reputation: null }))),
    );
    view = page();
    expect(
      await screen.findByText("No public profile, so only the change log is shown."),
    ).toBeInTheDocument();
    view.unmount();
    broken = true;
    server.use(http.get(`${API}/admin/reputation/u1`, () => refuse(500, "INTERNAL_ERROR", "x")));
    page();
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
