/** The workspace's Disputes tab (§13.5 screen 42, §13.4 "+ Disputes when any", D266): the
 * project's disputes for its participants, and "Open a dispute" while the project is in
 * progress. Each case opens at `/disputes/:id`. */
import { ApiError } from "@/api/client";
import { Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState } from "@/components/ui/Feedback";
import { useProjectDisputes } from "@/features/disputes/api";
import { DisputeRows } from "@/features/disputes/DisputeList";
import { OpenDisputeDialog } from "@/features/disputes/OpenDisputeDialog";
import { useWorkspace } from "./context";

export default function DisputesTab() {
  const ctx = useWorkspace();
  const q = useProjectDisputes(ctx.projectId);
  const status = ctx.team.project_status;
  const canOpen = status === "IN_PROGRESS";
  return (
    <div className="flex flex-col gap-6">
      {status === "ON_HOLD" ? (
        <Alert tone="warning" title="The project is paused for a dispute">
          The workspace is read-only until an admin decides it. Finding a replacement for the member
          who left goes on.
        </Alert>
      ) : null}
      <Card>
        <CardHeader
          title="Disputes"
          description="Who opened it, its state and the admin’s decision. The people in a dispute see its statements and evidence."
          action={canOpen ? <OpenDisputeDialog /> : null}
        />
        {q.isPending ? (
          <div className="flex flex-col gap-3 p-5">
            <Skeleton className="h-12" />
            <Skeleton className="h-12" />
          </div>
        ) : q.isError ? (
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        ) : (
          <DisputeRows
            items={q.data.items}
            showProject={false}
            empty={{
              title: "No disputes on this project",
              description: canOpen
                ? "If something needs an admin’s decision, open a dispute. A quality dispute opens from a milestone in review; a split objection from Payments."
                : "Nothing was disputed.",
            }}
          />
        )}
      </Card>
    </div>
  );
}
