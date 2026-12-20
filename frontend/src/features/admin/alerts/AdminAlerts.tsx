/**
 * Platform alerts (§13.5 screen 48; D190, D274). Open ones first, critical before the rest (a
 * status control in the URL, Open by default; "All" sends no status), severity and date filters,
 * a table that becomes cards on phones. An alert: what was found, its details, a link to what it
 * is about, then Resolve with a reason (no authenticator code: nothing about money or reputation
 * changes). If the problem is still there, the next check opens a new alert.
 */
import { Siren } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import type { AlertItem } from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { DataTable } from "@/components/ui/DataTable";
import { Badge, Breadcrumbs, Card, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FilterBar } from "@/components/ui/FilterBar";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { toast } from "@/components/ui/toast-store";
import { formatDate, formatDateTime, formatRelative } from "@/lib/format";
import {
  ALERT_SEVERITY_LABELS,
  ALERT_SEVERITY_TONE,
  ALERT_TYPE_LABELS,
  alertTypeLabel,
} from "../labels";
import { resolveAlert, useAlert, useAlertList, useRefreshAlerts } from "./api";

const SEVERITIES = (["CRITICAL", "HIGH", "MEDIUM", "LOW"] as const).map((s) => ({
  value: s,
  label: ALERT_SEVERITY_LABELS[s],
}));
const TYPES = Object.entries(ALERT_TYPE_LABELS).map(([value, label]) => ({ value, label }));
type StatusChoice = "OPEN" | "RESOLVED" | "ALL";

function SeverityBadge({ a }: { a: Pick<AlertItem, "severity"> }) {
  return <Badge tone={ALERT_SEVERITY_TONE[a.severity]}>{ALERT_SEVERITY_LABELS[a.severity]}</Badge>;
}

export function AlertQueue() {
  const [params, setParams] = useSearchParams();
  const status = (params.get("status") ?? "OPEN") as StatusChoice;
  const q = new URLSearchParams();
  if (status !== "ALL") q.set("status", status);
  for (const k of ["severity", "type", "from", "to"]) {
    const v = params.get(k);
    if (v) q.set(k, v);
  }
  const query = q.toString() ? `?${q.toString()}` : "";
  const pager = usePager(query);
  const list = useAlertList(query, pager.cursor);
  const setStatus = (v: StatusChoice) => {
    const next = new URLSearchParams(params);
    if (v === "OPEN") next.delete("status");
    else next.set("status", v);
    setParams(next);
  };
  const open = list.data?.open_by_severity ?? {};
  const openTotal = Object.values(open).reduce((a, b) => a + b, 0);
  return (
    <>
      <PageHeader
        title="Platform alerts"
        description="Problems the nightly checks and the platform itself found. Critical ones first."
      />
      <div className="mb-4 flex flex-col gap-3">
        <SegmentedControl<StatusChoice>
          label="Status"
          size="sm"
          value={status}
          onChange={setStatus}
          segments={[
            { value: "OPEN", label: openTotal ? `Open (${String(openTotal)})` : "Open" },
            { value: "RESOLVED", label: "Resolved" },
            { value: "ALL", label: "All" },
          ]}
        />
        <FilterBar
          filters={[
            { param: "severity", label: "Severity", options: SEVERITIES },
            { param: "type", label: "Kind", options: TYPES },
          ]}
          dates
        />
      </div>
      <Card>
        {list.isPending ? (
          <div className="flex flex-col gap-3 p-5">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : list.isError ? (
          <ErrorState
            requestId={list.error instanceof ApiError ? list.error.requestId : null}
            onRetry={() => void list.refetch()}
          />
        ) : list.data.items.length === 0 ? (
          <EmptyState
            icon={<Siren className="size-6" aria-hidden="true" />}
            title={
              status === "OPEN" && query === "?status=OPEN" ? "No open alerts" : "No alerts match"
            }
            description={
              status === "OPEN" && query === "?status=OPEN"
                ? "The ledger check runs nightly and the platform checks hourly; anything they find appears here."
                : "Choose another status, severity or dates."
            }
          />
        ) : (
          <>
            <DataTable<AlertItem>
              caption="Platform alerts, open and most severe first"
              rows={list.data.items}
              rowKey={(a) => a.id}
              rowHref={(a) => `/admin/alerts/${a.id}`}
              rowLabel={(a) => `Open the alert: ${alertTypeLabel(a.type)}`}
              columns={[
                {
                  key: "what",
                  header: "What",
                  cell: (a) => (
                    <span className="flex max-w-52 flex-col lg:max-w-md">
                      <span
                        className="truncate font-medium text-text"
                        title={alertTypeLabel(a.type)}
                      >
                        {alertTypeLabel(a.type)}
                      </span>
                      <span className="truncate text-caption text-text-muted">{a.message}</span>
                    </span>
                  ),
                },
                { key: "severity", header: "Severity", cell: (a) => <SeverityBadge a={a} /> },
                {
                  key: "seen",
                  header: "Last seen",
                  cell: (a) => (
                    <span data-volatile title={formatDateTime(a.last_seen_at)}>
                      {formatRelative(a.last_seen_at)}
                    </span>
                  ),
                },
                {
                  key: "status",
                  header: "Status",
                  cell: (a) => (a.status === "OPEN" ? "Open" : "Resolved"),
                },
              ]}
              card={(a) => ({
                title: alertTypeLabel(a.type),
                badge: <SeverityBadge a={a} />,
                facts: [
                  a.status === "OPEN" ? "Open" : "Resolved",
                  <span key="at" data-volatile>
                    {formatDate(a.created_at)}
                  </span>,
                ],
              })}
            />
            <Pagination
              pager={pager}
              nextCursor={list.data.next_cursor}
              total={list.data.total}
              noun="alert"
              backLabel="Back"
              nextLabel="More"
            />
          </>
        )}
      </Card>
    </>
  );
}

function detailValue(v: unknown): string {
  if (v === null || v === undefined) return "None";
  if (typeof v === "string" || typeof v === "number") return String(v);
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return JSON.stringify(v);
}

export function AlertPage() {
  const { alertId = "" } = useParams();
  const q = useAlert(alertId);
  const refresh = useRefreshAlerts();
  if (q.isPending) {
    return (
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <Skeleton className="h-64" />
        <Skeleton className="h-40" />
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
  const d = q.data;
  const a = d.alert;
  const details = Object.entries(d.details);
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[{ label: "Platform alerts", to: "/admin/alerts" }, { label: "Alert" }]}
          />
        }
        title={alertTypeLabel(a.type)}
        description={a.message}
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <Card className="p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <SeverityBadge a={a} />
            <span className="text-body-sm text-text-muted" data-volatile>
              First seen {formatDateTime(a.created_at)}, last seen {formatRelative(a.last_seen_at)}
            </span>
          </div>
          <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-body-sm">
            <dt className="text-text-muted">Kind</dt>
            <dd className="text-text">
              <code className="font-mono text-caption">{a.type}</code>
            </dd>
            {details.map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-text-muted">{k.replace(/_/g, " ")}</dt>
                <dd className="tabular text-text [overflow-wrap:anywhere]">{detailValue(v)}</dd>
              </div>
            ))}
          </dl>
          {d.link ? (
            <Button asChild variant="outline" className="mt-5">
              <Link to={d.link}>Open what it is about</Link>
            </Button>
          ) : null}
        </Card>
        <Card className="flex flex-col gap-4 p-5 xl:self-start">
          <h2 className="text-h4 font-semibold text-text">Resolution</h2>
          {a.status === "OPEN" ? (
            <>
              <p className="text-body-sm text-text-muted">
                Resolve it once it is dealt with. If the problem is still there, the next check
                opens a new alert.
              </p>
              <ReasonDialog
                trigger={<Button>Resolve alert</Button>}
                title="Resolve this alert"
                description="Say what was done. Other admins read it."
                label="Reason"
                actionLabel="Resolve alert"
                max={2000}
                onSubmit={async (reason) => {
                  await resolveAlert(a.id, reason);
                  await refresh();
                  toast({ tone: "success", title: "Alert resolved" });
                }}
              />
            </>
          ) : (
            <>
              <p className="text-body-sm text-text">
                Resolved{d.resolved_by ? ` by ${d.resolved_by}` : ""}
                {d.resolved_at ? (
                  <span data-volatile> on {formatDateTime(d.resolved_at)}</span>
                ) : null}
                .
              </p>
              {d.resolution_reason ? (
                <p className="whitespace-pre-line text-body-sm text-text-muted [overflow-wrap:anywhere]">
                  {d.resolution_reason}
                </p>
              ) : null}
            </>
          )}
        </Card>
      </div>
    </>
  );
}
