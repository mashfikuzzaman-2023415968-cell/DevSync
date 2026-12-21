/** The workspace's Disputes tab (§13.5 screen 42, §13.4 "+ Disputes when any", D266): the
 * project's disputes for its participants, and "Open a dispute" while the project's state takes
 * one. Each case opens at `/disputes/:id`. */
import { ApiError } from "@/api/client";
import { Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState } from "@/components/ui/Feedback";
import { useProjectDisputes } from "@/features/disputes/api";
import { DisputeRows } from "@/features/disputes/DisputeList";
import { OpenDisputeDialog } from "@/features/disputes/OpenDisputeDialog";
import { openable, peopleOf } from "@/features/disputes/rules";
import { useWorkspace } from "./context";

export default function DisputesTab() {
  const ctx = useWorkspace();
  const q = useProjectDisputes(ctx.projectId);
  const status = ctx.team.project_status;
  const me = peopleOf(ctx);
  const canOpen = openable(status, me.role, me.people).length > 0;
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
          description="Each dispute’s stage and result. Only the people in a dispute see its statements and evidence."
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
                ? "If something can’t be settled by talking, open a dispute. You object to a split from Payments, and contest a review from Reviews."
                : "Nothing was disputed.",
            }}
          />
        )}
      </Card>
    </div>
  );
}
