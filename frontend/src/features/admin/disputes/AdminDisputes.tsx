/**
 * Admin disputes (§13.5 screen 49; D268–D271, D287, D291). The queue: filters in the URL, oldest
 * first, a table that becomes cards on phones. A case: the disputed milestone and amount, the
 * claim, the statements and the evidence tabs (everything captured, deleted messages included);
 * the decision card (sticky on desktop, below on phones) offers only the outcomes this case
 * allows, the partial percentage with the amounts it produces, a new split, a reason of
 * 20–2000 characters, then a preview of the postings; confirming sends the preview's hash with
 * an `Idempotency-Key` and asks for an authenticator code if the step-up has lapsed.
 *
 * From Phase 14 (§25.6) a case has five stages: the page adds the stage line, who handles it, the
 * offers, questions, decisions, appeals and private notes, and the decision record. A case opened
 * before keeps its decision card (`process` is null).
 */
import { Gavel } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import type {
  AdminCaseProcess,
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
import {
  disputeCategoryLabel,
  disputeStatusLabel,
  offerLabel,
  outcomeLabel,
  resultLabel,
} from "@/features/disputes/labels";
import { Claim } from "@/features/disputes/Claim";
import { DecisionRecord, AppealItem } from "@/features/disputes/Decisions";
import { FactsList } from "@/features/disputes/Offers";
import { PreviewTable } from "@/features/disputes/OutcomeFields";
import { StageLine } from "@/features/disputes/StageLine";
import { formatDate, formatDateTime, formatMoney, formatRelative } from "@/lib/format";
import { textLength } from "@/lib/text";
import { CaseDesk, Notes } from "./CaseDesk";
import { CaseIntegrity, RetentionCard } from "./Integrity";
import { Appeals, DisputeOverviewCard } from "./Overview";
import { RecordForm, newRecord, type RecordDraft } from "./RecordForm";

const STATUS_OPTIONS = [
  { value: "OPEN", label: "Not decided" },
  ...(
    [
      "NEGOTIATION", "EVIDENCE", "UNDER_REVIEW", "APPEAL_WINDOW", "APPEALED", "SETTLED", "RESOLVED",
      "WITHDRAWN", "CLOSED",
    ] as const
  ).map((s) => ({ value: s, label: disputeStatusLabel(s) })),
]; // prettier-ignore
const SHOW_OPTIONS = [
  { value: "MINE", label: "Yours" },
  { value: "UNASSIGNED", label: "Unassigned" },
  { value: "SENIOR_REVIEW", label: "Senior review" },
  { value: "OVERDUE", label: "Overdue" },
];
const CATEGORY_OPTIONS =
  ([
    "MILESTONE_QUALITY", "PAYMENT", "PAYMENT_SPLIT", "UNFAIR_REVIEW", "MEMBER_LEFT", "SCOPE",
    "DEADLINE", "COMMUNICATION", "ABANDONMENT", "INTELLECTUAL_PROPERTY", "CONFIDENTIALITY",
    "MISCONDUCT", "OTHER",
  ] as const) // prettier-ignore
    .map((c) => ({ value: c, label: disputeCategoryLabel(c) }));

export function DisputeQueue() {
  const [params] = useSearchParams();
  const query = filterQuery(params, ["status", "category", "show", "q"]);
  const pager = usePager(query);
  const q = useDisputeQueue(query, pager.cursor);
  return (
    <>
      <PageHeader
        title="Disputes"
        description="Oldest first, so the case waiting longest is decided first."
      />
      <div className="mb-6 flex flex-col gap-6">
        <DisputeOverviewCard />
        <Appeals />
        <RetentionCard />
      </div>
      <FilterBar
        search={{ label: "Search by project" }}
        filters={[
          { param: "status", label: "Status", options: STATUS_OPTIONS },
          { param: "category", label: "Category", options: CATEGORY_OPTIONS },
          { param: "show", label: "Cases", options: SHOW_OPTIONS },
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
                // Who opened and who handles it are on the case; at tablet width the table
                // keeps what decides the order of work (seven columns don't fit).
                {
                  key: "opener",
                  header: "Opened by",
                  cell: (d) => d.opener,
                  className: "hidden lg:table-cell",
                },
                {
                  key: "amount",
                  header: "Held",
                  numeric: true,
                  cell: (d) => (d.amount_paisa ? formatMoney(d.amount_paisa) : "None"),
                },
                {
                  key: "admin",
                  header: "Handled by",
                  cell: (d) => d.assigned_to ?? "Nobody yet",
                  className: "hidden lg:table-cell",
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
                  d.assigned_to ? `With ${d.assigned_to}` : "Nobody handles it yet",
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

/** A case from before Phase 14: one decision, carried out at once (D409). */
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

/** What the five stages add to a case, a tab each. */
function processTabs(c: AdminDisputeDetail, p: AdminCaseProcess, words: Record<string, string>) {
  const none = (text: string) => <p className="px-5 py-4 text-body-sm text-text-muted">{text}</p>;
  return [
    {
      value: "talks",
      label: `Offers and questions (${String(p.offers.length + p.questions.length)})`,
      content: (
        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader title="Settlement offers" />
            {p.offers.length ? (
              <ol className="divide-y divide-border">
                {p.offers.map((o) => (
                  <li key={o.id} className="px-5 py-4">
                    <p className="font-medium text-text">
                      {resultLabel(o.outcome.kind)}, {offerLabel(o.status).toLowerCase()}
                    </p>
                    <p className="text-caption text-text-muted" data-volatile>
                      {o.offered_by}, {formatDateTime(o.created_at)}
                    </p>
                    <FactsList facts={o.outcome} />
                    {o.message ? <p className="mt-1 text-body-sm text-text">{o.message}</p> : null}
                  </li>
                ))}
              </ol>
            ) : (
              none("No offers were made.")
            )}
          </Card>
          <Card>
            <CardHeader title="Questions to the parties" />
            {p.questions.length ? (
              <ol className="divide-y divide-border">
                {p.questions.map((x) => (
                  <li key={x.id} className="px-5 py-4">
                    <p className="text-body text-text [overflow-wrap:anywhere]">{x.question}</p>
                    <p className="text-caption text-text-muted" data-volatile>
                      To {x.addressed_name}.{" "}
                      {x.status === "OPEN"
                        ? `Answer due ${formatDateTime(x.due_at)}.`
                        : x.status === "ANSWERED"
                          ? "Answered; see Statements."
                          : "Not answered in time."}
                    </p>
                  </li>
                ))}
              </ol>
            ) : (
              none("No questions were asked.")
            )}
          </Card>
        </div>
      ),
    },
    {
      value: "decisions",
      label: `Decisions (${String(p.decisions.length)})`,
      content: (
        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader
              title="Decisions"
              description={
                p.accepted_by.length ? `Accepted by ${p.accepted_by.join(", ")}.` : undefined
              }
            />
            {p.decisions.length ? (
              <div className="divide-y divide-border">
                {p.decisions.map((d) => (
                  <DecisionRecord key={d.id} decision={d} terms={words} />
                ))}
              </div>
            ) : (
              none("Not decided yet.")
            )}
          </Card>
          {p.appeals.length ? (
            <Card>
              <CardHeader title="Appeals" />
              <ol className="divide-y divide-border">
                {p.appeals.map((a) => (
                  <AppealItem key={a.id} appeal={a} />
                ))}
              </ol>
            </Card>
          ) : null}
        </div>
      ),
    },
    {
      value: "notes",
      label: `Notes (${String(p.notes.length)})`,
      content: <Notes caseId={c.id} process={p} />,
    },
  ];
}

export function DisputeCasePage() {
  const { disputeId = "" } = useParams();
  const q = useDisputeCase(disputeId);
  const [tab, setTab] = useState("statements");
  // Kept here: reading the evidence in another tab must not lose what was written.
  const [draft, setDraft] = useState<RecordDraft | null>(null);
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
  const p = c.process;
  const reviewing = p?.appeals.find((a) => a.status === "UNDER_REVIEW");
  const deciding = p !== null && (p.can_decide_now || p.can_decide_appeal);
  const words = Object.fromEntries((p?.agreement_terms ?? []).map((t) => [t.key, t.text]));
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
          {p ? (
            <Card className="p-5">
              <StageLine
                status={c.status}
                category={c.category}
                deadline={c.stage_deadline}
                skipped={c.origin === "ADMIN"}
              />
            </Card>
          ) : null}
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
            <div className="mt-5">
              <Claim claim={c.claim} asked={c.requested_outcome} process={p} />
            </div>
          </Card>
          {c.outcome ? <OutcomeCard outcome={c.outcome} /> : null}
          <Tabs
            label="Case"
            value={tab === "decide" && !deciding ? "statements" : tab}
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
              ...(p ? processTabs(c, p, words) : []),
              {
                value: "records",
                label: "Records",
                content: <CaseIntegrity caseId={c.id} senior={p?.you_are_senior ?? false} />,
              },
              ...(p && deciding
                ? [
                    {
                      value: "decide",
                      label: p.can_decide_appeal ? "Decide appeal" : "Decide",
                      content: (
                        <RecordForm
                          key={`${c.id}-${c.status}`}
                          c={c}
                          process={p}
                          {...(p.can_decide_appeal && reviewing ? { appealId: reviewing.id } : {})}
                          draft={draft ?? newRecord(c)}
                          onChange={setDraft}
                        />
                      ),
                    },
                  ]
                : []),
            ]}
          />
        </div>
        <div className="xl:sticky xl:top-20 xl:self-start">
          {p ? (
            <CaseDesk
              c={c}
              process={p}
              onDecide={() => {
                setTab("decide");
              }}
            />
          ) : (
            <DecisionCard key={`${c.id}-${c.status}`} c={c} />
          )}
        </div>
      </div>
    </>
  );
}
