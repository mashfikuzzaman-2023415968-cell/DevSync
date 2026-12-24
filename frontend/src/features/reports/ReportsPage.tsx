/** Your reports (§25.8): what you reported and what happened, in general terms only. */
import { Flag } from "lucide-react";
import { ApiError } from "@/api/client";
import type { MyReport } from "@/api/types";
import { Badge, Card, Skeleton, type Tone } from "@/components/ui/Display";
import { EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { formatDateTime } from "@/lib/format";
import { useMyReports } from "./api";
import { OUTCOME_TEXT, REPORT_CATEGORY_LABELS, REPORT_STATUS_LABELS } from "./labels";

const TONE: Record<MyReport["status"], Tone> = {
  RECEIVED: "neutral",
  UNDER_REVIEW: "info",
  ACTIONED: "success",
  NO_ACTION: "neutral",
};

function ReportRow({ r }: { r: MyReport }) {
  return (
    <li className="flex flex-col gap-1 p-4 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
      <div className="min-w-0">
        <p className="text-body font-medium text-text">
          {r.target_label}: {REPORT_CATEGORY_LABELS[r.category]}
        </p>
        <p className="text-body-sm text-text-muted">{OUTCOME_TEXT[r.status]}</p>
        <p className="text-caption text-text-subtle">
          Sent {formatDateTime(r.created_at)}
          {r.handled_at ? ` · reviewed ${formatDateTime(r.handled_at)}` : ""}
        </p>
      </div>
      <Badge tone={TONE[r.status]}>{REPORT_STATUS_LABELS[r.status]}</Badge>
    </li>
  );
}

export default function ReportsPage() {
  const q = useMyReports();
  return (
    <>
      <PageHeader
        title="Your reports"
        description="What you reported and whether we acted. The people you report never learn who reported them."
      />
      {q.isPending ? (
        <div role="status" aria-label="Loading your reports">
          <Skeleton className="h-48" />
        </div>
      ) : q.isError ? (
        <Card>
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      ) : q.data.items.length === 0 ? (
        <Card>
          <EmptyState
            icon={<Flag className="size-6" aria-hidden="true" />}
            title="No reports"
            description="Use Report on a profile, review, comment, post or statement when something breaks the rules."
          />
        </Card>
      ) : (
        <Card>
          <ul className="divide-y divide-border">
            {q.data.items.map((r) => (
              <ReportRow key={r.id} r={r} />
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}
