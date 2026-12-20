/**
 * The audit log (§13.5 screen 55; D278). Newest first, 50 a page; filters in the URL (action
 * prefix, whole Asia/Dhaka days, and actor or entity when a link brings them); each entry opens
 * to show what changed (already redacted by the server). "Check the chain" recomputes every
 * row's hash and says "Chain intact, N rows" or the first broken row; "Download CSV" exports the
 * same filters. Read-only: the log can't be changed.
 */
import { useMutation, useQuery } from "@tanstack/react-query";
import { FileClock, ShieldCheck, ShieldX } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { api, API_BASE, ApiError } from "@/api/client";
import type { AuditEntry, AuditPage, ChainCheck } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Card, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FilterBar } from "@/components/ui/FilterBar";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { formatDateTime } from "@/lib/format";

const PARAMS = ["action", "actor_id", "entity_type", "entity_id", "from", "to"] as const;

function query(params: URLSearchParams): string {
  const q = new URLSearchParams();
  for (const k of PARAMS) {
    const v = params.get(k);
    if (v) q.set(k, v);
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

function Entry({ e }: { e: AuditEntry }) {
  const [open, setOpen] = useState(false);
  const has = e.before !== null || e.after !== null;
  return (
    <li className="py-3">
      <div className="flex flex-col gap-1 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
        <div className="min-w-0">
          <p className="text-body-sm text-text">
            <code className="font-mono text-caption">{e.action}</code>{" "}
            <span className="text-text-muted">
              on {e.entity_type}
              {e.entity_id ? (
                <span className="font-mono text-caption"> {e.entity_id.slice(0, 8)}</span>
              ) : null}
            </span>
          </p>
          <p className="text-caption text-text-muted">
            {e.actor ?? (e.actor_role ? e.actor_role.toLowerCase() : "the system")}
            {e.actor && e.actor_role ? ` (${e.actor_role.toLowerCase()})` : ""}, entry {e.seq}
          </p>
        </div>
        <span className="shrink-0 text-caption text-text-muted" data-volatile>
          {formatDateTime(e.at)}
        </span>
      </div>
      {has ? (
        <Button
          variant="ghost"
          size="sm"
          className="mt-1 min-h-11 px-0 lg:min-h-9"
          aria-expanded={open}
          onClick={() => {
            setOpen((o) => !o);
          }}
        >
          {open ? "Hide what changed" : "Show what changed"}
        </Button>
      ) : null}
      {open ? (
        <div className="mt-2 grid gap-2 md:grid-cols-2">
          {(["before", "after"] as const).map((k) => (
            <div key={k} className="min-w-0 rounded-md border border-border bg-surface-2 p-3">
              <p className="text-caption font-medium text-text-muted">
                {k === "before" ? "Before" : "After"}
              </p>
              <pre className="mt-1 overflow-x-auto whitespace-pre-wrap font-mono text-caption text-text [overflow-wrap:anywhere]">
                {e[k] === null ? "Nothing" : JSON.stringify(e[k], null, 2)}
              </pre>
            </div>
          ))}
        </div>
      ) : null}
    </li>
  );
}

function ChainResult({ c }: { c: ChainCheck }) {
  return c.intact ? (
    <Alert tone="success" title={`Chain intact, ${c.rows.toLocaleString("en-IN")} rows`}>
      <span className="inline-flex items-center gap-2">
        <ShieldCheck className="size-4" aria-hidden="true" />
        Every entry’s hash matches the one before it. Checked{" "}
        <span data-volatile>{formatDateTime(c.checked_at)}</span>.
      </span>
    </Alert>
  ) : (
    <Alert tone="danger" title={`The chain breaks at entry ${String(c.first_broken_seq)}`}>
      <span className="inline-flex items-center gap-2">
        <ShieldX className="size-4" aria-hidden="true" />
        That entry, or one before it, was changed outside the application. Report it now.
      </span>
    </Alert>
  );
}

export default function AdminAudit() {
  const [params] = useSearchParams();
  const q = query(params);
  const pager = usePager(q);
  const list = useQuery({
    queryKey: ["admin-audit", q, pager.cursor],
    queryFn: () =>
      api<AuditPage>(
        `/admin/audit${q}${pager.cursor ? `${q ? "&" : "?"}cursor=${pager.cursor}` : ""}`,
      ),
  });
  const chain = useMutation({ mutationFn: () => api<ChainCheck>("/admin/audit/verify") });
  return (
    <>
      <PageHeader
        title="Audit log"
        description="Every recorded action, newest first. Entries can’t be changed: each one’s hash includes the one before it."
        action={
          <Button
            variant="outline"
            loading={chain.isPending}
            onClick={() => {
              chain.mutate();
            }}
          >
            Check the chain
          </Button>
        }
      />
      {chain.data ? (
        <div className="mb-4">
          <ChainResult c={chain.data} />
        </div>
      ) : chain.isError ? (
        <div className="mb-4">
          <Alert tone="danger" title="The check didn’t run">
            {chain.error instanceof ApiError ? chain.error.message : "Try again."}
          </Alert>
        </div>
      ) : null}
      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <FilterBar search={{ param: "action", label: "Action starts with, e.g. dispute." }} dates />
        <Button asChild variant="outline">
          <a href={`${API_BASE}/admin/audit.csv${q}`} download>
            Download CSV
          </a>
        </Button>
      </div>
      <Card>
        {list.isPending ? (
          <div className="flex flex-col gap-3 p-5">
            {[0, 1, 2, 3, 4].map((i) => (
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
            icon={<FileClock className="size-6" aria-hidden="true" />}
            title={q ? "No entries match" : "No entries yet"}
            description={
              q ? "Try a shorter action or other days." : "Entries appear as people act."
            }
          />
        ) : (
          <>
            <ul className="flex flex-col divide-y divide-border px-5">
              {list.data.items.map((e) => (
                <Entry key={e.seq} e={e} />
              ))}
            </ul>
            <Pagination
              pager={pager}
              nextCursor={list.data.next_cursor === null ? null : String(list.data.next_cursor)}
              noun="entry"
              backLabel="Newer"
              nextLabel="Older"
            />
          </>
        )}
      </Card>
    </>
  );
}
