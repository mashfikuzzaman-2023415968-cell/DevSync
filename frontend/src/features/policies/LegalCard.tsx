/** Settings → Legal (screen 62): the policies the person accepted, with version and date, and the
 * current documents to read or download. */
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState } from "@/components/ui/Feedback";
import { formatDate, formatDateTime } from "@/lib/format";
import { downloadUrl, POLICIES, usePolicyStatus } from "./api";

export function LegalCard() {
  const q = usePolicyStatus();
  return (
    <Card id="legal">
      <CardHeader
        title="Legal"
        description="The policies you accepted. Every version stays readable."
      />
      <div className="space-y-4 px-5 pb-5">
        {q.isPending ? (
          <div role="status" aria-label="Loading your acceptances">
            <Skeleton className="h-28" />
          </div>
        ) : q.isError ? (
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        ) : (
          <>
            {q.data.required.length ? (
              <Alert tone="warning" title="You haven’t accepted the current policies">
                <Link to="/policies/accept?return_to=/settings" className="font-medium underline">
                  Read and accept them
                </Link>
              </Alert>
            ) : null}
            {q.data.upcoming.map((d) => (
              <Alert key={`${d.kind}-${String(d.version)}`} tone="info" title="An update is coming">
                {POLICIES[d.kind].name}, version {d.version}, applies from{" "}
                {formatDate(d.effective_at)}.{" "}
                <Link
                  to={`${POLICIES[d.kind].page}?version=${String(d.version)}`}
                  className="font-medium text-primary underline"
                >
                  Read it now
                </Link>
              </Alert>
            ))}
            {q.data.acceptances.length ? (
              <ul className="divide-y divide-border">
                {q.data.acceptances.map((a) => (
                  <li
                    key={`${a.kind}-${String(a.version)}`}
                    className="flex flex-col gap-1 py-2 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div>
                      <Link
                        to={`${POLICIES[a.kind].page}?version=${String(a.version)}`}
                        className="inline-flex min-h-11 items-center text-body-sm font-medium text-primary"
                      >
                        {POLICIES[a.kind].name}, version {a.version}
                      </Link>
                      <p className="text-caption text-text-muted" data-volatile="">
                        Accepted {formatDateTime(a.accepted_at)}
                      </p>
                    </div>
                    <a
                      href={downloadUrl(a.kind, a.version)}
                      download
                      aria-label={`Download the ${POLICIES[a.kind].name.toLowerCase()}, version ${String(a.version)}`}
                      className="inline-flex min-h-11 items-center text-body-sm font-medium text-primary"
                    >
                      Download
                    </a>
                  </li>
                ))}
              </ul>
            ) : (
              <Badge tone="neutral">Nothing accepted yet</Badge>
            )}
          </>
        )}
      </div>
    </Card>
  );
}
