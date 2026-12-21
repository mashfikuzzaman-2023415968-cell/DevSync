/**
 * Who was paid what for a milestone, and why (spec §13.5 screen 37; D181, D188, D199). The client
 * sees every member's payment, reward and policy; a member sees their own in full and only a
 * teammate's share and outcome (the server already left the amounts out). Each row has one plain
 * sentence of why; "Policy details" opens the paper's numbers for the curious (§13.10).
 */
import type { PayoutForClient, PayoutForMember, PolicyDetails } from "@/api/types";
import { Badge } from "@/components/ui/Display";
import { payoutCaseLabel } from "@/features/payments/labels";
import { floorDecimalPaisa, formatBp, shortDecimal } from "@/features/payments/parse";
import { formatMoney } from "@/lib/format";

type Payout = PayoutForClient | PayoutForMember;

const REASONS: Record<string, string> = {
  REWARD:
    "On time, with a high rating and few revisions: paid in full plus a reward from the bonus pool.",
  AT_OR_ABOVE_MEDIAN: "Paid in full. No reward: the bid was at or above the market price.",
  NO_MARKET_PRICE: "Paid in full. No reward: there was no market price for this role.",
  NO_BONUS_POOL: "Paid in full. The client didn’t fund a bonus pool, so there are no rewards.",
  REWARD_TOO_SMALL: "Paid in full. The reward came to less than one paisa.",
  FIXED_PRICE: "Paid in full. A change order is paid at its agreed price.",
  POOL_USED_UP: "Paid in full. The bonus pool was used up by earlier rewards.",
  LATE: "Paid in full. No reward: the milestone was finished after its planned date.",
  QUALITY:
    "Paid less: the rating and the revisions put the quality below the bar. The rest went back to the client.",
};

export function payoutReason(policy: PolicyDetails | null | undefined): string | null {
  return policy ? (REASONS[policy.reason] ?? null) : null;
}

function tone(c: Payout["case"]): "success" | "neutral" | "warning" {
  return c === "REWARD" ? "success" : c === "PENALTY" ? "warning" : "neutral";
}

function PolicyDetailsBlock({ policy }: { policy: PolicyDetails }) {
  const rows: [string, string][] = [
    ["Rating", `${String(policy.rating)} of 5`],
    ["Revisions", String(policy.revisions)],
    ["On time", policy.on_time ? "Yes" : "No"],
    ["Quality gap q", shortDecimal(policy.q)],
    ["Eq. 21 branch", String(policy.branch)],
    // u is Eq. 22 in exact paisa; it is shown floored to the paisa, as it is paid (§9.12.1).
    ["Reward u", formatMoney(floorDecimalPaisa(policy.u) ?? 0)],
  ];
  if (policy.epsilon) rows.push(["Reduction ε", shortDecimal(policy.epsilon)]);
  if (policy.v_paisa !== null) rows.push(["Market value V", formatMoney(policy.v_paisa)]);
  if (policy.c_reward_paisa !== null)
    rows.push(["Claimed cost c", formatMoney(policy.c_reward_paisa)]);
  if (policy.scaled) rows.push(["Scaled to the pool", "Yes"]);
  return (
    <details className="mt-2 text-caption">
      <summary className="inline-flex min-h-11 cursor-pointer items-center text-body-sm font-medium text-primary lg:min-h-9">
        Policy details
      </summary>
      <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-md bg-surface-2 p-3">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-text-muted">{k}</dt>
            <dd className="break-all font-mono text-text">{v}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

export function PayoutBreakdown({ payouts }: { payouts: Payout[] }) {
  if (payouts.length === 0) return null;
  return (
    <ul aria-label="Payouts" className="divide-y divide-border">
      {payouts.map((p) => {
        const you = "is_you" in p && p.is_you;
        const paid = p.paid_paisa ?? null;
        const reward = p.reward_paisa ?? 0;
        const why = payoutReason(p.policy);
        return (
          <li key={`${p.milestone_id}-${p.member_id}`} className="py-3 first:pt-0 last:pb-0">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <span className="font-medium text-text">
                {p.name}
                {you ? <span className="text-text-muted"> (you)</span> : null}
              </span>
              <span className="text-body-sm text-text-muted tabular">
                {formatBp(p.share_bp)}% share
              </span>
              <Badge tone={tone(p.case)}>{payoutCaseLabel(p.case)}</Badge>
              {paid !== null ? (
                <span className="ml-auto text-right tabular font-semibold text-text">
                  {formatMoney(paid + reward)}
                </span>
              ) : null}
            </div>
            {paid !== null ? (
              <p className="mt-1 text-body-sm text-text-muted tabular">
                {formatMoney(paid)} payment
                {reward > 0 ? ` + ${formatMoney(reward)} reward` : ""}
                {paid < p.base_paisa ? ` (of ${formatMoney(p.base_paisa)})` : ""}
              </p>
            ) : null}
            {why ? <p className="mt-1 text-body-sm text-text">{why}</p> : null}
            {p.policy ? <PolicyDetailsBlock policy={p.policy} /> : null}
          </li>
        );
      })}
    </ul>
  );
}
