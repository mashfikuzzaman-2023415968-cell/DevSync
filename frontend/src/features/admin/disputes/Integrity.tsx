/**
 * A case's evidence records (spec §25.9, policy 11.3; D389): each record with its SHA-256, a check
 * that nothing changed since, a senior admin's export for a lawful request, and the cases whose
 * texts are removed after the retention period. Reading them is logged.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, ApiError } from "@/api/client";
import type {
  CaseExport,
  CaseManifest,
  ManifestKind,
  RetentionList,
  VerifyResult,
} from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState } from "@/components/ui/Feedback";
import { toast } from "@/components/ui/toast-store";
import { formatDate, formatDateTime } from "@/lib/format";

export const KIND_LABELS: Record<ManifestKind, string> = {
  OPENING: "Opening form",
  SNAPSHOT: "Evidence snapshot",
  STATEMENT: "Statement",
  OFFER: "Settlement offer",
  NOTE: "Admin note",
  DECISION: "Decision record",
  APPEAL: "Appeal",
  AGREEMENT: "Project agreement",
  FILE: "File",
};

const keys = {
  manifest: (id: string) => ["admin", "disputes", id, "manifest"] as const,
  export: (id: string) => ["admin", "disputes", id, "export"] as const,
  retention: ["admin", "retention"] as const,
};

/** No export yet is an answer, not an error. */
async function latestExport(id: string): Promise<CaseExport | null> {
  try {
    return await api<CaseExport>(`/admin/disputes/${id}/export`);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

function errorText(e: unknown): string {
  return e instanceof ApiError ? e.message : "That didn’t work. Try again.";
}

function Records({ caseId }: { caseId: string }) {
  const q = useQuery({
    queryKey: keys.manifest(caseId),
    queryFn: () => api<CaseManifest>(`/admin/disputes/${caseId}/manifest`),
  });
  const verify = useMutation({
    meta: { inlineErrors: true },
    mutationFn: () => api<VerifyResult>(`/admin/disputes/${caseId}/verify`, { method: "POST" }),
  });
  const result = verify.data;
  return (
    <Card>
      <CardHeader
        title="Evidence records"
        description="Each record’s fingerprint (SHA-256) was taken when it was written, so a later change shows. Opening this list is logged."
        action={
          <Button
            variant="outline"
            loading={verify.isPending}
            disabled={!q.isSuccess}
            onClick={() => {
              verify.mutate();
            }}
          >
            Check the records
          </Button>
        }
      />
      {result ? (
        <div className="px-5 pb-4">
          {result.ok ? (
            <Alert tone="success" title="Nothing changed">
              {result.checked} records match their fingerprints.
              {result.skipped
                ? ` ${String(result.skipped)} have none to check: older than this process, or removed after the retention period.`
                : ""}
            </Alert>
          ) : (
            <Alert tone="danger" title="A record changed">
              {result.mismatches.length === 1
                ? "One record no longer matches its fingerprint."
                : `${String(result.mismatches.length)} records no longer match their fingerprints.`}{" "}
              Don’t rely on{" "}
              {result.mismatches.length === 1 ? "it" : "them"} until you know who changed what.
              The admin team was alerted.
            </Alert>
          )}
        </div>
      ) : null}
      {verify.isError ? (
        <div className="px-5 pb-4">
          <Alert tone="danger">{errorText(verify.error)}</Alert>
        </div>
      ) : null}
      {q.isPending ? (
        <div className="flex flex-col gap-2 px-5 pb-5">
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
        </div>
      ) : q.isError ? (
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      ) : q.data.items.length === 0 ? (
        <p className="px-5 py-4 text-body-sm text-text-muted">This case has no records yet.</p>
      ) : (
        <ol className="divide-y divide-border border-t border-border">
          {q.data.items.map((item) => {
            const wrong = result?.mismatches.some((m) => m.id === item.id) ?? false;
            return (
              <li key={item.id} className="flex flex-wrap items-start gap-x-4 gap-y-1 px-5 py-3">
                <div className="min-w-0 flex-1">
                  <p className="text-body-sm font-medium text-text">
                    {KIND_LABELS[item.kind]}
                    <span className="font-normal text-text-muted">
                      {" "}
                      · {item.detail}
                    </span>
                  </p>
                  <p className="text-caption text-text-muted" data-volatile>
                    {formatDateTime(item.at)}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {wrong ? <Badge tone="danger">Changed</Badge> : null}
                  {item.removed ? <Badge tone="neutral">Text removed</Badge> : null}
                  <code
                    className="font-mono text-caption text-text-muted"
                    title={item.sha256 ?? undefined}
                  >
                    {item.sha256 ? item.sha256.slice(0, 12) : "No fingerprint"}
                  </code>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </Card>
  );
}

function Export({ caseId }: { caseId: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: keys.export(caseId), queryFn: () => latestExport(caseId) });
  const [key, setKey] = useState(() => crypto.randomUUID());
  const start = useMutation({
    meta: { inlineErrors: true },
    mutationFn: (reason: string) =>
      api<CaseExport>(`/admin/disputes/${caseId}/export`, {
        method: "POST",
        body: { reason },
        headers: { "Idempotency-Key": key },
      }),
    onSuccess: (answer) => {
      qc.setQueryData(keys.export(caseId), answer);
      setKey(crypto.randomUUID());
    },
  });
  const latest = q.data;
  return (
    <Card>
      <CardHeader
        title="Export for a lawful request"
        description="A ZIP with every record, the fingerprints and the attached files. Its link works for one hour, and the export and your reason are logged."
      />
      <div className="flex flex-col gap-3 px-5 pb-5">
        {q.isPending ? (
          <Skeleton className="h-6 w-48" />
        ) : q.isError ? (
          <Alert tone="danger">{errorText(q.error)}</Alert>
        ) : latest ? (
          <p className="text-body-sm text-text" data-volatile>
            {latest.status === "READY" && latest.download_url ? (
              <>
                Ready until {latest.expires_at ? formatDateTime(latest.expires_at) : "soon"}.{" "}
                <a
                  href={latest.download_url}
                  className="inline-flex min-h-11 items-center text-primary hover:underline lg:min-h-0"
                >
                  Download the ZIP
                </a>
              </>
            ) : latest.status === "QUEUED" ? (
              "Your export is being prepared. Check again in a minute."
            ) : latest.status === "FAILED" ? (
              "The last export failed. Start a new one."
            ) : (
              "Your last export’s link has expired."
            )}
          </p>
        ) : (
          <p className="text-body-sm text-text-muted">You haven’t exported this case.</p>
        )}
        <div className="flex flex-wrap gap-2">
          {latest?.status === "QUEUED" ? (
            <Button variant="ghost" onClick={() => void q.refetch()} loading={q.isFetching}>
              Check again
            </Button>
          ) : null}
          <ReasonDialog
            trigger={<Button variant="outline">Export the case</Button>}
            title="Export the case"
            description="Only for a request a law requires DevSync to answer. Name the request and who made it. You’ll be asked for an authenticator code."
            label="The request it answers"
            actionLabel="Export the case"
            min={50}
            max={1000}
            stepUp
            onSubmit={async (reason) => {
              await start.mutateAsync(reason);
              toast({ tone: "success", title: "Export started" });
            }}
          />
        </div>
      </div>
    </Card>
  );
}

/** The Records tab of a case; the export only for senior admins. */
export function CaseIntegrity({ caseId, senior }: { caseId: string; senior: boolean }) {
  return (
    <div className="mt-4 flex flex-col gap-6">
      <Records caseId={caseId} />
      {senior ? <Export caseId={caseId} /> : null}
    </div>
  );
}

/** The retention dry run: closed cases whose texts go in the next 30 days. */
export function RetentionCard() {
  const q = useQuery({
    queryKey: keys.retention,
    queryFn: () => api<RetentionList>("/admin/retention/upcoming"),
  });
  if (q.isSuccess && q.data.items.length === 0) return null; // quiet until something is due
  return (
    <Card>
      <CardHeader
        title="Texts removed soon"
        description={
          q.data
            ? `${String(q.data.years)} years after a case closes, its statements, notes and snapshots are removed. The fingerprints and decisions stay.`
            : "After the retention period a closed case’s texts are removed. The fingerprints and decisions stay."
        }
      />
      {q.isPending ? (
        <div className="px-5 pb-5">
          <Skeleton className="h-10" />
        </div>
      ) : q.isError ? (
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      ) : (
        <ul className="divide-y divide-border border-t border-border">
          {q.data.items.map((i) => (
            <li key={i.dispute_id} className="flex flex-wrap justify-between gap-2 px-5 py-3">
              <Link
                to={`/admin/disputes/${i.dispute_id}`}
                className="inline-flex min-h-11 items-center text-body-sm text-primary hover:underline lg:min-h-0"
              >
                {i.project_title || "Deleted project"}
              </Link>
              <span className="text-caption text-text-muted" data-volatile>
                Closed {formatDate(i.closed_at)}, removed {formatDate(i.purge_on)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
