/**
 * Admin disputes (§13.5 screen 49; D268–D271, D287, D291). The queue: filters in the URL, oldest
 * first, a table that becomes cards on phones. A case: the disputed milestone and amount, the
 * claim, the statements and the evidence tabs (everything captured, deleted messages included);
 * the decision card (sticky on desktop, below on phones) offers only the outcomes this case
 * allows, the partial percentage with the amounts it produces, a new split, a reason of
 * 20–2000 characters, then a preview of the postings; confirming sends the preview's hash with
 * an `Idempotency-Key` and asks for an authenticator code if the step-up has lapsed.
 */
import { Gavel } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import type {
  AdminDisputeDetail,
  AdminDisputeItem,
  DisputeOutcomeKind,
  DisputePreview,
  DisputeResolveIn,
} from "@/api/types";
import { SplitEditor } from "@/components/SplitEditor";
import { StepUpField, useStepUp } from "@/components/StepUp";
import { Button } from "@/components/ui/Button";
import { RadioGroup } from "@/components/ui/Choice";
import { DataTable } from "@/components/ui/DataTable";
import { Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Tabs } from "@/components/ui/Disclosure";
import { Alert, EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FilterBar, filterQuery } from "@/components/ui/FilterBar";
import { FormField, Textarea } from "@/components/ui/Field";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { Slider } from "@/components/ui/Slider";
import { toast } from "@/components/ui/toast-store";
import {
  previewDecision,
  resolveDispute,
  useDisputeCase,
  useDisputeQueue,
  useRefreshDisputes,
} from "@/features/disputes/api";
import {
  DisputeStatusBadge,
  EvidenceTabs,
  OutcomeCard,
  StatementsThread,
} from "@/features/disputes/CaseParts";
import { disputeCategoryLabel, outcomeLabel } from "@/features/disputes/labels";
import { formatDate, formatDateTime, formatMoney, formatRelative } from "@/lib/format";
import { textLength } from "@/lib/text";

const STATUS_OPTIONS = [
  { value: "OPEN", label: "Not decided" },
  { value: "EVIDENCE", label: "Collecting evidence" },
  { value: "UNDER_REVIEW", label: "Ready to decide" },
  { value: "RESOLVED", label: "Decided" },
  { value: "WITHDRAWN", label: "Withdrawn" },
] as const;
const CATEGORY_OPTIONS = (
  ["MILESTONE_QUALITY", "PAYMENT_SPLIT", "UNFAIR_REVIEW", "MEMBER_LEFT", "OTHER"] as const
).map((c) => ({ value: c, label: disputeCategoryLabel(c) }));

export function DisputeQueue() {
  const [params] = useSearchParams();
  const query = filterQuery(params, ["status", "category", "q"]);
  const pager = usePager(query);
  const q = useDisputeQueue(query, pager.cursor);
  return (
    <>
      <PageHeader
        title="Disputes"
        description="Oldest first, so the case waiting longest is decided first. A case can be decided once its evidence window closes."
      />
      <FilterBar
        search={{ label: "Search by project" }}
        filters={[
          { param: "status", label: "Status", options: STATUS_OPTIONS },
          { param: "category", label: "Category", options: CATEGORY_OPTIONS },
        ]}
      />
      <Card>
        {q.isPending ? (
          <div className="flex flex-col gap-3 p-5">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : q.isError ? (
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        ) : q.data.items.length === 0 ? (
          <EmptyState
            icon={<Gavel className="size-6" aria-hidden="true" />}
            title={query ? "No disputes match these filters" : "No disputes"}
            description={
              query
                ? "Clear the filters to see every case."
                : "Cases appear here when a client or member opens a dispute."
            }
          />
        ) : (
          <>
            <DataTable<AdminDisputeItem>
              caption="Disputes, oldest first"
              rows={q.data.items}
              rowKey={(d) => d.id}
              rowHref={(d) => `/admin/disputes/${d.id}`}
              rowLabel={(d) =>
                `Open the ${disputeCategoryLabel(d.category).toLowerCase()} dispute on ${d.project_title}`
              }
              columns={[
                {
                  key: "project",
                  header: "Project",
                  cell: (d) => (
                    <span className="flex flex-col">
                      <span className="font-medium text-text">{d.project_title}</span>
                      {d.milestone_name ? (
                        <span className="text-caption text-text-muted">{d.milestone_name}</span>
                      ) : null}
                    </span>
                  ),
                },
                { key: "category", header: "About", cell: (d) => disputeCategoryLabel(d.category) },
                { key: "opener", header: "Opened by", cell: (d) => d.opener },
                {
                  key: "amount",
                  header: "Held",
                  numeric: true,
                  cell: (d) => (d.amount_paisa ? formatMoney(d.amount_paisa) : "None"),
                },
                {
                  key: "age",
                  header: "Opened",
                  cell: (d) => <span data-volatile>{formatRelative(d.created_at)}</span>,
                },
                {
                  key: "status",
                  header: "Status",
                  cell: (d) => <DisputeStatusBadge status={d.status} />,
                },
              ]}
              card={(d) => ({
                title: d.project_title,
                badge: <DisputeStatusBadge status={d.status} />,
                facts: [
                  disputeCategoryLabel(d.category),
                  d.amount_paisa ? formatMoney(d.amount_paisa) : "No money held",
                  <span key="age" data-volatile>
                    {formatDate(d.created_at)}
                  </span>,
                ],
              })}
            />
            <Pagination
              pager={pager}
              nextCursor={q.data.next_cursor}
              total={q.data.total}
              noun="dispute"
              backLabel="Earlier"
              nextLabel="Later"
            />
          </>
        )}
      </Card>
    </>
  );
}

// --------------------------------------------------------------------------- the decision

function amounts(amount: number, bp: number): { released: number; refund: number } {
  const released = Math.floor((amount * bp) / 10_000);
  return { released, refund: amount - released };
}

function PreviewTable({ preview }: { preview: DisputePreview }) {
  return (
    <div className="flex flex-col gap-3">
      {preview.postings.length ? (
        <table className="w-full text-body-sm">
          <caption className="sr-only">What the decision posts to the ledger</caption>
          <thead>
            <tr className="border-b border-border text-left text-text-muted">
              <th scope="col" className="py-1.5 font-medium">
                Account
              </th>
              <th scope="col" className="py-1.5 text-right font-medium">
                Amount
              </th>
            </tr>
          </thead>
          <tbody>
            {preview.postings.map((p, i) => (
              <tr key={i} className="border-b border-border last:border-0">
                <td className="py-1.5 text-text">
                  {p.account === "ESCROW" ? `Escrow of “${p.name}”` : p.name}
                </td>
                <td className="py-1.5 text-right tabular text-text">
                  {p.amount_paisa < 0 ? "−" : "+"}
                  {formatMoney(Math.abs(p.amount_paisa))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="text-body-sm text-text-muted">No money moves.</p>
      )}
      <ul className="flex flex-col gap-1 text-body-sm text-text-muted">
        {preview.changes.map((c, i) => (
          <li key={i}>
            {c.entity.charAt(0) + c.entity.slice(1).toLowerCase()}:{" "}
            {c.before.toLowerCase().replaceAll("_", " ")} to{" "}
            {c.after.toLowerCase().replaceAll("_", " ")}
          </li>
        ))}
      </ul>
    </div>
  );
}

function DecisionCard({ c }: { c: AdminDisputeDetail }) {
  const refresh = useRefreshDisputes();
  const [outcome, setOutcome] = useState<DisputeOutcomeKind>(c.allowed_outcomes[0] ?? "NO_ACTION");
  const [bp, setBp] = useState(5000);
  const [shares, setShares] = useState<Record<string, number> | null>(null);
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<DisputePreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // One key per decision: a retry after a step-up resends the same intent (D182).
  const [key] = useState(() => crypto.randomUUID());
  const step = useStepUp();
  const splitOffered =
    outcome === "NEW_SPLIT" ||
    (c.category === "MEMBER_LEFT" &&
      c.escrow_status === "FROZEN" &&
      (outcome === "PARTIAL" || outcome === "RELEASE_FULL") &&
      c.split_members.length > 0 &&
      !c.new_split_note);
  const reasonOk = textLength(reason.trim()) >= 20 && reason.length <= 2000;
  const body: DisputeResolveIn = {
    outcome,
    reason: reason.trim(),
    ...(outcome === "PARTIAL" ? { release_bp: bp } : {}),
    ...(splitOffered && shares
      ? { shares: Object.entries(shares).map(([member_id, share_bp]) => ({ member_id, share_bp })) }
      : {}),
  };
  const ready = reasonOk && (outcome !== "NEW_SPLIT" || shares !== null);
  const change = () => {
    setPreview(null);
    setError(null);
  };
  const doPreview = () => {
    setBusy(true);
    setError(null);
    previewDecision(c.id, body)
      .then(setPreview)
      .catch((e: unknown) => {
        setError(e instanceof ApiError ? e.message : "The preview didn’t load. Try again.");
      })
      .finally(() => {
        setBusy(false);
      });
  };
  const confirm = () => {
    if (!preview) return;
    setBusy(true);
    setError(null);
    const send = () => resolveDispute(c.id, { ...body, preview_hash: preview.preview_hash }, key);
    (step.needed ? step.confirm() : step.run(send))
      .then(async (went) => {
        if (!went) return;
        toast({ tone: "success", title: "Dispute decided", description: outcomeLabel(outcome) });
        await refresh();
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError && e.code === "PREVIEW_STALE") {
          setPreview(null);
          setError("The case changed since the preview. Preview it again before confirming.");
          return;
        }
        if (step.needed && e instanceof ApiError && e.status === 401) return;
        setError(e instanceof ApiError ? e.message : "That didn’t work. Try again.");
      })
      .finally(() => {
        setBusy(false);
      });
  };
  if (!c.can_decide) {
    return (
      <Card className="p-5">
        <h2 className="text-body font-semibold text-text">Decision</h2>
        <p className="mt-2 text-body-sm text-text-muted">{c.cannot_decide_reason}</p>
        {c.evidence_deadline && c.status === "EVIDENCE" ? (
          <p className="mt-2 text-body-sm text-text-muted" data-volatile>
            Evidence closes {formatDateTime(c.evidence_deadline)}.
          </p>
        ) : null}
      </Card>
    );
  }
  const split = c.split_members.map((m) => ({
    member_id: m.member_id,
    name: m.name,
    share_bp: m.proposed_share_bp ?? null,
    suggested_bp: m.proposed_share_bp ?? Math.floor(10_000 / c.split_members.length),
    agreed: false,
    is_lead: false,
    is_you: false,
  }));
  const money = c.amount_paisa ? amounts(c.amount_paisa, bp) : null;
  return (
    <Card className="flex flex-col gap-5 p-5">
      <h2 className="text-body font-semibold text-text">Decision</h2>
      <RadioGroup
        legend="Outcome"
        value={outcome}
        onValueChange={(v) => {
          setOutcome(v as DisputeOutcomeKind);
          change();
        }}
        options={c.allowed_outcomes.map((o) => ({ value: o, label: outcomeLabel(o) }))}
      />
      {outcome === "PARTIAL" ? (
        <div className="flex flex-col gap-2">
          <Slider
            label="Released to the team"
            value={bp / 100}
            min={1}
            max={99}
            onChange={(v) => {
              setBp(Math.round(v * 100));
              change();
            }}
            format={(v) => `${String(v)} %`}
          />
          {money ? (
            <p className="text-body-sm text-text-muted tabular">
              {formatMoney(money.released)} to the team, {formatMoney(money.refund)} back to the
              client.
            </p>
          ) : null}
        </div>
      ) : null}
      {splitOffered && split.length ? (
        <div className="flex flex-col gap-2">
          <p className="text-body-sm font-medium text-text">
            New split{outcome === "NEW_SPLIT" ? "" : " (optional)"}
          </p>
          <SplitEditor
            members={split}
            submitLabel={shares ? "Update shares" : "Use these shares"}
            onSubmit={(s) => {
              setShares(s);
              change();
            }}
          />
          {shares ? <p className="text-body-sm text-success">Shares set.</p> : null}
        </div>
      ) : null}
      {c.new_split_note && (outcome === "PARTIAL" || outcome === "RELEASE_FULL") ? (
        <p className="text-body-sm text-text-muted">{c.new_split_note}</p>
      ) : null}
      <FormField
        label="Reason"
        hint="Between 20 and 2,000 characters. Everyone in the dispute reads it."
        required
      >
        <Textarea
          value={reason}
          maxLength={2000}
          counter
          rows={5}
          onChange={(e) => {
            setReason(e.target.value);
            change();
          }}
        />
      </FormField>
      {preview ? <PreviewTable preview={preview} /> : null}
      <StepUpField stepUp={step} />
      {error ? (
        <Alert tone="danger" title="Not decided">
          {error}
        </Alert>
      ) : null}
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button variant="outline" disabled={!ready || busy} onClick={doPreview}>
          Preview the effect
        </Button>
        <Button
          disabled={!ready || !preview || (step.needed && !/^\d{6}$/.test(step.code))}
          loading={busy && Boolean(preview)}
          onClick={confirm}
        >
          {step.needed ? "Confirm and decide" : "Decide"}
        </Button>
      </div>
    </Card>
  );
}

export function DisputeCasePage() {
  const { disputeId = "" } = useParams();
  const q = useDisputeCase(disputeId);
  const [tab, setTab] = useState("statements");
  if (q.isPending) {
    return (
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <Skeleton className="h-96" />
        <Skeleton className="h-64" />
      </div>
    );
  }
  if (q.isError) {
    return (
      <Card>
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  }
  const c = q.data;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[{ label: "Disputes", to: "/admin/disputes" }, { label: c.project_title }]}
          />
        }
        title={`${disputeCategoryLabel(c.category)}: ${c.project_title}`}
        description={
          c.milestone_name
            ? `About “${c.milestone_name}”${c.amount_paisa ? `, ${formatMoney(c.amount_paisa)} held` : ""}.`
            : "About the project; no milestone named."
        }
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <Card className="p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <DisputeStatusBadge status={c.status} />
              <span className="text-body-sm text-text-muted" data-volatile>
                Opened {formatDateTime(c.created_at)}
                {c.origin === "CANCELLATION" ? ", when the project was cancelled" : ""}
              </span>
            </div>
            <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-2 text-body-sm">
              <dt className="text-text-muted">Opened by</dt>
              <dd className="text-text">{c.opener}</dd>
              <dt className="text-text-muted">Other side</dt>
              <dd className="text-text">{c.respondent}</dd>
              {c.subject ? (
                <>
                  <dt className="text-text-muted">About</dt>
                  <dd className="text-text">{c.subject}</dd>
                </>
              ) : null}
              <dt className="text-text-muted">Project</dt>
              <dd className="text-text">
                <Link
                  to={`/admin/projects/${c.project_id}`}
                  className="inline-flex min-h-11 min-w-11 items-center text-primary hover:underline lg:min-h-0 lg:min-w-0"
                >
                  {c.project_title}
                </Link>
              </dd>
            </dl>
            <h2 className="mt-5 text-body font-semibold text-text">The claim</h2>
            <p className="mt-1 whitespace-pre-line text-body text-text [overflow-wrap:anywhere]">
              {c.claim}
            </p>
            <p className="mt-2 text-body-sm text-text-muted">Asked for: {c.requested_outcome}</p>
          </Card>
          {c.outcome ? <OutcomeCard outcome={c.outcome} /> : null}
          <Tabs
            label="Case"
            value={tab}
            onValueChange={setTab}
            items={[
              {
                value: "statements",
                label: `Statements (${String(c.statements.length)})`,
                content: (
                  <Card className="mt-4">
                    <CardHeader title="Statements" />
                    <StatementsThread
                      statements={c.statements}
                      empty="Neither side has added a statement yet."
                    />
                  </Card>
                ),
              },
              {
                value: "evidence",
                label: "Evidence",
                content: (
                  <div className="mt-4">
                    <EvidenceTabs disputeId={c.id} tabs={c.evidence} admin />
                  </div>
                ),
              },
            ]}
          />
        </div>
        <div className="xl:sticky xl:top-20 xl:self-start">
          <DecisionCard key={`${c.id}-${c.status}`} c={c} />
        </div>
      </div>
    </>
  );
}
