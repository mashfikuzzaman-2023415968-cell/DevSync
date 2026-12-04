/** Client Disputes (§13.5 screen 27, D292): every case on the client's projects and every case
 * they are a party to, newest first, 25 a page; each opens at `/disputes/:id`. */
import { ApiError } from "@/api/client";
import { Card, Skeleton } from "@/components/ui/Display";
import { ErrorState, PageHeader } from "@/components/ui/Feedback";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { useMyDisputes } from "./api";
import { DisputeRows } from "./DisputeList";

export default function ClientDisputesPage() {
  const pager = usePager("mine");
  const q = useMyDisputes(pager.cursor);
  return (
    <>
      <PageHeader
        title="Disputes"
        description="Disputes on your projects. Open one from a milestone in review, or from a project’s Disputes tab."
      />
      <Card>
        {q.isPending ? (
          <div className="flex flex-col gap-3 p-5">
            <Skeleton className="h-12" />
            <Skeleton className="h-12" />
            <Skeleton className="h-12" />
          </div>
        ) : q.isError ? (
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        ) : (
          <>
            <DisputeRows
              items={q.data.items}
              showProject
              empty={{
                title: "No disputes",
                description:
                  "If work or money on a project needs an admin’s decision, open a dispute from that project.",
              }}
            />
            <Pagination pager={pager} nextCursor={q.data.next_cursor} noun="dispute" />
          </>
        )}
      </Card>
    </>
  );
}
