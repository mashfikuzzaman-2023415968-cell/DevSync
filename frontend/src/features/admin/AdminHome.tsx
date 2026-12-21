/**
 * The admin dashboard (§13.5 screen 43; D280): the counts that need attention first (open
 * disputes, flags, alerts), people and projects, the developers split into newcomers and
 * experienced (one stacked bar with a legend, direct labels and a table view), the last 90
 * days' fairness from real teams (newcomer share of places, Gini of selection counts, each with
 * one sentence of why it matters) and the newest open alerts.
 */
import { useQuery } from "@tanstack/react-query";
import { FolderKanban, Gavel, Flag, Siren, Users } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { api, ApiError } from "@/api/client";
import type { AdminDashboard } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { ErrorState, PageHeader, StatCard } from "@/components/ui/Feedback";
import { formatRelative } from "@/lib/format";
import { DisputeOverviewCard } from "./disputes/Overview";

export const dashboardKey = ["admin-dashboard"] as const;

function useDashboard() {
  return useQuery({
    queryKey: dashboardKey,
    queryFn: () => api<AdminDashboard>("/admin/dashboard"),
  });
}

const pct = (v: number) => `${(v * 100).toFixed(1)} %`;
const n = (v: number) => v.toLocaleString("en-IN");

function Workers({ w }: { w: AdminDashboard["workers"] }) {
  const [table, setTable] = useState(false);
  const total = w.newcomers + w.experienced;
  const parts = [
    { label: "Newcomers", value: w.newcomers, fill: "bg-chart-newcomer" },
    { label: "Experienced", value: w.experienced, fill: "bg-accent" },
  ];
  return (
    <Card>
      <CardHeader
        title="Developers"
        description={`Newcomers have finished fewer than ${String(w.threshold)} projects here. DevSync keeps places open for them.`}
        action={
          <Button
            variant="ghost"
            size="sm"
            className="min-h-11 lg:min-h-9"
            onClick={() => {
              setTable((t) => !t);
            }}
          >
            {table ? "View as a chart" : "View as a table"}
          </Button>
        }
      />
      <div className="px-5 pb-5">
        {total === 0 ? (
          <p className="text-body-sm text-text-muted">No active developers yet.</p>
        ) : table ? (
          <table className="w-full text-body-sm">
            <caption className="sr-only">Active developers by experience</caption>
            <thead>
              <tr className="border-b border-border text-left text-text-muted">
                <th scope="col" className="py-1.5 font-medium">
                  Group
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  Developers
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  Share
                </th>
              </tr>
            </thead>
            <tbody>
              {parts.map((p) => (
                <tr key={p.label} className="border-b border-border last:border-0">
                  <td className="py-1.5 text-text">{p.label}</td>
                  <td className="py-1.5 text-right tabular text-text">{p.value}</td>
                  <td className="py-1.5 text-right tabular text-text">{pct(p.value / total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <figure>
            <div className="flex h-6 w-full gap-0.5" aria-hidden="true" data-testid="workers-bar">
              {parts
                .filter((p) => p.value > 0)
                .map((p, i, all) => (
                  <div
                    key={p.label}
                    title={`${p.label}: ${String(p.value)} (${pct(p.value / total)})`}
                    className={`${p.fill} ${i === 0 ? "rounded-l" : ""} ${i === all.length - 1 ? "rounded-r" : ""}`}
                    style={{ flexGrow: p.value, flexBasis: 0 }}
                  />
                ))}
            </div>
            <figcaption className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-body-sm text-text">
              {parts.map((p) => (
                <span key={p.label} className="inline-flex items-center gap-2">
                  <span className={`size-3 rounded-sm ${p.fill}`} aria-hidden="true" />
                  {p.label}
                  <span className="tabular text-text-muted">
                    {n(p.value)} ({pct(p.value / total)})
                  </span>
                </span>
              ))}
            </figcaption>
          </figure>
        )}
      </div>
    </Card>
  );
}

function Fairness({ f }: { f: AdminDashboard["fairness"] }) {
  return (
    <Card>
      <CardHeader
        title={`Fairness, last ${String(f.days)} days`}
        description={`From the ${String(f.teams)} ${f.teams === 1 ? "team" : "teams"} formed in that time.`}
        action={
          <Button asChild variant="ghost" size="sm" className="min-h-11 lg:min-h-9">
            <Link to="/admin/fairness">Fairness analytics</Link>
          </Button>
        }
      />
      {f.places === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">
          No teams were formed in this time, so there is nothing to measure yet.
        </p>
      ) : (
        <dl className="grid gap-4 px-5 pb-5 pt-2 sm:grid-cols-2">
          <div>
            <dt className="text-body-sm text-text-muted">Newcomer share of team places</dt>
            <dd className="mt-1 text-h3 font-semibold tabular text-text">
              {f.newcomer_share == null ? "None" : pct(f.newcomer_share)}
            </dd>
            <dd className="mt-1 text-body-sm text-text-muted">
              {n(f.newcomer_places)} of {n(f.places)} places went to newcomers.
            </dd>
          </div>
          <div>
            <dt className="text-body-sm text-text-muted">Gini of selections</dt>
            <dd className="mt-1 text-h3 font-semibold tabular text-text">
              {f.gini == null ? "None" : f.gini.toFixed(2)}
            </dd>
            <dd className="mt-1 text-body-sm text-text-muted">
              0 means places were spread evenly over the {n(f.candidates)} candidates; 1 means one
              person got them all.
            </dd>
          </div>
        </dl>
      )}
    </Card>
  );
}

function Alerts({ alerts }: { alerts: AdminDashboard["alerts"] }) {
  const tone = (s: string) => (s === "CRITICAL" || s === "HIGH" ? "danger" : "warning");
  return (
    <Card>
      <CardHeader
        title="Open alerts"
        action={
          <Button asChild variant="ghost" size="sm" className="min-h-11 lg:min-h-9">
            <Link to="/admin/alerts">All alerts</Link>
          </Button>
        }
      />
      {alerts.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">Nothing needs a look right now.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {alerts.map((a) => (
            <li key={a.id} className="flex flex-col gap-1 py-3">
              <span className="flex items-center justify-between gap-2">
                <Badge tone={tone(a.severity)}>
                  {a.severity.charAt(0) + a.severity.slice(1).toLowerCase()}
                </Badge>
                <span className="text-caption text-text-muted" data-volatile>
                  {formatRelative(a.created_at)}
                </span>
              </span>
              <span className="text-body-sm text-text [overflow-wrap:anywhere]">{a.message}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function AdminHome() {
  const q = useDashboard();
  return (
    <>
      <PageHeader
        title="Dashboard"
        description="What needs a decision, who is on DevSync, and how fairly places are shared."
      />
      {q.isPending ? (
        <div className="flex flex-col gap-6">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
            {[0, 1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-28" />
            ))}
          </div>
          <Skeleton className="h-48" />
        </div>
      ) : q.isError ? (
        <Card>
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      ) : (
        <Body d={q.data} />
      )}
    </>
  );
}

function Body({ d }: { d: AdminDashboard }) {
  const c = d.counts;
  return (
    <div className="flex flex-col gap-6">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5 [&>*]:h-full [&>a>*]:h-full">
        <Link
          to="/admin/disputes?status=OPEN"
          className="rounded-lg"
          aria-label={`Open disputes: ${String(c.open_disputes)}`}
        >
          <StatCard
            label="Open disputes"
            value={c.open_disputes}
            icon={<Gavel aria-hidden="true" />}
          />
        </Link>
        <Link
          to="/admin/flags"
          className="rounded-lg"
          aria-label={`Open flags: ${String(c.open_flags)}`}
        >
          <StatCard label="Open flags" value={c.open_flags} icon={<Flag aria-hidden="true" />} />
        </Link>
        <Link
          to="/admin/alerts"
          className="rounded-lg"
          aria-label={`Open alerts: ${String(c.open_alerts)}`}
        >
          <StatCard label="Open alerts" value={c.open_alerts} icon={<Siren aria-hidden="true" />} />
        </Link>
        <StatCard
          label="People"
          value={c.clients + c.developers + c.admins}
          icon={<Users aria-hidden="true" />}
          hint={`${n(c.clients)} clients, ${n(c.developers)} developers${c.suspended ? `, ${n(c.suspended)} suspended` : ""}`}
        />
        <StatCard
          label="Projects in progress"
          value={c.projects_active}
          icon={<FolderKanban aria-hidden="true" />}
          hint={`${n(c.projects_open_for_bids)} open for bids, ${n(c.projects_completed)} completed`}
        />
      </div>
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <DisputeOverviewCard />
          <Workers w={d.workers} />
          <Fairness f={d.fairness} />
        </div>
        <div className="xl:self-start">
          <Alerts alerts={d.alerts} />
        </div>
      </div>
    </div>
  );
}
