/** The money screens and parts (spec §13.5 #17, #26, #32, #37; D183–D199, D217): the escrow path,
 * stars by keyboard, countdowns on the server's clock, the split total, payouts shaped by role,
 * the deposit dialog (limits, paisa, one Idempotency-Key per intent), and the Milestones and
 * Payments tabs — buttons exactly where the server's flags allow, the fund shortfall, a review
 * that needs a rating, `?milestone=` focus — plus Earnings and the client's Payments page. */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { Countdown, serverNow, timeLeftWords } from "@/components/Countdown";
import { EscrowTimeline, stagesFor } from "@/components/EscrowTimeline";
import { PayoutBreakdown } from "@/components/PayoutBreakdown";
import { RatingStars } from "@/components/RatingStars";
import { SplitEditor } from "@/components/SplitEditor";
import { Toaster } from "@/components/ui/Toaster";
import MilestonesTab from "@/features/workspace/MilestonesTab";
import PaymentsTab from "@/features/workspace/PaymentsTab";
import WorkspaceLayout from "@/features/workspace/WorkspaceLayout";
import {
  clientPayments,
  clientPayout,
  memberPayments,
  memberPayout,
  milestoneMoney,
  SERVER_TIME,
  splitView,
} from "@/test/money";
import type { Payments } from "@/api/types";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import ClientPaymentsPage from "./ClientPaymentsPage";
import EarningsPage from "./EarningsPage";
import { DepositDialog } from "./WalletCard";

const API = "https://testserver/api/v1";
const PID = "7a0f6b2c-1d3e-4f5a-8b6c-9d0e1f2a3b4c";
const PLAN_DAYS = 10; // a named constant: the motion lint forbids numeric `duration:` literals

/** The i-th element, failing the test (not the type checker) when it is missing. */
function nth<T>(list: T[], i: number): T {
  const item = list[i];
  if (item === undefined) throw new Error(`no element ${String(i)}`);
  return item;
}

const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });

const teamOf = (view: "member" | "client") => ({
  project_id: PID, project_title: "Inventory dashboard", project_status: "IN_PROGRESS",
  project_version: 3, team_id: "t", team_status: "ACTIVE", lead_member_id: "m1", view,
  members: [{ id: "m1", developer_id: "d1", developer_name: "Arif Hossain", slot_id: "s1",
    slot_label: "React developer", status: "ACTIVE", is_lead: true, is_newcomer: false,
    competency: 0.7, teamwork: 0.6, hours_per_week: 20, joined_at: null, invitation: null,
    is_you: view === "member" }],
  my_member_id: "m1", lead_change_requests: [],
  ...(view === "client" ? { recommendation: null, can_choose_lead: false, can_start: false,
                            start_blockers: [], removal_requests: [], repair: null } : {}),
}); // prettier-ignore

const plan = {
  baseline_version: 1, duration: PLAN_DAYS, deadline_days: 30, exceeds_deadline: false, edges: [],
  critical_paths: [["Inventory API"]],
  nodes: [{ key: "a", name: "Inventory API", es: 0, ef: 10, ls: 0, lf: 10, slack: 0,
            critical: true, share_bp: 2000 }],
  forecast: null,
}; // prettier-ignore

function workspace(
  view: "member" | "client",
  tab: "milestones" | "payments",
  payments: Payments,
  query = "",
) {
  server.use(
    csrf(),
    http.get(`${API}/projects/${PID}/team`, () => HttpResponse.json(teamOf(view))),
    http.get(`${API}/projects/${PID}/plan`, () => HttpResponse.json(plan)),
    http.get(`${API}/projects/${PID}/payments`, () => HttpResponse.json(payments)),
  );
  return renderRoutes(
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
          { path: tab, element: tab === "milestones" ? <MilestonesTab /> : <PaymentsTab /> },
        ],
      },
    ],
    `/w/${PID}/${tab}${query}`,
  );
}

// --------------------------------------------------------------------------- parts

describe("EscrowTimeline", () => {
  it("marks the current step and ends a frozen escrow early", () => {
    const { rerender } = render(<EscrowTimeline stage="IN_REVIEW" />);
    const steps = screen.getAllByRole("listitem");
    expect(steps.map((s) => s.textContent)).toEqual(["Not funded", "Funded", "In review", "Paid"]);
    expect(steps[2]).toHaveAttribute("aria-current", "step");
    rerender(<EscrowTimeline stage="FROZEN" />);
    expect(screen.getByRole("list", { name: "Payment: Frozen" })).toBeInTheDocument();
    expect(stagesFor("REFUNDED")).toEqual(["NOT_FUNDED", "FUNDED", "REFUNDED"]);
  });
});

describe("RatingStars", () => {
  it("is a radio group the keyboard can drive", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<RatingStars value={3} onChange={onChange} />);
    const three = screen.getByRole("radio", { name: "3 stars" });
    expect(three).toBeChecked();
    three.focus();
    await user.keyboard("{ArrowRight}");
    expect(onChange).toHaveBeenLastCalledWith(4);
    await user.click(screen.getByRole("radio", { name: "1 star" }));
    expect(onChange).toHaveBeenLastCalledWith(1);
  });

  it("reads out a read-only rating", () => {
    render(<RatingStars value={5} readOnly />);
    expect(screen.getByRole("img", { name: "5 stars" })).toBeInTheDocument();
  });
});

describe("Countdown", () => {
  it("words the time left", () => {
    expect(timeLeftWords(7 * 86_400_000 - 60_000)).toBe("6 days 23 h");
    expect(timeLeftWords(86_400_000)).toBe("1 day 0 h");
    expect(timeLeftWords(5 * 3_600_000 + 12 * 60_000)).toBe("5 h 12 min");
    expect(timeLeftWords(45_000)).toBe("45 s");
    expect(timeLeftWords(0)).toBe("now");
  });

  it("runs on the server's clock, not the device's", () => {
    // 10 s after the response arrived, the server's clock reads server_time + 10 s.
    expect(serverNow(SERVER_TIME, 1000, 11_000)).toBe(new Date(SERVER_TIME).getTime() + 10_000);
    render(<Countdown deadline="2026-12-06T06:00:00Z" serverTime={SERVER_TIME} />);
    expect(
      screen.getByText(/Approves automatically in 7 days 0 h|6 days 23 h/),
    ).toBeInTheDocument();
  });

  it("calls back once when the deadline has passed", () => {
    const onExpire = vi.fn();
    render(
      <Countdown deadline="2026-11-29T05:00:00Z" serverTime={SERVER_TIME} onExpire={onExpire} />,
    );
    expect(screen.getByText("Due now")).toBeInTheDocument();
    expect(onExpire).toHaveBeenCalledTimes(1);
  });
});

describe("SplitEditor", () => {
  const members = splitView().members;

  it("needs exactly 100 % and sends basis points", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<SplitEditor members={members} submitLabel="Propose split" onSubmit={onSubmit} />);
    const boxes = screen.getAllByRole("textbox");
    const [arif, nusrat] = [nth(boxes, 0), nth(boxes, 1)];
    expect(screen.getByText(/Total 100%/)).toBeInTheDocument();
    await user.clear(arif);
    await user.type(arif, "66.67");
    expect(screen.getByText(/Total 116.67% \(16.67% too much\)/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Propose split" })).toBeDisabled();
    await user.clear(nusrat);
    await user.type(nusrat, "33.33");
    await user.click(screen.getByRole("button", { name: "Propose split" }));
    expect(onSubmit).toHaveBeenCalledWith({ m1: 6667, m2: 3333 });
  });

  it("refuses what isn't a percentage and restores the suggestion", async () => {
    const user = userEvent.setup();
    render(<SplitEditor members={members} submitLabel="Propose split" onSubmit={vi.fn()} />);
    const arif = nth(screen.getAllByRole("textbox"), 0);
    await user.clear(arif);
    await user.type(arif, "12.345");
    expect(screen.getByText("0 to 100, two decimals")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Propose split" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Use the suggestion" }));
    expect(arif).toHaveValue("50");
    expect(screen.getByRole("button", { name: "Propose split" })).toBeEnabled();
  });
});

describe("PayoutBreakdown", () => {
  it("shows the client every amount, the why and the policy details", () => {
    render(<PayoutBreakdown payouts={[clientPayout()]} />);
    expect(screen.getByText("৳14,438.54")).toBeInTheDocument(); // 13,680 + 758.54
    expect(screen.getByText(/৳13,680 payment \+ ৳758.54 reward/)).toBeInTheDocument();
    expect(screen.getByText(/paid in full plus a reward/)).toBeInTheDocument();
    expect(screen.getByText("Policy details")).toBeInTheDocument();
  });

  it("shows a member a teammate's share and outcome only", () => {
    render(
      <PayoutBreakdown
        payouts={[
          memberPayout({ member_id: "m1", name: "Arif Hossain", is_you: true, paid_paisa: 1_368_000,
                         reward_paisa: 0, adjustment_paisa: 0, case: "BASE",
                         policy: { ...clientPayout().policy, case: "BASE", reason: "LATE" } }),
          memberPayout(),
        ]} // prettier-ignore
      />,
    );
    const rows = screen.getAllByRole("listitem");
    expect(within(nth(rows, 0)).getByText("৳13,680")).toBeInTheDocument();
    expect(within(nth(rows, 0)).getByText(/finished after its planned date/)).toBeInTheDocument();
    expect(within(nth(rows, 1)).queryByText(/৳/)).not.toBeInTheDocument();
    expect(within(nth(rows, 1)).getByText("Paid in full")).toBeInTheDocument();
    expect(within(nth(rows, 1)).queryByText("Policy details")).not.toBeInTheDocument();
  });
});

describe("DepositDialog", () => {
  it("checks the limits, sends paisa and keeps one key per intent", async () => {
    const user = userEvent.setup();
    const keys: string[] = [];
    const bodies: unknown[] = [];
    let fail = true;
    server.use(
      csrf(),
      http.post(`${API}/wallet/deposit`, async ({ request }) => {
        keys.push(request.headers.get("Idempotency-Key") ?? "");
        bodies.push(await request.json());
        if (fail) {
          fail = false;
          return HttpResponse.json(
            { error: { code: "SERVICE_UNAVAILABLE", message: "Try again." } },
            { status: 503 },
          );
        }
        return HttpResponse.json({ balance_paisa: 150_050, can_deposit: true }, { status: 201 });
      }),
    );
    const onOpenChange = vi.fn();
    renderRoutes(
      [{ path: "/", element: <><DepositDialog open onOpenChange={onOpenChange} /><Toaster /></> }],
      "/",
    ); // prettier-ignore
    const field = screen.getByLabelText("Amount (৳)");
    await user.type(field, "50");
    await user.click(screen.getByRole("button", { name: "Add money" }));
    expect(screen.getByText("Add at least ৳100.")).toBeInTheDocument();
    await user.clear(field);
    await user.type(field, "1,500.50");
    expect(screen.getByText("৳1,500.50 will be added.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add money" }));
    expect(await screen.findByText("Try again.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add money" }));
    await waitFor(() => {
      expect(onOpenChange).toHaveBeenCalledWith(false);
    });
    expect(bodies).toEqual([{ amount_paisa: 150_050 }, { amount_paisa: 150_050 }]);
    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(keys[1]).toBe(keys[0]); // the retry of one intent reuses its key
    expect(await screen.findByText("Money added")).toBeInTheDocument();
  });
});

// --------------------------------------------------------------------------- Milestones tab

describe("MilestonesTab", () => {
  it("shows Fund only with the flag and the shortfall when the wallet is short", async () => {
    const user = userEvent.setup();
    server.use(
      http.post(`${API}/milestones/a/escrow/fund`, () =>
        HttpResponse.json(
          {
            error: {
              code: "INSUFFICIENT_FUNDS",
              message: "Not enough money.",
              shortfall_paisa: 400_000,
            },
          },
          { status: 409 },
        ),
      ),
    );
    const unfunded = milestoneMoney({
      status: "PLANNED", escrow_status: "UNFUNDED", payment_stage: "NOT_FUNDED", is_quote: true,
      waiting_for_funding: true, can_fund: true,
    }); // prettier-ignore
    workspace("client", "milestones", clientPayments([unfunded], { wallet_paisa: 2_000_000 }));
    expect(await screen.findByText("Waiting for funding")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Fund escrow" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("৳24,000", { selector: "dd" })).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Fund ৳24,000" }));
    expect(await within(dialog).findByText(/Your wallet is ৳4,000 short/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Add money" }));
    expect(await screen.findByLabelText("Amount (৳)")).toHaveValue("4000");
  });

  it("lets the lead submit and nobody else", async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      http.post(`${API}/milestones/a/submissions`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({}, { status: 201 });
      }),
    );
    workspace("member", "milestones", memberPayments([milestoneMoney({ can_submit: true })]));
    await user.click(await screen.findByRole("button", { name: "Submit milestone" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Submit milestone" }));
    expect(within(dialog).getByText("Describe what was delivered.")).toBeInTheDocument();
    await user.type(
      within(dialog).getByLabelText(/What was delivered/),
      "Stock screens and the alert.",
    );
    await user.click(within(dialog).getByRole("button", { name: "Submit milestone" }));
    await waitFor(() => {
      expect(body).toEqual({ description: "Stock screens and the alert.", evidence_ids: [] });
    });
    expect(await screen.findByText("Milestone submitted")).toBeInTheDocument();
  });

  it("asks the client for a rating before releasing payment", async () => {
    const user = userEvent.setup();
    const sent: { body?: unknown; key?: string | null } = {};
    server.use(
      http.post(`${API}/submissions/s1/approve`, async ({ request }) => {
        sent.body = await request.json();
        sent.key = request.headers.get("Idempotency-Key");
        return HttpResponse.json({ held: false });
      }),
    );
    const inReview = milestoneMoney({
      status: "SUBMITTED", payment_stage: "IN_REVIEW", can_review: true, can_request_changes: true, can_open_dispute: true,
      submission: { id: "s1", round: 2, submitted_at: "2026-11-28T06:00:00Z",
                    auto_approve_at: "2026-12-05T06:00:00Z" },
    }); // prettier-ignore
    workspace("client", "milestones", clientPayments([inReview]));
    expect(await screen.findByText(/Approves automatically in 6 days/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve and release payment" }));
    expect(screen.getByText("Choose a rating from 1 to 5 stars.")).toBeInTheDocument();
    expect(sent.body).toBeUndefined();
    await user.click(screen.getByRole("radio", { name: "5 stars" }));
    await user.click(screen.getByRole("button", { name: "Approve and release payment" }));
    await waitFor(() => {
      expect(sent.body).toEqual({ rating: 5 });
    });
    expect(sent.key).toMatch(/^[0-9a-f-]{36}$/);
    expect(await screen.findByText("Payment released")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Request changes" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open dispute" })).toBeInTheDocument();
  });

  it("shows a frozen escrow and focuses ?milestone=", async () => {
    const frozen = milestoneMoney({
      status: "SUBMITTED", escrow_status: "FROZEN", payment_stage: "FROZEN",
      frozen_reason: "Objection to the split",
    }); // prettier-ignore
    workspace("member", "milestones", memberPayments([frozen]), "?milestone=a");
    expect(await screen.findByText("The escrow is frozen")).toBeInTheDocument();
    await waitFor(() => {
      expect(document.getElementById("milestone-a")).toHaveFocus();
    });
    expect(screen.queryByRole("button", { name: /Fund|Submit|Approve/ })).not.toBeInTheDocument();
  });

  it("shows the tab as usual for another project's milestone", async () => {
    workspace("member", "milestones", memberPayments([milestoneMoney()]), "?milestone=elsewhere");
    expect(await screen.findByRole("heading", { name: "Inventory API" })).toBeInTheDocument();
    expect(document.getElementById("milestone-a")).not.toHaveFocus();
  });
});

// --------------------------------------------------------------------------- Payments tab

describe("PaymentsTab", () => {
  it("shows a member their payouts and lets them agree to the split", async () => {
    const user = userEvent.setup();
    let agreed: string | null = null;
    server.use(
      http.get(
        `${API}/milestones/a/split`,
        () =>
        HttpResponse.json(
          splitView({ split_id: "sp", status: "PROPOSED", version: 2, can_agree: true,
                      can_object: true, deadline_at: "2026-11-30T06:00:00Z",
                      members: splitView().members.map((m) => ({ ...m, share_bp: 5000 })) }),
        ), // prettier-ignore
      ),
      http.post(`${API}/splits/sp/agree`, ({ request }) => {
        agreed = request.headers.get("If-Match");
        return HttpResponse.json(splitView());
      }),
    );
    workspace("member", "payments", memberPayments([milestoneMoney()]));
    expect(await screen.findByText("Waiting for agreement")).toBeInTheDocument();
    expect(screen.getByText(/Agreed by silence in 1 day 0 h/)).toBeInTheDocument();
    expect(screen.queryByText("Your wallet")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Agree to split" }));
    await waitFor(() => {
      expect(agreed).toBe("2");
    });
    expect(screen.getByRole("button", { name: "Object to split" })).toBeInTheDocument();
  });

  it("shows the client the fees, the wallet and every payout", async () => {
    const paid = milestoneMoney({
      status: "PAID",
      escrow_status: "RELEASED",
      payment_stage: "PAID",
    });
    server.use(http.get(`${API}/milestones/a/split`, () => HttpResponse.json(splitView())));
    workspace("client", "payments", clientPayments([paid], { payouts: [clientPayout()] }));
    expect(await screen.findByText("Platform fees paid")).toBeInTheDocument();
    expect(screen.getByText("Your wallet")).toBeInTheDocument();
    expect(screen.getByText("Arif Hossain")).toBeInTheDocument();
    expect(screen.getByText(/৳24,000 with the ৳1,200 fee/)).toBeInTheDocument();
  });
});

// --------------------------------------------------------------------------- pages

describe("EarningsPage", () => {
  it("shows your totals, payments and a CSV link with the filters", async () => {
    const user = userEvent.setup();
    const asked: string[] = [];
    server.use(
      http.get(`${API}/me/earnings`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json({
          available_paisa: 1_215_854, pending_paisa: 912_000, pending_is_estimate: true,
          month_paisa: 1_215_854, next_cursor: null,
          history: [{ id: "x", project_id: PID, project_title: "Inventory dashboard",
            milestone_id: "a", milestone_name: "Requirements", case: "REWARD", paid_paisa: 1_140_000,
            reward_paisa: 75_854, total_paisa: 1_215_854, at: "2026-11-29T06:00:00Z" }],
        }); // prettier-ignore
      }),
    );
    renderRoutes([{ path: "/", element: <EarningsPage /> }], "/");
    expect(await screen.findByRole("link", { name: "Requirements" })).toHaveAttribute(
      "href",
      `/w/${PID}/payments?milestone=a`,
    );
    expect(screen.getByText("includes ৳758.54 reward")).toBeInTheDocument();
    await user.type(screen.getByLabelText("From"), "2026-11-01");
    await waitFor(() => {
      expect(asked.at(-1)).toBe("?from=2026-11-01");
    });
    expect(screen.getByRole("link", { name: /Download CSV/ })).toHaveAttribute(
      "href",
      "/api/v1/me/earnings.csv?from=2026-11-01",
    );
    await user.type(screen.getByLabelText("To"), "2026-10-01");
    expect(screen.getByText("Pick a day on or after the start.")).toBeInTheDocument();
  });

  it("explains an empty history", async () => {
    server.use(
      http.get(
        `${API}/me/earnings`,
        () =>
        HttpResponse.json({ available_paisa: 0, pending_paisa: 0, pending_is_estimate: true,
                            month_paisa: 0, history: [], next_cursor: null }), // prettier-ignore
      ),
    );
    renderRoutes([{ path: "/", element: <EarningsPage /> }], "/");
    expect(await screen.findByText("No payments yet")).toBeInTheDocument();
  });
});

describe("ClientPaymentsPage", () => {
  it("shows the wallet, its entries and what awaits review", async () => {
    server.use(
      http.get(`${API}/wallet`, () =>
        HttpResponse.json({ balance_paisa: 5_000_000, can_deposit: true }),
      ),
      http.get(
        `${API}/wallet/transactions`,
        () =>
        HttpResponse.json({ next_cursor: null, items: [
          { id: "1", kind: "DEPOSIT", amount_paisa: 5_000_000, is_refund: false, project_id: null,
            project_title: null, milestone_id: null, milestone_name: null, at: SERVER_TIME },
          { id: "2", kind: "RELEASE", amount_paisa: 120_000, is_refund: true, project_id: PID,
            project_title: "Inventory dashboard", milestone_id: "a", milestone_name: "API", at: SERVER_TIME },
        ] }), // prettier-ignore
      ),
      http.get(
        `${API}/me/awaiting-approval`,
        () =>
        HttpResponse.json({ server_time: SERVER_TIME, items: [
          { project_id: PID, project_title: "Inventory dashboard", milestone_id: "a",
            milestone_name: "UI design", round: 1, auto_approve_at: "2026-12-06T06:00:00Z" },
        ] }), // prettier-ignore
      ),
      http.get(`${API}/projects`, () => HttpResponse.json({ items: [], next_cursor: null })),
    );
    renderRoutes([{ path: "/", element: <ClientPaymentsPage /> }], "/");
    expect((await screen.findAllByText("৳50,000"))[0]).toBeInTheDocument();
    expect((await screen.findAllByText("Refund after a reduced payment"))[0]).toBeInTheDocument();
    expect((await screen.findAllByRole("link", { name: "UI design" }))[0]).toHaveAttribute(
      "href",
      `/w/${PID}/milestones?milestone=a`,
    );
  });
});
