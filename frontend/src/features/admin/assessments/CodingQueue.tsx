/** Scored coding sessions waiting for an admin, or all of them (D331). */
import { Flag } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Badge, Card, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState } from "@/components/ui/Feedback";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { formatDateTime } from "@/lib/format";
import { useCodingQueue } from "./codingApi";
import { codingOutcome, codingScore } from "./codingOutcome";

export function CodingQueue() {
  const [filter, setFilter] = useState("flagged");
  const list = useCodingQueue(filter === "flagged");
  return (
    <>
      <div className="mb-4">
        <SegmentedControl
          label="Which sessions"
          value={filter}
          onChange={setFilter}
          segments={[
            { value: "flagged", label: "Flagged" },
            { value: "all", label: "All" },
          ]}
        />
      </div>
      {list.isPending ? (
        <Skeleton className="h-48 w-full rounded-lg" />
      ) : list.isError ? (
        <Card>
          <ErrorState
            requestId={list.error instanceof ApiError ? list.error.requestId : null}
            onRetry={() => void list.refetch()}
          />
        </Card>
      ) : list.data.length === 0 ? (
        <Card>
          <EmptyState
            icon={<Flag className="size-6" aria-hidden="true" />}
            title={filter === "flagged" ? "Nothing flagged" : "No coding sessions yet"}
            description="Sessions appear here as developers take scored coding assessments."
          />
        </Card>
      ) : (
        <ul className="flex flex-col gap-3">
          {list.data.map((a) => {
            const o = codingOutcome(a);
            return (
              <li key={a.attempt_id}>
                <Card className="flex flex-wrap items-center justify-between gap-3 p-4">
                  <div className="min-w-0">
                    <p className="font-medium text-text">{a.candidate_name}</p>
                    <p className="truncate text-body-sm text-text-muted">
                      {a.skill}: {a.challenge}
                    </p>
                    <p className="text-caption text-text-muted">
                      Started {formatDateTime(a.started_at)}; left the page {a.focus_leaves}{" "}
                      {a.focus_leaves === 1 ? "time" : "times"}
                      {a.reviewed_at ? "; reviewed" : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <Badge tone={o.tone}>{o.label}</Badge>
                    {a.score !== null ? (
                      <span className="font-semibold tabular text-text">{codingScore(a)}</span>
                    ) : null}
                    <Button asChild variant="outline">
                      <Link
                        to={`/admin/assessments/coding/${a.attempt_id}`}
                        aria-label={`Open ${a.candidate_name}’s session`}
                      >
                        Open
                      </Link>
                    </Button>
                  </div>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
