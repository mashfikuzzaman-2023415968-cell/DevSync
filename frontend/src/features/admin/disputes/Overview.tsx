/** The dispute dashboard (§25.6.7, policy 14.1–14.3): what waits, for whom, and how long cases
 * take; and the appeals waiting for a senior admin. Each count opens the queue it counts. */
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { ErrorState } from "@/components/ui/Feedback";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { useAppealQueue, useDisputeOverview } from "@/features/disputes/api";
import { disputeCategoryLabel } from "@/features/disputes/labels";
import type { DisputeCategory, DisputeOverview } from "@/api/types";
import { formatDate, formatMoney } from "@/lib/format";

const QUEUE = "/admin/disputes";

function days(value: number | null): string {
  return value === null ? "No data yet" : `${value.toFixed(1)} days`;
}

function Count({ label, value, to }: { label: string; value: number; to?: string }) {
  const inside = (
    <>
      <span className="block text-body-sm text-text-muted">{label}</span>
      <span className="tabular mt-1 block text-h3 font-semibold text-text">
        {value.toLocaleString("en-IN")}
      </span>
    </>
  );
  return to ? (
    <Link
      to={to}
      aria-label={`${label}: ${String(value)}`}
      className="block min-h-11 rounded-md px-3 py-2 hover:bg-surface-2"
    >
      {inside}
    </Link>
  ) : (
    <div className="px-3 py-2">{inside}</div>
  );
}

function Counts({ o }: { o: DisputeOverview }) {
  return (
    <div className="p-2">
      <div className="grid grid-cols-2 gap-1 sm:grid-cols-3 lg:grid-cols-6">
        <Count label="Open" value={o.open} to={`${QUEUE}?status=OPEN`} />
        <Count label="Waiting for a side" value={o.pending_responses} />
        <Count
          label="Under investigation"
          value={o.under_investigation}
          to={`${QUEUE}?status=UNDER_REVIEW`}
        />
        <Count label="Appeal stage" value={o.awaiting_appeal} />
        <Count label="Resolved, 30 days" value={o.resolved_30_days} />
        <Count label="All cases" value={o.total} to={QUEUE} />
        <Count label="Yours" value={o.mine} to={`${QUEUE}?show=MINE`} />
        <Count label="Unassigned" value={o.unassigned} to={`${QUEUE}?show=UNASSIGNED`} />
        <Count label="Senior review" value={o.senior_review} to={`${QUEUE}?show=SENIOR_REVIEW`} />
        <Count label="Overdue" value={o.overdue} to={`${QUEUE}?show=OVERDUE`} />
      </div>
      <p className="px-3 pb-2 pt-3 text-body-sm text-text-muted">
        Time to a result over the last 90 days: average {days(o.average_days)}, median{" "}
        {days(o.median_days)}. Resolved in all: {o.resolved_total.toLocaleString("en-IN")}.
      </p>
    </div>
  );
}

export function DisputeOverviewCard() {
  const q = useDisputeOverview();
  return (
    <Card>
      <CardHeader title="Dispute overview" />
      {q.isPending ? (
        <Skeleton className="m-5 h-32" />
      ) : q.isError ? (
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      ) : (
        <Counts o={q.data} />
      )}
    </Card>
  );
}

/** Nothing is shown while no appeal waits: the queue below is the page's work. */
export function Appeals() {
  const pager = usePager("appeals");
  const q = useAppealQueue(pager.cursor);
  if (q.isPending) return <Skeleton className="h-24" />;
  if (q.isError) {
    return (
      <Card>
        <ErrorState
          title="The appeals didn’t load"
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  }
  if (q.data.items.length === 0 && pager.cursor === null) return null;
  return (
    <Card>
      <CardHeader
        title="Appeals waiting"
        description="A senior admin who had no part in the decision reviews each one."
      />
      <ul className="divide-y divide-border">
        {q.data.items.map((a) => (
          <li key={a.id}>
            <Link
              to={`/admin/disputes/${a.dispute_id}`}
              aria-label={`Open the appeal by ${a.appellant} on ${a.project_title}`}
              className="flex min-h-11 flex-wrap items-center justify-between gap-2 px-5 py-3 hover:bg-surface-2"
            >
              <span className="min-w-0">
                <span className="block font-medium text-text">{a.project_title}</span>
                <span className="block text-body-sm text-text-muted" data-volatile>
                  {disputeCategoryLabel(a.category as DisputeCategory)}, appeal by {a.appellant},
                  filed {formatDate(a.created_at)}
                  {a.amount_paisa ? `, ${formatMoney(a.amount_paisa)} held` : ""}
                </span>
                {a.conflict ? (
                  <span className="block text-body-sm text-text-muted">{a.conflict}</span>
                ) : null}
              </span>
              <Badge tone={a.reviewer ? "info" : "warning"}>
                {a.reviewer ? `With ${a.reviewer}` : "Nobody yet"}
              </Badge>
            </Link>
          </li>
        ))}
      </ul>
      <Pagination
        pager={pager}
        nextCursor={q.data.next_cursor}
        total={q.data.total}
        noun="appeal"
      />
    </Card>
  );
}
