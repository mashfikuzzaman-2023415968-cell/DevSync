/**
 * Integrity flags and review contests (§13.5 screen 47; D229, D235, D269–D272, D302).
 *
 * Flags: open ones first (a status control above the table, kept in the URL), grouped by rule,
 * oldest first, with a rule filter whose counts come from the server. A flag: what was detected
 * in words (an R3 circle also as a picture with a table alternative), the revealed reviews it
 * concerns (hidden ones only as a count), each developer's reputation before and after confirming
 * (nothing is written until the admin decides), then Confirm (reason, authenticator code,
 * optional suspension of everyone it names) or Dismiss (reason). A flag about the admin is
 * read-only. Contests are the second tab: the review, the reviewee's reason, Uphold or Reject.
 */
import { Flag, Scale } from "lucide-react";
import { useState } from "react";
import { Link, NavLink, useParams, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import type {
  ContestDetail,
  ContestItem,
  ContestStatus,
  FlagDetail,
  FlagItem,
  FlagRule,
  FlagStatus,
} from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { Checkbox } from "@/components/ui/Choice";
import { DataTable } from "@/components/ui/DataTable";
import { Badge, Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { cn } from "@/lib/cn";
import { formatDate, formatDateTime, formatRelative, formatScore } from "@/lib/format";
import {
  CONTEST_STATUS_LABELS,
  CONTEST_STATUS_TONE,
  FLAG_DETAIL_LABELS,
  FLAG_RULE_LABELS,
  FLAG_STATUS_LABELS,
  FLAG_STATUS_TONE,
} from "../labels";
import {
  confirmFlag,
  decideContest,
  dismissFlag,
  useContest,
  useContestQueue,
  useFlag,
  useFlagQueue,
  useRefreshIntegrity,
} from "./api";
import { RingView } from "./RingView";
import { usePolicy } from "@/features/policies/api";
import {
  newSanction,
  SanctionFields,
  sanctionTodo,
  toSuspension,
} from "@/features/sanctions/SanctionFields";

const RULES = Object.keys(FLAG_RULE_LABELS) as FlagRule[];
const ALL_RULES = "__all";

/** "Flags" and "Review contests": two pages of one area, as tabs. */
function IntegrityTabs() {
  const tab = ({ isActive }: { isActive: boolean }) =>
    cn(
      "inline-flex min-h-11 min-w-11 items-center border-b-2 px-3 text-body-sm",
      isActive
        ? "border-primary font-medium text-text"
        : "border-transparent text-text-muted hover:text-text",
    );
  return (
    <nav aria-label="Integrity" className="mb-6 border-b border-border">
      <ul className="flex gap-1">
        <li>
          <NavLink to="/admin/flags" className={tab}>
            Flags
          </NavLink>
        </li>
        <li>
          <NavLink to="/admin/contests" className={tab}>
            Review contests
          </NavLink>
        </li>
      </ul>
    </nav>
  );
}

/** The status control: Open unless the URL says otherwise; "All" sends no status (D302). */
function useStatusParam<T extends string>(fallback: T): [T | "ALL", (v: T | "ALL") => void] {
  const [params, setParams] = useSearchParams();
  const value = (params.get("status") ?? fallback) as T | "ALL";
  const set = (v: T | "ALL") => {
    const next = new URLSearchParams(params);
    if (v === fallback) next.delete("status");
    else next.set("status", v);
    setParams(next);
  };
  return [value, set];
}

function apiQuery(status: string, extra: Record<string, string | null>): string {
  const q = new URLSearchParams();
  if (status !== "ALL") q.set("status", status);
  for (const [k, v] of Object.entries(extra)) if (v) q.set(k, v);
  const s = q.toString();
  return s ? `?${s}` : "";
}

function QueueSkeleton() {
  return (
    <div className="flex flex-col gap-3 p-5">
      {[0, 1, 2, 3].map((i) => (
        <Skeleton key={i} className="h-11" />
      ))}
    </div>
  );
}

function names(f: FlagItem): string {
  return f.subjects.map((s) => s.name).join(", ");
}

// --------------------------------------------------------------------------- flag queue

export function FlagQueue() {
  const [params, setParams] = useSearchParams();
  const [status, setStatus] = useStatusParam<FlagStatus>("OPEN");
  const rule = params.get("rule");
  const query = apiQuery(status, { rule });
  const pager = usePager(query);
  const q = useFlagQueue(query, pager.cursor);
  const counts = q.data?.open_by_rule ?? {};
  return (
    <>
      <PageHeader
        title="Integrity flags"
        description="Patterns in reviews and bids worth a look. A flagged review counts at reduced weight until you decide; nothing else changes."
      />
      <IntegrityTabs />
      <div className="mb-4 flex flex-col gap-3">
        <SegmentedControl<FlagStatus | "ALL">
          label="Status"
          size="sm"
          value={status}
          onChange={setStatus}
          segments={[
            { value: "OPEN", label: "Open" },
            { value: "CONFIRMED", label: "Confirmed" },
            { value: "DISMISSED", label: "Dismissed" },
            { value: "ALL", label: "All" },
          ]}
        />
        {/* Rule names are long: a wide select of its own rather than the 12 rem FilterBar one. */}
        <div className="w-full max-w-2xl">
          <Select
            aria-label="Rule"
            value={rule ?? ALL_RULES}
            onChange={(v) => {
              const next = new URLSearchParams(params);
              if (v === ALL_RULES) next.delete("rule");
              else next.set("rule", v);
              setParams(next);
            }}
            options={[
              { value: ALL_RULES, label: "All rules" },
              ...RULES.map((r) => ({
                value: r,
                label: counts[r]
                  ? `${FLAG_RULE_LABELS[r]} (${String(counts[r])} open)`
                  : FLAG_RULE_LABELS[r],
              })),
            ]}
          />
        </div>
      </div>
      <Card>
        {q.isPending ? (
          <QueueSkeleton />
        ) : q.isError ? (
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        ) : q.data.items.length === 0 ? (
          <EmptyState
            icon={<Flag className="size-6" aria-hidden="true" />}
            title={status === "OPEN" && !rule ? "No open flags" : "No flags match"}
            description={
              status === "OPEN" && !rule
                ? "The nightly check raises a flag when it finds a pattern worth a look."
                : "Choose another status or rule to see more."
            }
          />
        ) : (
          <>
            <DataTable<FlagItem>
              caption="Integrity flags, grouped by rule, oldest first"
              rows={q.data.items}
              rowKey={(f) => f.id}
              rowHref={(f) => `/admin/flags/${f.id}`}
              rowLabel={(f) => `Open the flag about ${names(f)}`}
              columns={[
                {
                  key: "rule",
                  header: "What was found",
                  cell: (f) => <span className="font-medium text-text">{f.rule_label}</span>,
                },
                { key: "who", header: "About", cell: names },
                {
                  key: "seen",
                  header: "Last seen",
                  cell: (f) => (
                    <span data-volatile title={formatDateTime(f.last_seen_at)}>
                      {formatRelative(f.last_seen_at)}
                    </span>
                  ),
                },
                {
                  key: "status",
                  header: "Status",
                  cell: (f) => (
                    <Badge tone={FLAG_STATUS_TONE[f.status]}>{FLAG_STATUS_LABELS[f.status]}</Badge>
                  ),
                },
              ]}
              card={(f) => ({
                title: f.rule_label,
                badge: (
                  <Badge tone={FLAG_STATUS_TONE[f.status]}>{FLAG_STATUS_LABELS[f.status]}</Badge>
                ),
                facts: [
                  names(f),
                  <span key="seen" data-volatile>
                    First seen {formatDate(f.created_at)}
                  </span>,
                ],
              })}
            />
            <Pagination
              pager={pager}
              nextCursor={q.data.next_cursor}
              total={q.data.total}
              noun="flag"
              backLabel="Earlier"
              nextLabel="Later"
            />
          </>
        )}
      </Card>
    </>
  );
}

// --------------------------------------------------------------------------- one flag

function detailValue(key: string, value: unknown, f: FlagDetail): string {
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return String(value.length);
  if (value === null || value === undefined) return "Not measured";
  if (key === "client") {
    return f.flag.subjects.find((s) => s.id === value)?.name ?? "Another account";
  }
  if (key === "project_id") return "See the reviews below";
  if (typeof value === "object") return JSON.stringify(value);
  const text = typeof value === "string" || typeof value === "number" ? String(value) : "";
  if (key === "similarity") return `${formatScore(Number(text))}%`;
  if (key === "pi_hat" || key === "mean_rating" || key === "lowest_inside_share") {
    const n = Number(text);
    if (!Number.isFinite(n)) return text;
    return key === "mean_rating" ? n.toFixed(2) : `${formatScore(n)} of 100`;
  }
  return text;
}

/** Two scored coding solutions are alike (D331): never about reputation or reviews. */
const isCoding = (f: FlagDetail) => f.flag.rule === "CODE_SIMILARITY";

function Detected({ f }: { f: FlagDetail }) {
  const coding = isCoding(f);
  const entries = Object.entries(f.details).filter(
    ([k]) => k !== "edges" && !(coding && k.endsWith("_id")),
  );
  const session = f.details.attempt_id;
  const edges = Array.isArray(f.details.edges) ? (f.details.edges as [string, string][]) : [];
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Badge tone={FLAG_STATUS_TONE[f.flag.status]}>{FLAG_STATUS_LABELS[f.flag.status]}</Badge>
        <span className="text-body-sm text-text-muted" data-volatile>
          First seen {formatDateTime(f.flag.created_at)}, last seen{" "}
          {formatRelative(f.flag.last_seen_at)}
        </span>
      </div>
      <h2 className="mt-5 text-body font-semibold text-text">About</h2>
      <ul className="mt-1 flex flex-wrap gap-2">
        {f.flag.subjects.map((s) => (
          <li key={s.id}>
            {s.kind === "USER" ? (
              <Link
                to={`/admin/users/${s.id}`}
                className="inline-flex min-h-11 min-w-11 items-center rounded-md border border-border px-3 text-body-sm text-text hover:bg-surface-2 lg:min-h-9"
              >
                {s.name}
              </Link>
            ) : (
              <span className="inline-flex min-h-9 items-center rounded-md border border-border px-3 text-body-sm text-text">
                {s.name}
              </span>
            )}
          </li>
        ))}
      </ul>
      {entries.length ? (
        <>
          <h2 className="mt-5 text-body font-semibold text-text">What was detected</h2>
          <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-body-sm">
            {entries.map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-text-muted">{FLAG_DETAIL_LABELS[k] ?? k}</dt>
                <dd className="tabular text-text [overflow-wrap:anywhere]">
                  {detailValue(k, v, f)}
                </dd>
              </div>
            ))}
          </dl>
        </>
      ) : null}
      {coding && typeof session === "string" ? (
        <Button asChild variant="outline" className="mt-5">
          <Link to={`/admin/assessments/coding/${session}`}>Compare the two solutions</Link>
        </Button>
      ) : null}
      {f.flag.rule === "R3" && edges.length ? (
        <>
          <h2 className="mt-5 text-body font-semibold text-text">The circle</h2>
          <div className="mt-2">
            <RingView nodes={f.flag.subjects} edges={edges} />
          </div>
        </>
      ) : null}
    </Card>
  );
}

function Effect({ f }: { f: FlagDetail }) {
  if (f.flag.status !== "OPEN") return null;
  if (f.effect_note)
    return (
      <Card className="p-5">
        <h2 className="text-h4 font-semibold text-text">If you confirm</h2>
        <p className="mt-2 text-body-sm text-text">{f.effect_note}</p>
        <p className="mt-1 text-body-sm text-text-muted">
          The developer is told, and can’t start a scored coding assessment for 180 days.
        </p>
      </Card>
    );
  const score = (v: string | undefined) => (v === undefined ? "None" : formatScore(Number(v)));
  return (
    <Card>
      <CardHeader
        title="If you confirm"
        description="Each affected developer’s reputation now and after the flagged reviews stop counting. Nothing changes until you decide."
      />
      {f.effect.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">
          No developer’s reputation changes: the flagged reviews aren’t counted in any completed
          project yet.
        </p>
      ) : (
        <div className="overflow-x-auto px-5 pb-5">
          <table className="w-full text-body-sm">
            <caption className="sr-only">Reputation before and after confirming</caption>
            <thead>
              <tr className="border-b border-border text-left text-text-muted">
                <th scope="col" className="py-1.5 font-medium">
                  Developer
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  Reputation now
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  After
                </th>
              </tr>
            </thead>
            <tbody>
              {f.effect.map((e) => (
                <tr key={e.developer_id} className="border-b border-border last:border-0">
                  <td className="py-1.5 text-text">{e.name}</td>
                  <td className="py-1.5 text-right tabular text-text">{score(e.before.p)}</td>
                  <td className="py-1.5 text-right tabular text-text">{score(e.after.p)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Reviews({ f }: { f: FlagDetail }) {
  if (isCoding(f)) return null;
  return (
    <Card>
      <CardHeader
        title="Reviews it concerns"
        description={
          f.hidden_reviews
            ? `${String(f.hidden_reviews)} more ${f.hidden_reviews === 1 ? "is" : "are"} still hidden until everyone on the project has reviewed; hidden reviews are never shown here.`
            : undefined
        }
      />
      {f.reviews.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">No revealed reviews.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {f.reviews.map((r) => (
            <li key={r.id} className="py-3">
              <p className="text-body-sm text-text">
                <span className="font-medium">{r.reviewer}</span> about{" "}
                <span className="font-medium">{r.reviewee}</span>, {r.overall} of 5
              </p>
              <p className="text-caption text-text-muted">{r.project_title}</p>
              {r.comment ? (
                <p className="mt-1 whitespace-pre-line text-body-sm text-text [overflow-wrap:anywhere]">
                  {r.comment}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

const DECISION = {
  reviews: {
    both: "Confirming stops the flagged reviews counting and re-runs the affected projects’ reputation. Dismissing counts them in full again.",
    confirm: "The flagged reviews stop counting and the affected projects’ reputation is re-run.",
    dismiss:
      "The flagged reviews count in full again and the affected projects’ reputation is re-run.",
  },
  coding: {
    both: "Compare the two solutions first: people can solve a task the same way on their own. Confirming voids the coding session. Dismissing changes nothing.",
    confirm: "The session’s score stops counting and the developer is told.",
    dismiss: "The session keeps its score. This pair won’t be flagged again.",
  },
} as const;

function FlagDecision({ f }: { f: FlagDetail }) {
  const refresh = useRefreshIntegrity();
  const [suspend, setSuspend] = useState(false);
  const [draft, setDraft] = useState(() => newSanction("SUSPENSION"));
  const policy = usePolicy("RIGHTS_POLICY", null, suspend);
  const missing = suspend ? sanctionTodo(draft) : [];
  if (!f.can_decide) {
    return (
      <Card className="flex flex-col gap-3 p-5">
        <h2 className="text-h4 font-semibold text-text">Decision</h2>
        {f.flag.status === "OPEN" ? (
          <Alert tone="info">{f.cannot_reason}</Alert>
        ) : (
          <>
            <p className="text-body-sm text-text">
              {FLAG_STATUS_LABELS[f.flag.status]}
              {f.decided_by ? ` by ${f.decided_by}` : ""}
              {f.decided_at ? <span data-volatile> on {formatDateTime(f.decided_at)}</span> : null}.
            </p>
            {f.reason ? (
              <p className="whitespace-pre-line text-body-sm text-text-muted [overflow-wrap:anywhere]">
                {f.reason}
              </p>
            ) : null}
          </>
        )}
      </Card>
    );
  }
  const people = f.flag.subjects.filter((s) => s.kind === "USER").length;
  const words = DECISION[isCoding(f) ? "coding" : "reviews"];
  return (
    <Card className="flex flex-col gap-4 p-5">
      <h2 className="text-h4 font-semibold text-text">Decision</h2>
      <p className="text-body-sm text-text-muted">{words.both} Either way, write down why.</p>
      <div className="flex flex-col gap-2 sm:flex-row xl:flex-col">
        <ReasonDialog
          trigger={<Button variant="destructive">Confirm flag</Button>}
          title="Confirm this flag"
          description={`${words.confirm} You’ll be asked for an authenticator code.`}
          label="Reason"
          actionLabel="Confirm flag"
          max={2000}
          destructive
          stepUp
          ready={missing.length === 0}
          onSubmit={async (reason) => {
            const suspension = suspend ? toSuspension(draft) : null;
            const out = await confirmFlag(f.flag.id, reason, suspension);
            await refresh();
            toast({
              tone: "success",
              title: "Flag confirmed",
              ...(out.suspended > 0
                ? {
                    description: `${String(out.suspended)} account${out.suspended === 1 ? "" : "s"} suspended.`,
                  }
                : {}),
            });
          }}
        >
          {people ? (
            <>
              <Checkbox
                label="Also suspend the accounts it names"
                description="They’re signed out everywhere, told why, and can appeal."
                checked={suspend}
                onCheckedChange={(v) => {
                  setSuspend(v === true);
                }}
              />
              {suspend ? (
                <SanctionFields
                  draft={draft}
                  kinds={["SUSPENSION"]}
                  sections={policy.data?.sections ?? []}
                  onChange={setDraft}
                />
              ) : null}
              {missing.length ? (
                <p className="text-body-sm text-text-muted">Still needed: {missing.join(", ")}.</p>
              ) : null}
            </>
          ) : null}
        </ReasonDialog>
        <ReasonDialog
          trigger={<Button variant="outline">Dismiss flag</Button>}
          title="Dismiss this flag"
          description={words.dismiss}
          label="Reason"
          actionLabel="Dismiss flag"
          max={2000}
          onSubmit={async (reason) => {
            await dismissFlag(f.flag.id, reason);
            await refresh();
            toast({ tone: "success", title: "Flag dismissed" });
          }}
        />
      </div>
    </Card>
  );
}

function DetailSkeleton() {
  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
      <Skeleton className="h-96" />
      <Skeleton className="h-48" />
    </div>
  );
}

export function FlagPage() {
  const { flagId = "" } = useParams();
  const q = useFlag(flagId);
  if (q.isPending) return <DetailSkeleton />;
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
  const f = q.data;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[{ label: "Integrity flags", to: "/admin/flags" }, { label: "Flag" }]}
          />
        }
        title={f.flag.rule_label}
        description={`About ${names(f.flag)}.`}
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <Detected f={f} />
          <Effect f={f} />
          <Reviews f={f} />
        </div>
        <div className="xl:sticky xl:top-20 xl:self-start">
          <FlagDecision key={`${f.flag.id}-${f.flag.status}`} f={f} />
        </div>
      </div>
    </>
  );
}

// --------------------------------------------------------------------------- contests

function ContestBadge({ status }: { status: ContestStatus }) {
  return <Badge tone={CONTEST_STATUS_TONE[status]}>{CONTEST_STATUS_LABELS[status]}</Badge>;
}

export function ContestQueue() {
  const [status, setStatus] = useStatusParam<ContestStatus>("OPEN");
  const query = apiQuery(status, {});
  const pager = usePager(query);
  const q = useContestQueue(query, pager.cursor);
  return (
    <>
      <PageHeader
        title="Integrity flags"
        description="Reviews a developer or client says are unfair. A contested review doesn’t count until you decide."
      />
      <IntegrityTabs />
      <div className="mb-4">
        <SegmentedControl<ContestStatus | "ALL">
          label="Status"
          size="sm"
          value={status}
          onChange={setStatus}
          segments={[
            { value: "OPEN", label: "Waiting" },
            { value: "UPHELD", label: "Upheld" },
            { value: "REJECTED", label: "Not upheld" },
            { value: "ALL", label: "All" },
          ]}
        />
      </div>
      <Card>
        {q.isPending ? (
          <QueueSkeleton />
        ) : q.isError ? (
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        ) : q.data.items.length === 0 ? (
          <EmptyState
            icon={<Scale className="size-6" aria-hidden="true" />}
            title={status === "OPEN" ? "No contests waiting" : "No contests match"}
            description={
              status === "OPEN"
                ? "A contest appears here when someone says a review about them is unfair."
                : "Choose another status to see more."
            }
          />
        ) : (
          <>
            <DataTable<ContestItem>
              caption="Review contests, oldest first"
              rows={q.data.items}
              rowKey={(c) => c.id}
              rowHref={(c) => `/admin/contests/${c.id}`}
              rowLabel={(c) =>
                `Open the contest of ${c.reviewer}’s review about ${c.reviewee} on ${c.project_title}`
              }
              columns={[
                {
                  key: "project",
                  header: "Project",
                  cell: (c) => <span className="font-medium text-text">{c.project_title}</span>,
                },
                {
                  key: "review",
                  header: "Review",
                  cell: (c) => `${c.reviewer} about ${c.reviewee}`,
                },
                {
                  key: "age",
                  header: "Contested",
                  cell: (c) => (
                    <span data-volatile title={formatDateTime(c.created_at)}>
                      {formatRelative(c.created_at)}
                    </span>
                  ),
                },
                {
                  key: "status",
                  header: "Status",
                  cell: (c) => <ContestBadge status={c.status} />,
                },
              ]}
              card={(c) => ({
                title: c.project_title,
                badge: <ContestBadge status={c.status} />,
                facts: [
                  `${c.reviewer} about ${c.reviewee}`,
                  <span key="age" data-volatile>
                    {formatDate(c.created_at)}
                  </span>,
                ],
              })}
            />
            <Pagination
              pager={pager}
              nextCursor={q.data.next_cursor}
              total={q.data.total}
              noun="contest"
              backLabel="Earlier"
              nextLabel="Later"
            />
          </>
        )}
      </Card>
    </>
  );
}

function ContestDecision({ c }: { c: ContestDetail }) {
  const refresh = useRefreshIntegrity();
  if (!c.can_decide) {
    return (
      <Card className="flex flex-col gap-3 p-5">
        <h2 className="text-h4 font-semibold text-text">Decision</h2>
        {c.contest.status === "OPEN" ? (
          <Alert tone="info">
            {c.cannot_reason}
            {c.evidence_closes_at ? (
              <span data-volatile> It closes {formatDateTime(c.evidence_closes_at)}.</span>
            ) : null}
          </Alert>
        ) : (
          <>
            <ContestBadge status={c.contest.status} />
            {c.decision_reason ? (
              <p className="whitespace-pre-line text-body-sm text-text-muted [overflow-wrap:anywhere]">
                {c.decision_reason}
              </p>
            ) : null}
            {c.decided_at ? (
              <p className="text-caption text-text-muted" data-volatile>
                Decided {formatDateTime(c.decided_at)}
              </p>
            ) : null}
          </>
        )}
      </Card>
    );
  }
  const decide = (outcome: "UPHELD" | "REJECTED", done: string) => async (reason: string) => {
    await decideContest(c.contest.id, outcome, reason);
    await refresh();
    toast({ tone: "success", title: done });
  };
  return (
    <Card className="flex flex-col gap-4 p-5">
      <h2 className="text-h4 font-semibold text-text">Decision</h2>
      <p className="text-body-sm text-text-muted">
        Upholding removes the review from every score. Not upholding makes it count again. Both
        sides read your reason{c.contest.dispute_id ? ", and it decides the dispute too" : ""}.
      </p>
      <div className="flex flex-col gap-2 sm:flex-row xl:flex-col">
        <ReasonDialog
          trigger={<Button>Uphold and remove the review</Button>}
          title="Uphold this contest"
          description="The review is removed from every score and the project’s reputation is re-run. You’ll be asked for an authenticator code."
          label="Reason"
          actionLabel="Uphold contest"
          max={2000}
          stepUp
          onSubmit={decide("UPHELD", "Contest upheld")}
        />
        <ReasonDialog
          trigger={<Button variant="outline">Keep the review</Button>}
          title="Keep this review"
          description="The review counts again and the project’s reputation is re-run. You’ll be asked for an authenticator code."
          label="Reason"
          actionLabel="Keep review"
          max={2000}
          stepUp
          onSubmit={decide("REJECTED", "Review kept")}
        />
      </div>
    </Card>
  );
}

export function ContestPage() {
  const { contestId = "" } = useParams();
  const q = useContest(contestId);
  if (q.isPending) return <DetailSkeleton />;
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
  const r = c.review;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[{ label: "Review contests", to: "/admin/contests" }, { label: "Contest" }]}
          />
        }
        title={`${c.contest.reviewer}’s review about ${c.contest.reviewee}`}
        description={`On ${c.contest.project_title}.`}
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <Card className="p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <ContestBadge status={c.contest.status} />
              <span className="text-body-sm text-text-muted" data-volatile>
                Contested {formatDateTime(c.contest.created_at)}
              </span>
            </div>
            <h2 className="mt-5 text-body font-semibold text-text">
              Why {c.contest.reviewee} says it’s unfair
            </h2>
            <p className="mt-1 whitespace-pre-line text-body text-text [overflow-wrap:anywhere]">
              {c.reason}
            </p>
            {c.evidence_ids.length ? (
              <p className="mt-2 text-body-sm text-text-muted">
                {c.evidence_ids.length} project file{c.evidence_ids.length === 1 ? "" : "s"}{" "}
                attached as evidence.
              </p>
            ) : null}
            {c.contest.dispute_id ? (
              <p className="mt-3 text-body-sm">
                <Link
                  to={`/admin/disputes/${c.contest.dispute_id}`}
                  className="inline-flex min-h-11 min-w-11 items-center text-primary hover:underline lg:min-h-0 lg:min-w-0"
                >
                  Open the dispute it filed
                </Link>
              </p>
            ) : null}
          </Card>
          <Card>
            <CardHeader title="The review" />
            {r ? (
              <div className="px-5 pb-5">
                <p className="text-body-sm text-text">
                  <span className="font-medium">{r.reviewer}</span> about{" "}
                  <span className="font-medium">{r.reviewee}</span>, {r.overall} of 5
                </p>
                {r.comment ? (
                  <p className="mt-2 whitespace-pre-line text-body text-text [overflow-wrap:anywhere]">
                    {r.comment}
                  </p>
                ) : (
                  <p className="mt-2 text-body-sm text-text-muted">No comment.</p>
                )}
              </div>
            ) : (
              <p className="px-5 pb-5 text-body-sm text-text-muted">
                The review isn’t revealed, so its content isn’t shown.
              </p>
            )}
          </Card>
        </div>
        <div className="xl:sticky xl:top-20 xl:self-start">
          <ContestDecision key={`${c.contest.id}-${c.contest.status}`} c={c} />
        </div>
      </div>
    </>
  );
}
