/** Payments (§13.5 screen 51; D190, D279): balances by where the money sits with signed amounts,
 * the latest ledger check (clean, problems with a link to the alerts, or not run yet) and "Run
 * now"; totals by kind; the ledger search with its empty state and rows that open a transaction;
 * a transaction's entries link to the wallet or project and say whether they balance; a wallet's
 * lines or its empty state; every load offers a retry. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { AdminWallet, LedgerTxn, LedgerTxnDetail, PaymentsSummary } from "@/api/types";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";

import { PaymentsPage, TransactionPage, WalletPage } from "./AdminPayments";

const API = "https://testserver/api/v1";
const AT = "2026-12-05T06:00:00Z";
const broken = () =>
  HttpResponse.json(
    { error: { code: "INTERNAL_ERROR", message: "x", request_id: "req_1" } },
    { status: 500 },
  );

const summary = (over: Partial<PaymentsSummary> = {}): PaymentsSummary => ({
  balances: {
    USER: 1_500_000,
    ESCROW: 500_000,
    PLATFORM: 100_000,
    EXTERNAL: -2_100_000,
    FUTURE: 0,
  },
  by_kind: [
    { kind: "DEPOSIT", transactions: 1200, volume_paisa: 2_100_000 },
    { kind: "SOMETHING_NEW", transactions: 1, volume_paisa: 100 },
  ],
  latest_verify: { at: AT, ok: true, mismatches: 0, counts: {} },
  ...over,
});
const txn: LedgerTxn = {
  id: "t1",
  kind: "DEPOSIT",
  at: AT,
  note: "bKash sandbox",
  volume_paisa: 500_000,
  reference_id: null,
  reference_type: "deposit",
};

beforeEach(() => {
  server.use(
    http.get(
      `${API}/auth/csrf`,
      () => new HttpResponse(null, { headers: { "X-CSRF-Token": "t.s" } }),
    ),
  );
});

const payments = (path = "/admin/payments") =>
  renderRoutes(
    [
      { path: "/admin/payments", element: <PaymentsPage /> },
      { path: "/admin/payments/:transactionId", element: <p>transaction</p> },
    ],
    path,
  );

describe("the payments overview", () => {
  it("shows balances, a clean check, totals by kind, and queues a check", async () => {
    const user = userEvent.setup();
    let runs = 0;
    server.use(
      http.get(`${API}/admin/payments/summary`, () => HttpResponse.json(summary())),
      http.get(`${API}/admin/ledger/transactions`, () =>
        HttpResponse.json({ items: [txn], next_cursor: null }),
      ),
      http.post(`${API}/admin/ledger/verify`, () => {
        runs += 1;
        return HttpResponse.json({ queued: true }, { status: 202 });
      }),
    );
    const { router } = payments();
    expect(await screen.findByText("All six invariants hold")).toBeInTheDocument();
    expect(screen.getByText("Wallets")).toBeInTheDocument();
    expect(screen.getByText("FUTURE")).toBeInTheDocument(); // an account type without a label
    expect(screen.getByText("−৳21,000")).toBeInTheDocument();
    const byKind = screen.getByRole("table", { name: "Ledger transactions by kind" });
    expect(within(byKind).getByText("1,200")).toBeInTheDocument();
    expect(within(byKind).getByText("SOMETHING_NEW")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Run now" }));
    await expect.poll(() => runs).toBe(1);

    await user.click(
      (await screen.findAllByRole("link", { name: /Open the money added of/ })).at(
        0,
      ) as HTMLElement,
    );
    await expect.poll(() => router.state.location.pathname).toBe("/admin/payments/t1");
  });

  it("reports problems with a link to the alerts, or a check not run yet", async () => {
    let verify: PaymentsSummary["latest_verify"] = { at: AT, ok: false, mismatches: 1, counts: {} };
    server.use(
      http.get(`${API}/admin/payments/summary`, () =>
        HttpResponse.json(summary({ latest_verify: verify })),
      ),
      http.get(`${API}/admin/ledger/transactions`, () =>
        HttpResponse.json({ items: [], next_cursor: null }),
      ),
    );
    let view = payments();
    expect(await screen.findByText("1 problem found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See the alerts" })).toHaveAttribute(
      "href",
      "/admin/alerts?type=ledger.balance",
    );
    expect(await screen.findByText("No transactions match")).toBeInTheDocument();
    view.unmount();
    verify = { at: AT, ok: false, mismatches: 3, counts: {} };
    view = payments();
    expect(await screen.findByText("3 problems found")).toBeInTheDocument();
    view.unmount();
    verify = null;
    payments();
    expect(await screen.findByText("Not run yet. It runs every night.")).toBeInTheDocument();
  });

  it("sends the filters to the ledger search and retries failed loads", async () => {
    const user = userEvent.setup();
    const asked: string[] = [];
    server.use(
      http.get(`${API}/admin/payments/summary`, () => broken()),
      http.get(`${API}/admin/ledger/transactions`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return broken();
      }),
    );
    payments("/admin/payments?kind=DEPOSIT");
    await expect.poll(() => screen.queryAllByRole("button", { name: "Try again" }).length).toBe(2);
    expect(asked[0]).toBe("?kind=DEPOSIT");
    await user.click(screen.getAllByRole("button", { name: "Try again" }).at(1) as HTMLElement);
    await expect.poll(() => asked.length).toBe(2);
  });
});

describe("a transaction and a wallet", () => {
  const detail = (over: Partial<LedgerTxnDetail> = {}): LedgerTxnDetail => ({
    transaction: txn,
    balanced: true,
    entries: [
      {
        label: "Nadia’s wallet",
        account_type: "USER",
        amount_paisa: 500_000,
        user_id: "u1",
        project_id: null,
        milestone_id: null,
      },
      {
        label: "Shop bonus pool",
        account_type: "BONUS",
        amount_paisa: -200_000,
        user_id: null,
        project_id: "p1",
        milestone_id: null,
      },
      {
        label: "Outside DevSync",
        account_type: "EXTERNAL",
        amount_paisa: -300_000,
        user_id: null,
        project_id: null,
        milestone_id: null,
      },
    ],
    ...over,
  });
  const showTxn = () =>
    renderRoutes(
      [{ path: "/admin/payments/:transactionId", element: <TransactionPage /> }],
      "/admin/payments/t1",
    );

  it("lists the entries with links to whose account each is", async () => {
    server.use(http.get(`${API}/admin/ledger/transactions/t1`, () => HttpResponse.json(detail())));
    const view = showTxn();
    expect(await screen.findByRole("heading", { name: "Money added" })).toBeInTheDocument();
    expect(screen.getByText(/: bKash sandbox\.$/)).toBeInTheDocument();
    expect(screen.getByText("They add up to zero.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Nadia’s wallet" })).toHaveAttribute(
      "href",
      "/admin/users/u1/wallet",
    );
    expect(screen.getByRole("link", { name: "Shop bonus pool" })).toHaveAttribute(
      "href",
      "/admin/projects/p1",
    );
    expect(screen.queryByRole("link", { name: "Outside DevSync" })).toBeNull();
    expect(screen.getByText("−৳2,000")).toBeInTheDocument();
    view.unmount();
    server.use(
      http.get(`${API}/admin/ledger/transactions/t1`, () =>
        HttpResponse.json(detail({ balanced: false, transaction: { ...txn, note: "" } })),
      ),
    );
    showTxn();
    expect(await screen.findByText(/They don’t add up to zero/)).toBeInTheDocument();
  });

  it("shows a wallet's lines or says nothing moved, and retries failed loads", async () => {
    const user = userEvent.setup();
    let wallet: AdminWallet | null = {
      user_id: "u1",
      name: "Nadia",
      balance_paisa: 300_000,
      lines: [
        { transaction_id: "t1", kind: "DEPOSIT", amount_paisa: 500_000, at: AT, note: "" },
        { transaction_id: "t2", kind: "ESCROW_FUND", amount_paisa: -200_000, at: AT, note: "" },
      ],
    };
    server.use(
      http.get(`${API}/admin/users/u1/wallet`, () =>
        wallet ? HttpResponse.json(wallet) : broken(),
      ),
      http.get(`${API}/admin/ledger/transactions/t1`, () => broken()),
    );
    const showWallet = () =>
      renderRoutes(
        [{ path: "/admin/users/:userId/wallet", element: <WalletPage /> }],
        "/admin/users/u1/wallet",
      );
    let view = showWallet();
    expect(await screen.findByRole("heading", { name: "Nadia’s wallet" })).toBeInTheDocument();
    expect(screen.getByText("Balance ৳3,000. The latest 50 lines.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Money added/ })).toHaveAttribute(
      "href",
      "/admin/payments/t1",
    );
    expect(screen.getByText("−৳2,000")).toBeInTheDocument();
    view.unmount();
    wallet = { ...wallet, lines: [] };
    view = showWallet();
    expect(await screen.findByText("No money has moved through this wallet.")).toBeInTheDocument();
    view.unmount();
    wallet = null;
    view = showWallet();
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    view.unmount();
    showTxn();
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
