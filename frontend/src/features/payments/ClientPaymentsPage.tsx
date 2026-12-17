/**
 * Client payments `/client/payments` (spec §13.5 #26; D183, D191, D193): the wallet with "Add
 * money", the milestones waiting for review, each running project's payments, and the wallet's
 * entries, newest first. Every amount and label comes from the server and `labels.ts`.
 */
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { useMyProjectsOverview } from "@/features/projects/api";
import { cn } from "@/lib/cn";
import { formatDateTime, formatMoney } from "@/lib/format";
import { useWalletLines } from "./api";
import { AwaitingApprovalCard } from "./AwaitingApprovalCard";
import { walletLineLabel } from "./labels";
import { WalletCard } from "./WalletCard";

function Entries() {
  const lines = useWalletLines();
  if (lines.isPending) return <Skeleton className="h-48 w-full" aria-busy="true" />;
  if (lines.isError) {
    return (
      <ErrorState
        title="Your wallet entries didn’t load"
        requestId={lines.error instanceof ApiError ? lines.error.requestId : null}
        onRetry={() => void lines.refetch()}
      />
    );
  }
  const items = lines.data.pages.flatMap((p) => p.items);
  if (items.length === 0) {
    return (
      <EmptyState
        title="No money moved yet"
        description="Add money to your wallet, then fund a project when you start it."
      />
    );
  }
  return (
    <>
      <ul className="divide-y divide-border">
        {items.map((l) => (
          <li key={l.id} className="flex items-start justify-between gap-4 py-3">
            <div className="min-w-0">
              <p className="text-body-sm font-medium text-text">
                {walletLineLabel(l.kind, { milestone: l.milestone_name, toClient: l.is_refund })}
              </p>
              <p className="truncate text-caption text-text-muted" data-volatile>
                {[l.project_title, formatDateTime(l.at)].filter(Boolean).join(", ")}
              </p>
            </div>
            <span
              className={cn(
                "shrink-0 tabular font-semibold",
                l.amount_paisa > 0 ? "text-success" : "text-text",
              )}
            >
              {l.amount_paisa > 0 ? "+" : ""}
              {formatMoney(l.amount_paisa)}
            </span>
          </li>
        ))}
      </ul>
      {lines.hasNextPage ? (
        <Button
          variant="outline"
          className="mt-3"
          loading={lines.isFetchingNextPage}
          onClick={() => void lines.fetchNextPage()}
        >
          Show more
        </Button>
      ) : null}
    </>
  );
}

function Projects() {
  const projects = useMyProjectsOverview();
  const live = (projects.data?.items ?? []).filter((p) =>
    ["IN_PROGRESS", "REVIEW_WINDOW", "COMPLETED"].includes(p.status),
  );
  if (projects.isPending) return <Skeleton className="h-24 w-full" aria-busy="true" />;
  if (live.length === 0) {
    return (
      <p className="px-5 text-body-sm text-text-muted">
        Projects show their payments here once they start.
      </p>
    );
  }
  return (
    <ul className="divide-y divide-border px-5">
      {live.map((p) => (
        <li key={p.id} className="flex items-center justify-between gap-4 py-3">
          <span className="min-w-0 truncate font-medium text-text">{p.title}</span>
          <Button variant="outline" size="sm" className="min-h-11 lg:min-h-9" asChild>
            <Link to={`/w/${p.id}/payments`}>Payments</Link>
          </Button>
        </li>
      ))}
    </ul>
  );
}

export default function ClientPaymentsPage() {
  return (
    <>
      <PageHeader
        title="Payments"
        description="Your simulated wallet, what is waiting for your review, and every payment."
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        {/* min-w-0: a long wallet line truncates instead of widening the column on phones */}
        <div className="min-w-0 space-y-6">
          <WalletCard />
          <Card className="p-5">
            <h2 className="mb-2 text-body font-semibold text-text">Wallet entries</h2>
            <Entries />
          </Card>
        </div>
        <div className="min-w-0 space-y-6">
          <AwaitingApprovalCard />
          <Card className="pb-5">
            <CardHeader title="Projects" description="Escrow, payouts and splits per project." />
            <div className="mt-3">
              <Projects />
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
