/**
 * One dispute for its parties and the project's other participants (§13.5 screen 42, §25.6.3;
 * D266, D292): `/disputes/:disputeId`, inside every role's shell, so a member who left still reads
 * the case about them. Parties see where the case is and who acts next, questions for them, the
 * decision with what they can do about it, offers, statements and the evidence. Others see that a
 * dispute exists, its state and, once it is over, its result. A case from before Phase 14 keeps
 * its one evidence window and its decision (`process` is null).
 */
import { Gavel } from "lucide-react";
import { useMemo } from "react";
import { Link, useParams } from "react-router";
import { ApiError } from "@/api/client";
import type { CaseProcess, DisputeView } from "@/api/types";
import { Countdown } from "@/components/Countdown";
import { Button } from "@/components/ui/Button";
import { Badge, Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { ConfirmDialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { useIntentKey } from "@/features/payments/api";
import { formatDateTime } from "@/lib/format";
import { useCaseStep, useDispute, useWithdraw } from "./api";
import { DisputeStatusBadge, EvidenceTabs, OutcomeCard, StatementsThread } from "./CaseParts";
import { Claim } from "./Claim";
import { Decisions } from "./Decisions";
import { disputeCategoryLabel, sideLabel } from "./labels";
import { Offers } from "./Offers";
import { StageLine } from "./StageLine";
import { StatementForm } from "./StatementForm";

const STATUS_LINE: Record<DisputeView["status"], string> = {
  OPEN: "Opening.",
  EVIDENCE: "Each side states its case.",
  UNDER_REVIEW: "An admin is deciding. Everyone involved will get the decision and its reason.",
  RESOLVED: "Decided.",
  WITHDRAWN: "Withdrawn by the person who opened it. Everything it held is back as it was.",
  NEGOTIATION: "The two sides are trying to settle it between themselves.",
  SETTLED: "The two sides settled it.",
  APPEAL_WINDOW: "Decided. Either side can still appeal.",
  APPEALED: "A senior admin is reviewing the decision.",
  CLOSED: "Closed.",
};

function Questions({ view, process }: { view: DisputeView; process: CaseProcess }) {
  if (process.questions.length === 0) return null;
  return (
    <Card>
      <CardHeader title="Questions for you" />
      <ol className="divide-y divide-border">
        {process.questions.map((q) => (
          <li key={q.id} className="flex flex-col gap-3 px-5 py-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <p className="min-w-0 whitespace-pre-line text-body text-text [overflow-wrap:anywhere]">
                {q.question}
              </p>
              {q.status === "OPEN" ? null : (
                <Badge tone={q.status === "ANSWERED" ? "success" : "neutral"}>
                  {q.status === "ANSWERED" ? "Answered" : "Not answered in time"}
                </Badge>
              )}
            </div>
            {q.status === "OPEN" ? (
              <>
                <p className="text-body-sm text-text-muted" data-volatile>
                  Please answer by {formatDateTime(q.due_at)}. The case goes on without an answer
                  after that.
                </p>
                <StatementForm view={view} question={{ id: q.id, text: q.question }} />
              </>
            ) : null}
          </li>
        ))}
      </ol>
    </Card>
  );
}

function Escalate({ view }: { view: DisputeView }) {
  const step = useCaseStep(view.id);
  const intent = useIntentKey();
  return (
    <ConfirmDialog
      trigger={<Button variant="outline">Ask for a formal case</Button>}
      title="Ask for a formal case?"
      description="Direct resolution ends and open offers lapse. Each side then states its case, and an admin investigates."
      confirmLabel="Ask for a formal case"
      destructive={false}
      onConfirm={() =>
        step.mutateAsync({ path: `/disputes/${view.id}/escalate`, key: intent.key() }).then(
          () => {
            toast({ tone: "success", title: "The case is now formal" });
          },
          (e: unknown) => {
            toast({
              tone: "danger",
              title: "Not changed",
              description: e instanceof ApiError ? e.message : "Try again.",
            });
          },
        )
      }
    />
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
  const process = v.process ?? null;
  const talking = v.status === "NEGOTIATION";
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
      {process ? (
        <Card className="mb-6 p-5">
          <StageLine
            status={v.status}
            category={v.category}
            deadline={v.stage_deadline}
            skipped={v.origin === "ADMIN"}
          />
          {process.can_escalate ? (
            <div className="mt-4">
              <Escalate view={v} />
            </div>
          ) : null}
        </Card>
      ) : null}
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          {v.outcome ? <OutcomeCard outcome={v.outcome} yourAmount={v.your_amount_paisa} /> : null}
          {process?.closed_at ? (
            <Alert tone="info" title="This case is closed">
              {process.closing_note}
            </Alert>
          ) : null}
          {party ? (
            <>
              {process ? (
                <>
                  <Questions view={v} process={process} />
                  <Decisions view={v} process={process} />
                  <Offers view={v} process={process} />
                </>
              ) : null}
              <Card className="p-5">
                <Claim claim={v.claim} asked={v.requested_outcome} process={process} />
              </Card>
              <Card>
                <CardHeader
                  title={talking ? "Messages" : "Statements"}
                  description={
                    talking
                      ? "Between the two sides. If the case becomes formal, an admin reads them too."
                      : "What each side said, in order. An admin reads them all."
                  }
                />
                <StatementsThread
                  statements={v.statements}
                  empty="Statements from both sides appear here."
                  reportable={v.view === "PARTY"}
                />
                {v.can_post_statement ? (
                  <div className="border-t border-border p-5">
                    <StatementForm view={v} />
                  </div>
                ) : null}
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
          {!process && v.status === "EVIDENCE" && v.evidence_deadline ? (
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
