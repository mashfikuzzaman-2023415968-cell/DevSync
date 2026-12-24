/** The payment timeline (screen 63, §25.5.6): every amount, submission, approval, payment and
 * refund in order, with the ledger transaction of each movement. A member sees their own money. */
import { ApiError } from "@/api/client";
import type { PaymentEvent } from "@/api/types";
import { Card, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState } from "@/components/ui/Feedback";
import { usePaymentTimeline } from "@/features/agreement/api";
import { formatDateTime, formatMoney } from "@/lib/format";

export const EVENT_LABEL: Record<PaymentEvent["kind"], string> = {
  AGREED: "Amount agreed",
  FUNDED: "Funded",
  BONUS_FUNDED: "Bonus pool funded",
  SUBMITTED: "Work submitted",
  CHANGES_REQUESTED: "Changes requested",
  APPROVED: "Approved",
  AUTO_APPROVED: "Approved automatically",
  FROZEN: "Money held for a dispute",
  DISPUTE_DECIDED: "Dispute decided",
  RELEASED: "Paid to the team",
  PAID_TO_YOU: "Paid to you",
  REWARD: "Reward paid from the bonus pool",
  REFUNDED: "Returned to the client",
  BONUS_RETURNED: "Unused bonus pool returned",
};

function detail(e: PaymentEvent): string {
  const parts = [e.milestone_name ?? "The project"];
  if (e.round) parts.push(`round ${String(e.round)}`);
  if (e.agreement_version) parts.push(`agreement version ${String(e.agreement_version)}`);
  return parts.join(", ");
}

export function PaymentTimeline({ projectId }: { projectId: string }) {
  const q = usePaymentTimeline(projectId, true);
  if (q.isPending) {
    return (
      <div aria-busy="true" aria-label="Loading the payment timeline">
        <Skeleton className="h-64 w-full rounded-xl" />
      </div>
    );
  }
  if (q.isError) {
    return (
      <Card>
        <ErrorState
          title="The payment timeline didn’t load"
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  }
  if (q.data.items.length === 0) {
    return (
      <Card>
        <EmptyState
          title="No payments yet"
          description="Payments to you appear here as soon as a milestone is approved."
        />
      </Card>
    );
  }
  return (
    <Card className="px-5">
      <ol className="divide-y divide-border">
        {q.data.items.map((e, i) => (
          <li key={i} className="grid gap-x-6 gap-y-1 py-4 sm:grid-cols-[11rem_minmax(0,1fr)_auto]">
            <time dateTime={e.at} className="text-body-sm tabular text-text-muted" data-volatile>
              {formatDateTime(e.at)}
            </time>
            <div className="min-w-0 [overflow-wrap:anywhere]">
              <p className="text-body-sm font-medium text-text">{EVENT_LABEL[e.kind]}</p>
              <p className="text-body-sm text-text-muted">{detail(e)}</p>
              {e.transaction_ref ? (
                <p className="text-caption text-text-muted">
                  Transaction{" "}
                  <span className="font-mono" data-volatile>
                    {e.transaction_ref}
                  </span>
                </p>
              ) : null}
            </div>
            <p className="text-body-sm font-medium tabular text-text">
              {typeof e.amount_paisa === "number" ? formatMoney(e.amount_paisa) : ""}
            </p>
          </li>
        ))}
      </ol>
    </Card>
  );
}
