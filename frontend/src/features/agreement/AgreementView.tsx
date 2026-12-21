/**
 * Screen 58, the project's agreement: where it stands, the document, who accepted when and the
 * earlier versions. The same view serves the workspace tab and the page bidders read; the server
 * says who may accept or edit (`can_accept`, `can_edit`).
 */
import { FileText } from "lucide-react";
import { useState } from "react";
import { ApiError } from "@/api/client";
import type { Agreement } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState } from "@/components/ui/Feedback";
import { toast } from "@/components/ui/toast-store";
import { formatDateTime } from "@/lib/format";
import { AgreementDocument } from "./AgreementDocument";
import { useAcceptAgreement, useAgreement, useAgreementVersions } from "./api";
import { EditAgreement } from "./EditAgreement";
import { statusWords } from "./terms";

function names(people: { name: string }[]): string {
  return people.map((p) => p.name).join(", ");
}

function Standing({ a }: { a: Agreement }) {
  const accept = useAcceptAgreement(a.project_id);
  const words = statusWords(a);
  const error = accept.error instanceof ApiError ? accept.error.message : null;
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-h4 font-semibold text-text">Version {a.version}</h2>
        <Badge tone={words.tone}>{words.label}</Badge>
      </div>
      <div className="mt-3 max-w-prose space-y-2 text-body-sm text-text-muted">
        {a.legacy ? (
          <p>
            Created automatically for a project that started before agreements. Nobody accepted it
            on DevSync, so no acceptance is recorded.
          </p>
        ) : null}
        {a.reason ? <p>Why it changed: {a.reason}</p> : null}
        {a.changed.length > 0 ? <p>What changed: {a.changed.join(", ")}.</p> : null}
        {a.waiting_for.length > 0 ? <p>Waiting for {names(a.waiting_for)}.</p> : null}
      </div>
      {a.accepted_by.length > 0 ? (
        <ul className="mt-4 space-y-1 text-body-sm">
          {a.accepted_by.map((p) => (
            <li key={p.user_id} className="text-text">
              {p.name} ({p.role === "CLIENT" ? "client" : "team member"}) accepted{" "}
              <span className="text-text-muted" data-volatile>
                {p.accepted_at ? formatDateTime(p.accepted_at) : ""}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
      {error ? (
        <Alert tone="danger" title="That wasn’t accepted" className="mt-4">
          {error}
        </Alert>
      ) : null}
      {a.can_accept || a.can_edit ? (
        <div className="sticky bottom-0 mt-5 flex flex-col gap-2 bg-surface py-2 sm:static sm:flex-row sm:p-0">
          {a.can_accept ? (
            <Button
              loading={accept.isPending}
              onClick={() => {
                accept.mutate(a.version, {
                  onSuccess: () => {
                    toast({ tone: "success", title: "Agreement accepted" });
                  },
                });
              }}
            >
              Accept agreement
            </Button>
          ) : null}
          {a.can_edit ? <EditAgreement agreement={a} /> : null}
        </div>
      ) : null}
    </Card>
  );
}

function Versions({
  projectId,
  shown,
  onShow,
}: {
  projectId: string;
  shown: number;
  onShow: (version: number) => void;
}) {
  const q = useAgreementVersions(projectId);
  if (!q.data || q.data.items.length < 2) return null;
  return (
    <Card>
      <CardHeader title="Versions" />
      <ul className="divide-y divide-border px-5 pb-2">
        {q.data.items.map((v) => (
          <li
            key={v.version}
            className="flex flex-col gap-2 py-4 sm:flex-row sm:items-center sm:justify-between"
          >
            <div className="min-w-0 text-body-sm [overflow-wrap:anywhere]">
              <p className="font-medium text-text">
                Version {v.version},{" "}
                <span className="font-normal text-text-muted" data-volatile>
                  {formatDateTime(v.created_at)}
                </span>
              </p>
              <p className="text-text-muted">
                {v.changed.length > 0 ? `Changed: ${v.changed.join(", ")}.` : "The first version."}
              </p>
            </div>
            {v.version === shown ? (
              <span className="text-body-sm text-text-muted">Shown above</span>
            ) : (
              <Button
                variant="outline"
                size="sm"
                className="min-h-11 sm:min-h-9"
                onClick={() => {
                  onShow(v.version);
                }}
              >
                Read version {v.version}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function AgreementView({ projectId }: { projectId: string }) {
  const [version, setVersion] = useState<number | null>(null);
  const q = useAgreement(projectId, version);
  if (q.isPending) {
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Loading the agreement">
        <Skeleton className="h-36 w-full rounded-xl" />
        <Skeleton className="h-64 w-full rounded-xl" />
      </div>
    );
  }
  if (q.isError) {
    const err = q.error;
    return (
      <Card>
        {err instanceof ApiError && err.status === 404 ? (
          <EmptyState
            icon={<FileText />}
            title="No agreement to show"
            description="It appears when the project is published. You can read it while bidding is open, or when you’re on the team."
          />
        ) : (
          <ErrorState
            title="The agreement didn’t load"
            requestId={err instanceof ApiError ? err.requestId : null}
            onRetry={() => void q.refetch()}
          />
        )}
      </Card>
    );
  }
  const a = q.data;
  return (
    <div className="grid max-w-4xl grid-cols-[minmax(0,1fr)] gap-6">
      {a.current ? null : (
        <Alert tone="info" title={`You’re reading version ${String(a.version)}`}>
          <p>A newer version replaced it.</p>
          <Button
            variant="outline"
            size="sm"
            className="mt-3 min-h-11 sm:min-h-9"
            onClick={() => {
              setVersion(null);
            }}
          >
            Read the current version
          </Button>
        </Alert>
      )}
      <Standing a={a} />
      <AgreementDocument agreement={a} />
      <Versions
        projectId={projectId}
        shown={a.version}
        onShow={(v) => {
          setVersion(v);
          window.scrollTo({ top: 0 });
        }}
      />
    </div>
  );
}
