/**
 * One dispute for its parties and the project's other participants (§13.5 screen 42, D266,
 * D292): `/disputes/:disputeId`, inside every role's shell, so a member who left still reads the
 * case about them. Parties see the claim, the statements (and add theirs while evidence is
 * open, with the 72 hour countdown), the evidence tabs and the decision with its reason; the
 * opener may withdraw before an admin takes it. Others see that a dispute exists, its state and
 * the outcome.
 */
import { Gavel } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError } from "@/api/client";
import type { DisputeView } from "@/api/types";
import { Countdown } from "@/components/Countdown";
import { Button } from "@/components/ui/Button";
import { Checkbox } from "@/components/ui/Choice";
import { Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { ConfirmDialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { useProjectFiles } from "@/features/workspace/filesApi";
import { formatDateTime } from "@/lib/format";
import { useAddStatement, useDispute, useWithdraw } from "./api";
import { DisputeStatusBadge, EvidenceTabs, OutcomeCard, StatementsThread } from "./CaseParts";
import { disputeCategoryLabel, sideLabel } from "./labels";

const STATUS_LINE: Record<DisputeView["status"], string> = {
  OPEN: "Opening.",
  EVIDENCE: "The parties can add statements until the evidence window closes.",
  UNDER_REVIEW: "An admin is deciding. Everyone involved will get the decision and its reason.",
  RESOLVED: "Decided.",
  WITHDRAWN: "Withdrawn by the person who opened it. Everything it held is back as it was.",
  NEGOTIATION: "The two sides are trying to settle it between themselves.",
  SETTLED: "The two sides settled it.",
  APPEAL_WINDOW: "Decided. Either side can still appeal.",
  APPEALED: "A senior admin is reviewing the decision.",
  CLOSED: "Closed.",
};

function FilePicker({
  projectId,
  chosen,
  onChange,
}: {
  projectId: string;
  chosen: string[];
  onChange: (ids: string[]) => void;
}) {
  const files = useProjectFiles(projectId);
  const list = files.data?.pages.flatMap((p) => p.items) ?? [];
  if (files.isError || list.length === 0) return null;
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-body-sm font-medium text-text">
        Attach project files (up to 10)
      </legend>
      {list.slice(0, 25).map((f) => (
        <Checkbox
          key={f.id}
          label={f.name}
          checked={chosen.includes(f.id)}
          disabled={!chosen.includes(f.id) && chosen.length >= 10}
          onCheckedChange={(on) => {
            onChange(on ? [...chosen, f.id] : chosen.filter((x) => x !== f.id));
          }}
        />
      ))}
    </fieldset>
  );
}

function StatementForm({ view }: { view: DisputeView }) {
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<string[]>([]);
  const add = useAddStatement(view.id);
  const ok = body.trim().length >= 1 && body.length <= 4000;
  return (
    <form
      className="flex flex-col gap-4 border-t border-border p-5"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate(
          { body: body.trim(), file_ids: files },
          {
            onSuccess: () => {
              setBody("");
              setFiles([]);
              toast({ tone: "success", title: "Statement added" });
            },
          },
        );
      }}
    >
      <FormField
        label="Your statement"
        hint={`What happened, in your words. ${String(view.statements_left)} left.`}
        error={add.error instanceof ApiError ? add.error.message : undefined}
      >
        <Textarea
          value={body}
          maxLength={4000}
          counter
          rows={5}
          onChange={(e) => {
            setBody(e.target.value);
          }}
        />
      </FormField>
      <FilePicker projectId={view.project_id} chosen={files} onChange={setFiles} />
      <div>
        <Button type="submit" disabled={!ok} loading={add.isPending}>
          Add statement
        </Button>
      </div>
    </form>
  );
}

function Withdraw({ view }: { view: DisputeView }) {
  const withdraw = useWithdraw(view.id);
  const key = useMemo(() => crypto.randomUUID(), []);
  return (
    <ConfirmDialog
      trigger={<Button variant="outline">Withdraw dispute</Button>}
      title="Withdraw this dispute?"
      description="Everything it held goes back as it was: frozen money is released to the milestone, and a paused review or split starts again. You can’t undo this."
      confirmLabel="Withdraw dispute"
      onConfirm={() =>
        withdraw.mutateAsync(key).then(
          () => {
            toast({ tone: "success", title: "Dispute withdrawn" });
          },
          (e: unknown) => {
            toast({
              tone: "danger",
              title: "Not withdrawn",
              description: e instanceof ApiError ? e.message : "Try again.",
            });
          },
        )
      }
    />
  );
}

export default function DisputePage() {
  const { disputeId = "" } = useParams();
  const q = useDispute(disputeId);
  if (q.isPending) {
    return (
      <>
        <Skeleton className="mb-6 h-10 w-2/3" />
        <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
          <Skeleton className="h-64" />
          <Skeleton className="h-40" />
        </div>
      </>
    );
  }
  if (q.isError) {
    const notFound = q.error instanceof ApiError && q.error.status === 404;
    return (
      <Card>
        {notFound ? (
          <ErrorState
            title="This dispute isn’t available"
            description="Only the people involved in a project can see its disputes."
          />
        ) : (
          <ErrorState
            title="The dispute didn’t load"
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        )}
      </Card>
    );
  }
  const v = q.data;
  const party = v.view === "PARTY";
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: v.project_title, to: `/w/${v.project_id}/disputes` },
              { label: "Dispute" },
            ]}
          />
        }
        title={`${disputeCategoryLabel(v.category)}${v.milestone_name ? `: ${v.milestone_name}` : ""}`}
        description={STATUS_LINE[v.status]}
        action={v.can_withdraw ? <Withdraw view={v} /> : null}
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          {v.outcome ? <OutcomeCard outcome={v.outcome} yourAmount={v.your_amount_paisa} /> : null}
          {party ? (
            <>
              <Card className="p-5">
                <h2 className="text-body font-semibold text-text">The claim</h2>
                <p className="mt-2 whitespace-pre-line text-body text-text [overflow-wrap:anywhere]">
                  {v.claim}
                </p>
                <p className="mt-3 text-body-sm text-text-muted">
                  Asked for: {v.requested_outcome}
                </p>
              </Card>
              <Card>
                <CardHeader
                  title="Statements"
                  description="Each side may add statements while evidence is open. An admin reads them all."
                />
                <StatementsThread
                  statements={v.statements}
                  empty="Statements from both sides appear here."
                />
                {v.can_post_statement ? <StatementForm view={v} /> : null}
              </Card>
              <EvidenceTabs disputeId={v.id} tabs={v.evidence} />
            </>
          ) : (
            <Alert tone="info" title="Only the people in this dispute see its details">
              You can follow its state and read the decision and its reason here.
            </Alert>
          )}
        </div>
        <Card className="h-fit p-5">
          <div className="flex items-center justify-between gap-3">
            <Gavel className="size-5 text-text-muted" aria-hidden="true" />
            <DisputeStatusBadge status={v.status} />
          </div>
          {v.status === "EVIDENCE" && v.evidence_deadline ? (
            <div className="mt-4" data-volatile>
              <Countdown
                deadline={v.evidence_deadline}
                serverTime={v.server_time}
                prefix="Evidence closes in"
              />
            </div>
          ) : null}
          <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-2 text-body-sm">
            <dt className="text-text-muted">Opened by</dt>
            <dd className="text-text">{v.opener}</dd>
            <dt className="text-text-muted">Other side</dt>
            <dd className="text-text">{v.respondent}</dd>
            {v.subject ? (
              <>
                <dt className="text-text-muted">About</dt>
                <dd className="text-text">{v.subject}</dd>
              </>
            ) : null}
            <dt className="text-text-muted">Opened</dt>
            <dd className="text-text" data-volatile>
              {formatDateTime(v.created_at)}
            </dd>
          </dl>
          {v.side ? (
            <p className="mt-4 text-body-sm text-text-muted">
              You: {sideLabel(v.side).toLowerCase()}.
            </p>
          ) : null}
          {v.blocks_project ? (
            <p className="mt-3 text-body-sm text-text-muted">
              The project is paused until this is decided; finding a replacement goes on.
            </p>
          ) : null}
          <Button asChild variant="ghost" className="mt-4">
            <Link to={`/w/${v.project_id}`}>Open the project</Link>
          </Button>
        </Card>
      </div>
    </>
  );
}
