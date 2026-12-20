/**
 * Earnings `/dev/earnings` (spec §13.5 #17; D191, D216): what is in your wallet, an estimate of
 * what funded milestones will pay you, this month's total, and your payments with date filters
 * and a CSV download. You only ever see your own amounts.
 */
import { Download } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { API_BASE, ApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Badge, Card, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState, PageHeader, StatCard } from "@/components/ui/Feedback";
import { Field } from "@/components/ui/Field";
import { formatDate, formatMoney } from "@/lib/format";
import { earningsQuery, useEarnings, type EarningsFilters } from "./api";
import { earningCaseLabel } from "./labels";

export default function EarningsPage() {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const backwards = Boolean(from && to && from > to);
  const filters: EarningsFilters = backwards
    ? {}
    : { ...(from ? { from } : {}), ...(to ? { to } : {}) };
  const q = useEarnings(filters);
  const first = q.data?.pages[0];
  const history = q.data?.pages.flatMap((p) => p.history) ?? [];

  return (
    <>
      <PageHeader
        title="Earnings"
        description="Your payments for milestones, the rewards on top, and what funded work will pay."
        action={
          <Button
            variant="outline"
            icon={<Download className="size-5" aria-hidden="true" />}
            asChild
          >
            <a href={`${API_BASE}/me/earnings.csv${earningsQuery(filters)}`} download>
              Download CSV
            </a>
          </Button>
        }
      />
      {q.isPending ? (
        <Skeleton className="h-28 w-full rounded-lg" aria-busy="true" />
      ) : q.isError ? (
        <Card>
          <ErrorState
            title="Your earnings didn’t load"
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      ) : first ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <StatCard
            label="Available in your wallet"
            value={first.available_paisa}
            format={formatMoney}
          />
          <StatCard
            label="Pending"
            value={first.pending_paisa}
            format={formatMoney}
            hint="An estimate from funded milestones, before any reward or reduction."
          />
          <StatCard label="Earned this month" value={first.month_paisa} format={formatMoney} />
        </div>
      ) : null}

      <Card className="mt-6 p-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <h2 className="text-body font-semibold text-text">Payments</h2>
          <div className="grid grid-cols-2 gap-3 sm:w-96">
            <Field
              label="From"
              type="date"
              value={from}
              onChange={(e) => {
                setFrom(e.target.value);
              }}
            />
            <Field
              label="To"
              type="date"
              value={to}
              onChange={(e) => {
                setTo(e.target.value);
              }}
              error={backwards ? "Pick a day on or after the start." : undefined}
            />
          </div>
        </div>
        <div className="mt-4">
          {q.isPending ? (
            <Skeleton className="h-40 w-full" aria-busy="true" />
          ) : history.length === 0 ? (
            <EmptyState
              title={from || to ? "No payments in these dates" : "No payments yet"}
              description="When a client approves a milestone you worked on, your payment shows here."
              action={
                <Button variant="outline" asChild>
                  <Link to="/dev/projects">My projects</Link>
                </Button>
              }
            />
          ) : (
            <ul className="divide-y divide-border">
              {history.map((h) => (
                <li
                  key={h.id}
                  className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0">
                    <Link
                      to={`/w/${h.project_id}/payments?milestone=${h.milestone_id}`}
                      className="font-medium text-primary underline-offset-4 hover:underline"
                    >
                      {h.milestone_name}
                    </Link>
                    <p className="truncate text-body-sm text-text-muted">
                      {h.project_title}, <span data-volatile>{formatDate(h.at)}</span>
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <Badge
                      tone={
                        h.case === "REWARD"
                          ? "success"
                          : h.case === "PENALTY"
                            ? "warning"
                            : "neutral"
                      }
                    >
                      {earningCaseLabel(h.case)}
                    </Badge>
                    <span className="text-right tabular">
                      <span className="font-semibold text-text">{formatMoney(h.total_paisa)}</span>
                      {h.reward_paisa > 0 ? (
                        <span className="block text-caption text-text-muted">
                          includes {formatMoney(h.reward_paisa)} reward
                        </span>
                      ) : null}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {q.hasNextPage ? (
            <Button
              variant="outline"
              className="mt-3"
              loading={q.isFetchingNextPage}
              onClick={() => void q.fetchNextPage()}
            >
              Show more
            </Button>
          ) : null}
        </div>
      </Card>
    </>
  );
}
