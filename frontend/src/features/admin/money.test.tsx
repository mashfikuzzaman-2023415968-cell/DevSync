/** Reputation, payments and formation runs on screen (§13.5 screens 50, 51, 46; D279): the
 * breakdown names the paper's terms; Recalculate asks for a code and retries once; the money
 * totals and the ledger check; a transaction's entries with signs and links; the runs list shows
 * what was verified and a run can be verified with a code. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { AdminReputation, AdminRunPage, LedgerTxnDetail, PaymentsSummary } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { RunList } from "./formation/AdminRuns";
import { PaymentsPage, TransactionPage } from "./payments/AdminPayments";
import { ReputationPage } from "./reputation/AdminReputation";

const API = "https://testserver/api/v1";
const DEV = "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const refuse = (status: number, code: string) =>
  HttpResponse.json({ error: { code, message: "x", request_id: "r" } }, { status });

describe("reputation tools", () => {
  const rep: AdminReputation = {
    developer_id: DEV,
    name: "Arif Hossain",
    reputation: null,
    terms: [
      { parameter: "beta", symbol: "β", name: "Quality", equations: "Eq. 5–9", value: "0.812" },
    ],
    log: [],
  };

  it("shows the paper's terms and recalculates with a code", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      csrf(),
      http.get(`${API}/admin/reputation/${DEV}`, () => HttpResponse.json(rep)),
      http.post(`${API}/admin/reputation/recalculate`, async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? refuse(403, "STEP_UP_REQUIRED")
          : HttpResponse.json(
              { job_id: "j1", type: "reputation.recalculate_one", status: "QUEUED" },
              { status: 202 },
            );
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
    );
    renderRoutes(
      [
        {
          path: "/admin/reputation/:userId",
          element: (
            <>
              <ReputationPage />
              <Toaster />
            </>
          ),
        },
      ],
      `/admin/reputation/${DEV}`,
    );
    expect(await screen.findByText("Eq. 5–9")).toBeInTheDocument();
    expect(screen.getByText("81")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Recalculate" }));
    await user.click(screen.getAllByRole("button", { name: "Recalculate" }).at(-1) as HTMLElement);
    const go = await screen.findByRole("button", { name: "Confirm and continue" });
    await user.keyboard("123456");
    await user.click(go);
    expect(await screen.findByText("Recalculation queued")).toBeInTheDocument();
    expect(bodies).toEqual([{ user_id: DEV }, { user_id: DEV }]);
  });
});

describe("payments", () => {
  const summary: PaymentsSummary = {
    balances: {
      USER: 1_200_000,
      ESCROW: 2_280_000,
      BONUS: 0,
      PLATFORM: 120_000,
      EXTERNAL: -3_600_000,
    },
    by_kind: [{ kind: "DEPOSIT", transactions: 3, volume_paisa: 3_600_000 }],
    latest_verify: { at: "2026-12-06T21:30:00Z", ok: true, counts: {}, mismatches: 0 },
  };

  it("shows where the money is, the check, and runs it on demand", async () => {
    const user = userEvent.setup();
    let ran = false;
    server.use(
      csrf(),
      http.get(`${API}/admin/payments/summary`, () => HttpResponse.json(summary)),
      http.get(`${API}/admin/ledger/transactions`, () =>
        HttpResponse.json({ items: [], next_cursor: null }),
      ),
      http.post(`${API}/admin/ledger/verify`, () => {
        ran = true;
        return HttpResponse.json({ queued: true }, { status: 202 });
      }),
    );
    renderRoutes(
      [
        {
          path: "/admin/payments",
          element: (
            <>
              <PaymentsPage />
              <Toaster />
            </>
          ),
        },
      ],
      "/admin/payments",
    );
    expect(await screen.findByText("All six invariants hold")).toBeInTheDocument();
    expect(screen.getByText("−৳36,000")).toBeInTheDocument();
    expect(screen.getByText("Money added")).toBeInTheDocument();
    expect(await screen.findByText("No transactions match")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByText("Ledger check queued")).toBeInTheDocument();
    expect(ran).toBe(true);
  });

  it("shows a transaction's entries with their signs and wallet links", async () => {
    const d: LedgerTxnDetail = {
      transaction: {
        id: "t1",
        kind: "DEPOSIT",
        reference_type: "user",
        reference_id: DEV,
        note: "",
        at: "2026-12-06T06:00:00Z",
        volume_paisa: 123_400,
      },
      balanced: true,
      entries: [
        {
          account_type: "EXTERNAL",
          label: "Outside DevSync (deposits)",
          user_id: null,
          project_id: null,
          milestone_id: null,
          amount_paisa: -123_400,
        },
        {
          account_type: "USER",
          label: "Wallet of Rahim Uddin",
          user_id: DEV,
          project_id: null,
          milestone_id: null,
          amount_paisa: 123_400,
        },
      ],
    };
    server.use(http.get(`${API}/admin/ledger/transactions/t1`, () => HttpResponse.json(d)));
    renderRoutes(
      [{ path: "/admin/payments/:transactionId", element: <TransactionPage /> }],
      "/admin/payments/t1",
    );
    expect(await screen.findByText("They add up to zero.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Wallet of Rahim Uddin" })).toHaveAttribute(
      "href",
      `/admin/users/${DEV}/wallet`,
    );
    expect(screen.getByText("−৳1,234")).toBeInTheDocument();
  });
});

describe("formation runs", () => {
  it("lists runs with what was verified", async () => {
    const page: AdminRunPage = {
      items: [
        {
          id: "r1",
          project_id: "p1",
          project_title: "Inventory dashboard",
          status: "SUCCEEDED",
          preset: "balanced",
          min_newcomers: 1,
          fitness: 0.8123,
          optimal: true,
          price_paisa: 9_000_000,
          created_at: "2026-12-05T06:00:00Z",
          finished_at: "2026-12-05T06:00:04Z",
          confirmed: true,
          runtime_ms: 4100,
          verified: true,
        },
      ],
      next_cursor: null,
    };
    server.use(http.get(`${API}/admin/formation-runs`, () => HttpResponse.json(page)));
    renderRoutes(
      [{ path: "/admin/formation-runs", element: <RunList /> }],
      "/admin/formation-runs",
    );
    expect((await screen.findAllByText("Reproduced")).length).toBeGreaterThan(0);
    expect(screen.getByText("0.812")).toBeInTheDocument();
    await waitFor(() => {
      expect(
        screen.getAllByRole("link", { name: /Open the run for Inventory dashboard/ }).length,
      ).toBeGreaterThan(0);
    });
  });
});
