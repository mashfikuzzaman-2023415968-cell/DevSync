/**
 * Payments tab `/w/:projectId/payments` (spec §13.5 #37; D181, D187, D188, D191, D199, D217): the
 * project's money for whoever is looking. The client sees the escrow totals, the fees they paid,
 * the bonus pool and every payout with its policy; a member sees the escrows, their own payouts in
 * full and a teammate's share and outcome only. Each live milestone shows its contribution split
 * with the caller's actions. `?milestone=<id>` scrolls to that milestone.
 */
import { useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import type { MilestoneMoney, Payments, PaymentsForClient } from "@/api/types";
import { EscrowTimeline } from "@/components/EscrowTimeline";
import { PayoutBreakdown } from "@/components/PayoutBreakdown";
import { Button } from "@/components/ui/Button";
import { Card, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState } from "@/components/ui/Feedback";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { usePayments } from "@/features/payments/api";
import { milestoneLabel } from "@/features/payments/labels";
import { formatBp } from "@/features/payments/parse";
import { PaymentTimeline } from "@/features/payments/PaymentTimeline";
import { SplitPanel } from "@/features/payments/SplitPanel";
import { formatMoney } from "@/lib/format";
import { useWorkspace } from "./context";

type PaymentsView = "milestones" | "timeline";

/** Milestones whose split is still being worked out (the panel loads only for these). */
const SPLIT_LIVE = new Set([
  "FUNDED",
  "ACTIVE",
  "SUBMITTED",
  "CHANGES_REQUESTED",
  "APPROVED",
  "AUTO_APPROVED",
  "DISPUTED",
]);

function isClientView(p: Payments): p is PaymentsForClient {
  return "wallet_paisa" in p;
}

function Totals({ p }: { p: Payments }) {
  const held = p.milestones
    .filter((m) => m.escrow_status === "FUNDED" || m.escrow_status === "FROZEN")
    .reduce((s, m) => s + m.amount_paisa, 0);
  const fees = p.milestones.filter((m) => !m.is_quote).reduce((s, m) => s + m.fee_paisa, 0);
  const rows: [string, string][] = [
    ["Budget", formatMoney(p.budget_paisa)],
    ["Held in escrow now", formatMoney(held)],
  ];
  // Members see the pool's funded amount only (D220): what is left would show a teammate's reward.
  const left = p.bonus_pool.remaining_paisa;
  rows.push(
    left === null || left === undefined
      ? ["Bonus pool funded", formatMoney(p.bonus_pool.funded_paisa)]
      : ["Bonus pool left", formatMoney(left)],
  );
  if (isClientView(p)) {
    rows.push(["Platform fees paid", formatMoney(fees)]);
    const rewards = p.bonus_pool.rewards_paisa ?? 0;
    if (rewards > 0) rows.push(["Rewards from the pool", formatMoney(rewards)]);
    if (p.wallet_paisa !== null) rows.push(["Your wallet", formatMoney(p.wallet_paisa)]);
  }
  return (
    <Card className="p-5">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt className="text-body-sm text-text-muted">{k}</dt>
            <dd className="mt-1 text-h4 font-semibold tabular text-text">{v}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function MilestoneMoneyCard({
  m,
  p,
  projectId,
  showSplit,
}: {
  m: MilestoneMoney;
  p: Payments;
  projectId: string;
  showSplit: boolean;
}) {
  const payouts = (p.payouts ?? []).filter((x) => x.milestone_id === m.milestone_id);
  const client = isClientView(p);
  return (
    <Card
      id={`payments-${m.milestone_id}`}
      tabIndex={-1}
      className="scroll-mt-24 space-y-4 p-5 outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-medium text-text">{m.name}</h3>
        <span className="text-body-sm text-text-muted">
          {milestoneLabel(m.status, m.waiting_for_funding)}
        </span>
        <span className="ml-auto text-body-sm tabular text-text-muted">
          {m.change_order
            ? "Change order at its own price"
            : `${formatBp(m.share_bp)}% of the budget`}
        </span>
      </div>
      <EscrowTimeline stage={m.payment_stage} />
      <p className="text-body-sm text-text tabular">
        {m.is_quote ? "Funding it will hold " : "Escrow "}
        {formatMoney(m.amount_paisa)}
        {client ? ` (${formatMoney(m.gross_paisa)} with the ${formatMoney(m.fee_paisa)} fee)` : ""}
        {m.frozen_reason ? `. Frozen: ${m.frozen_reason}.` : "."}
      </p>
      {payouts.length > 0 ? (
        <div>
          <h4 className="mb-2 text-body font-medium text-text">Payouts</h4>
          <PayoutBreakdown payouts={payouts} />
        </div>
      ) : null}
      {showSplit && SPLIT_LIVE.has(m.status) ? (
        <SplitPanel projectId={projectId} milestoneId={m.milestone_id} />
      ) : null}
    </Card>
  );
}

export default function PaymentsTab() {
  const ws = useWorkspace();
  const payments = usePayments(ws.projectId);
  const [params, setParams] = useSearchParams();
  const view: PaymentsView = params.get("view") === "timeline" ? "timeline" : "milestones";
  const focusId = params.get("milestone");
  const focused = useRef<string | null>(null);
  useEffect(() => {
    if (!payments.isSuccess || !focusId || focused.current === focusId) return;
    const el = document.getElementById(`payments-${focusId}`);
    if (!el) return;
    focused.current = focusId;
    el.scrollIntoView({ block: "start" });
    el.focus({ preventScroll: true });
  }, [payments.isSuccess, focusId]);

  if (payments.isPending) return <Skeleton className="h-64 w-full rounded-xl" aria-busy="true" />;
  if (payments.isError) {
    return (
      <Card>
        <ErrorState
          title="Payments didn’t load"
          requestId={payments.error instanceof ApiError ? payments.error.requestId : null}
          onRetry={() => void payments.refetch()}
        />
      </Card>
    );
  }
  const p = payments.data;
  if (p.milestones.length === 0) {
    return (
      <Card>
        <EmptyState
          title="No milestones yet"
          description="Payments appear here once the plan has milestones."
        />
      </Card>
    );
  }
  return (
    <div className="space-y-4">
      <Totals p={p} />
      {isClientView(p) && p.wallet_paisa !== null ? (
        <div className="flex justify-end">
          <Button variant="outline" asChild>
            <Link to="/client/payments">Wallet and all payments</Link>
          </Button>
        </div>
      ) : null}
      <SegmentedControl<PaymentsView>
        label="Payments view"
        value={view}
        onChange={(v) => {
          setParams(v === "timeline" ? { view: v } : {}, { replace: true });
        }}
        segments={[
          { value: "milestones", label: "Milestones" },
          { value: "timeline", label: "Timeline" },
        ]}
      />
      {view === "timeline" ? (
        <>
          <h2 className="sr-only">Payment timeline</h2>
          <PaymentTimeline projectId={ws.projectId} />
        </>
      ) : (
        <>
          <h2 className="sr-only">Milestones</h2>
          <ul className="space-y-3">
            {p.milestones.map((m) => (
              <li key={m.milestone_id}>
                <MilestoneMoneyCard m={m} p={p} projectId={ws.projectId} showSplit={ws.started} />
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
