/**
 * Team formation runs (§9.4–9.6, §13.5 screen 46; D279). Every run, newest first, with whether
 * an admin re-run reproduced it. A run: its frozen inputs (preset, weights, newcomer minimum,
 * seed, settings version), the chosen team with each member's numbers, the exact check and the
 * cost of fairness. "Verify" re-runs it from the frozen inputs (authenticator code) and records
 * whether the same team and fitness came out.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Workflow } from "lucide-react";
import { useParams } from "react-router";
import { api, ApiError } from "@/api/client";
import type { AdminRun, AdminRunPage, FormationRun } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { DataTable } from "@/components/ui/DataTable";
import { Badge, Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { toast } from "@/components/ui/toast-store";
import { formatDate, formatDateTime, formatMoney, formatRelative } from "@/lib/format";
import { StepUpAction } from "../StepUpAction";

function Verified({ v }: { v: boolean | null | undefined }) {
  if (v === null || v === undefined) return <span className="text-text-muted">Not verified</span>;
  return v ? (
    <Badge tone="success">Reproduced</Badge>
  ) : (
    <Badge tone="danger">Didn’t reproduce</Badge>
  );
}

export function RunList() {
  const pager = usePager("");
  const q = useQuery({
    queryKey: ["admin-runs", pager.cursor],
    queryFn: () =>
      api<AdminRunPage>(
        `/admin/formation-runs?limit=25${pager.cursor ? `&cursor=${encodeURIComponent(pager.cursor)}` : ""}`,
      ),
  });
  return (
    <>
      <PageHeader
        title="Team formation runs"
        description="Every optimisation run, newest first. Verify one to re-run it from its frozen inputs."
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
            icon={<Workflow className="size-6" aria-hidden="true" />}
            title="No runs yet"
            description="A run appears when a client forms a team."
          />
        ) : (
          <>
            <DataTable<AdminRun>
              caption="Formation runs, newest first"
              rows={q.data.items}
              rowKey={(r) => r.id}
              rowHref={(r) => `/admin/formation-runs/${r.id}`}
              rowLabel={(r) =>
                `Open the run for ${r.project_title} of ${formatDateTime(r.created_at)}`
              }
              columns={[
                {
                  key: "project",
                  header: "Project",
                  cell: (r) => (
                    <span className="block max-w-52 truncate font-medium text-text lg:max-w-xs">
                      {r.project_title}
                    </span>
                  ),
                },
                {
                  key: "status",
                  header: "Status",
                  cell: (r) => r.status.charAt(0) + r.status.slice(1).toLowerCase(),
                },
                {
                  key: "fitness",
                  header: "Fitness",
                  numeric: true,
                  cell: (r) => (r.fitness == null ? "None" : r.fitness.toFixed(3)),
                },
                { key: "verified", header: "Verified", cell: (r) => <Verified v={r.verified} /> },
                {
                  key: "at",
                  header: "Run",
                  cell: (r) => (
                    <span data-volatile title={formatDateTime(r.created_at)}>
                      {formatRelative(r.created_at)}
                    </span>
                  ),
                },
              ]}
              card={(r) => ({
                title: r.project_title,
                badge: <Verified v={r.verified} />,
                facts: [
                  r.status.toLowerCase(),
                  <span key="at" data-volatile>
                    {formatDate(r.created_at)}
                  </span>,
                ],
              })}
            />
            <Pagination
              pager={pager}
              nextCursor={q.data.next_cursor ?? null}
              noun="run"
              backLabel="Newer"
              nextLabel="Older"
            />
          </>
        )}
      </Card>
    </>
  );
}

export function RunPage() {
  const { runId = "" } = useParams();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["admin-run", runId],
    queryFn: () => api<FormationRun>(`/formation-runs/${runId}`),
  });
  if (q.isPending) return <Skeleton className="h-96" />;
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
  const run = q.data;
  const r = run.result;
  const p = run.params;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Team formation runs", to: "/admin/formation-runs" },
              { label: "Run" },
            ]}
          />
        }
        title={`Run of ${formatDateTime(run.created_at)}`}
        description={`${run.status.charAt(0) + run.status.slice(1).toLowerCase()}${run.runtime_ms ? ` in ${(run.runtime_ms / 1000).toFixed(1)} s` : ""}${run.confirmed ? "; the client confirmed this team" : ""}.`}
        action={
          run.status === "SUCCEEDED" ? (
            <StepUpAction
              trigger={<Button variant="outline">Verify</Button>}
              title="Verify this run"
              description="It runs again from the same seed, inputs and settings version, and records whether the same team and fitness came out. You’ll be asked for an authenticator code."
              actionLabel="Verify run"
              onConfirm={async () => {
                await api(`/formation-runs/${run.id}/verify`, { method: "POST" });
                await qc.invalidateQueries({ queryKey: ["admin-runs"] });
                toast({
                  tone: "success",
                  title: "Verification started",
                  description: "The runs list shows the result when it finishes.",
                });
              }}
            />
          ) : null
        }
      />
      <div className="flex flex-col gap-6">
        <Card className="p-5">
          <h2 className="text-body font-semibold text-text">Inputs</h2>
          <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-body-sm">
            <dt className="text-text-muted">Preset</dt>
            <dd className="text-text">{p.preset.toLowerCase()}</dd>
            <dt className="text-text-muted">Weights</dt>
            <dd className="tabular text-text">
              competency {p.weights.competency}, teamwork {p.weights.teamwork}, time{" "}
              {p.weights.time}, cost {p.weights.cost}
            </dd>
            <dt className="text-text-muted">Newcomers at least</dt>
            <dd className="tabular text-text">{p.min_newcomers}</dd>
            <dt className="text-text-muted">Mode</dt>
            <dd className="text-text">{p.mode === "devsync" ? "DevSync" : "Paper replication"}</dd>
            <dt className="text-text-muted">Seed, settings</dt>
            <dd className="tabular text-text">
              {run.seed}, version {run.settings_version}
            </dd>
          </dl>
        </Card>
        {r ? (
          <>
            <Card>
              <CardHeader
                title="Chosen team"
                description={
                  r.feasible
                    ? `Fitness ${r.fitness?.toFixed(3) ?? "None"}, ${formatMoney(r.price_paisa)} of ${formatMoney(r.budget_after_fee_paisa)}, ${String(r.max_days)} of ${String(r.deadline_days)} days, ${String(r.newcomers)} newcomer${r.newcomers === 1 ? "" : "s"}.`
                    : "No feasible team was found."
                }
              />
              <ul className="flex flex-col divide-y divide-border px-5 pb-2">
                {r.team.map((m) => (
                  <li
                    key={m.bid_id}
                    className="flex flex-wrap items-center justify-between gap-2 py-2 text-body-sm"
                  >
                    <span className="text-text">
                      {m.developer_name} <span className="text-text-muted">as {m.slot_label}</span>
                      {m.is_newcomer ? <span className="text-newcomer"> (newcomer)</span> : null}
                    </span>
                    <span className="tabular text-text-muted">
                      {formatMoney(m.price_paisa)}, {m.days_needed} days
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
            <Card className="p-5">
              <h2 className="text-body font-semibold text-text">Checks</h2>
              <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-body-sm">
                <dt className="text-text-muted">Exact check</dt>
                <dd className="text-text">
                  {r.verification.available
                    ? r.verification.optimal
                      ? "Optimal: the exact solver found the same fitness."
                      : `Gap ${((r.verification.gap ?? 0) * 100).toFixed(1)} % from the exact optimum.`
                    : (r.verification.reason ?? "Not available for this size.")}
                </dd>
                <dt className="text-text-muted">Cost of fairness</dt>
                <dd className="tabular text-text">
                  {(r.fairness.cost * 100).toFixed(1)} %
                  {r.fairness.binding ? "" : " (the newcomer minimum didn’t change the team)"}
                </dd>
                <dt className="text-text-muted">Search</dt>
                <dd className="tabular text-text">
                  {r.candidates} candidates, {r.iterations} iterations
                  {r.early_stopped ? ", stopped early" : ""}
                  {r.timed_out ? ", hit the time limit" : ""}
                </dd>
              </dl>
            </Card>
          </>
        ) : run.error_code ? (
          <Card className="p-5">
            <p className="text-body-sm text-danger">The run failed: {run.error_code}.</p>
          </Card>
        ) : null}
      </div>
    </>
  );
}
