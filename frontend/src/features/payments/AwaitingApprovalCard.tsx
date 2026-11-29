/**
 * "Awaiting your approval" (D193, D215): a client's submitted milestones, soonest automatic
 * approval first, each with its countdown and a link to the review. Used on the client dashboard
 * and the Payments page.
 */
import { Link } from "react-router";
import { Countdown } from "@/components/Countdown";
import { Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { useAwaitingApproval } from "./api";

export function AwaitingApprovalCard({ limit = 5 }: { limit?: number }) {
  const q = useAwaitingApproval();
  if (q.isPending) return <Skeleton className="h-32 w-full rounded-lg" aria-busy="true" />;
  if (q.isError) return null; // the rest of the page still works; the next refetch retries
  const items = q.data.items.slice(0, limit);
  return (
    <Card className="pb-5">
      <CardHeader
        title="Awaiting your approval"
        description={
          items.length === 0
            ? "Nothing to review right now."
            : "Review them before they’re approved automatically at 4 stars."
        }
      />
      {items.length > 0 ? (
        <ul className="mt-3 divide-y divide-border px-5">
          {items.map((i) => (
            <li
              key={`${i.milestone_id}-${String(i.round)}`}
              className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0">
                <Link
                  to={`/w/${i.project_id}/milestones?milestone=${i.milestone_id}`}
                  className="font-medium text-primary underline-offset-4 hover:underline"
                >
                  {i.milestone_name}
                </Link>
                <p className="truncate text-body-sm text-text-muted">{i.project_title}</p>
              </div>
              <Countdown
                deadline={i.auto_approve_at}
                serverTime={q.data.server_time}
                onExpire={() => void q.refetch()}
              />
            </li>
          ))}
        </ul>
      ) : null}
    </Card>
  );
}
