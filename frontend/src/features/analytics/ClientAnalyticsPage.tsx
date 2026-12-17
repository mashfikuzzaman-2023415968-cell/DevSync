/**
 * Client Analytics `/client/analytics` (spec §13.5 #28; D231): on-time rate, spend against
 * budget, revisions per milestone and the ratings you gave your teams, over your started
 * projects. The chart is custom SVG with "View as table" (D95); a phone gets the stat cards
 * 2 × 2 and the projects as cards.
 */
import { ChartColumn } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import type { ClientAnalyticsView } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState, PageHeader, StatCard } from "@/components/ui/Feedback";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { formatDate, formatMoney } from "@/lib/format";
import { useClientAnalytics } from "./api";

type Row = ClientAnalyticsView["projects"][number];

export function percent(value: string | null | undefined): string {
  return value == null ? "—" : `${(Number(value) * 100).toFixed(0)}%`;
}

export function ratingWords(r: ClientAnalyticsView["my_rating"]): string {
  if (r.new_client || r.rating_display == null) return "New client: rated after your first completed project";
  return `Developers rate you ${Number(r.rating_display).toFixed(1)} out of 5`;
} // prettier-ignore

function RatingsChart({ rows }: { rows: Row[] }) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const rated = rows.filter((r) => r.average_rating != null);
  return (
    <figure className="space-y-3">
      <SegmentedControl<"chart" | "table">
        label="Ratings view"
        size="sm"
        value={view}
        onChange={setView}
        segments={[
          { value: "chart", label: "Chart" },
          { value: "table", label: "View as table" },
        ]}
      />
      {view === "chart" ? (
        <ul className="space-y-2" aria-label="Average milestone rating by project">
          {rated.map((r) => {
            const value = Number(r.average_rating);
            return (
              <li key={r.project_id}>
                <p className="flex justify-between gap-2 text-body-sm text-text">
                  <span className="truncate">{r.title}</span>
                  <span className="tabular font-medium">{value.toFixed(1)}</span>
                </p>
                <svg width="100%" height="10" role="img" aria-label={`${r.title}: ${value.toFixed(1)} of 5`}>
                  <rect width="100%" height="10" rx="4" className="fill-surface-2" />
                  <rect width={`${String((value / 5) * 100)}%`} height="10" rx="4" className="fill-chart-1" />
                </svg>
              </li>
            );
          })}
        </ul>
      ) : (
        <table className="w-full text-left text-body-sm">
          <caption className="sr-only">Average milestone rating by project</caption>
          <thead className="text-caption text-text-muted">
            <tr>
              <th scope="col" className="py-2 pr-4 font-medium">Project</th>
              <th scope="col" className="py-2 font-medium">Average rating</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rated.map((r) => (
              <tr key={r.project_id}>
                <th scope="row" className="py-2 pr-4 font-medium text-text">{r.title}</th>
                <td className="py-2 tabular">{Number(r.average_rating).toFixed(1)} of 5</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </figure>
  );
} // prettier-ignore

export default function ClientAnalyticsPage() {
  const q = useClientAnalytics();
  const header = (
    <PageHeader
      title="Analytics"
      description="How your projects went: timing, money, revisions and the ratings you gave."
    />
  );
  if (q.isPending) {
    return (
      <>
        {header}
        <div className="grid grid-cols-2 gap-4 xl:grid-cols-4" aria-busy="true" aria-label="Loading analytics">
          {[1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-28 rounded-xl" />
          ))}
        </div>
      </>
    );
  } // prettier-ignore
  if (q.isError) {
    return (
      <>
        {header}
        <Card>
          <ErrorState
            title="Analytics didn’t load"
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      </>
    );
  }
  const a = q.data;
  if (a.projects.length === 0) {
    return (
      <>
        {header}
        <Card>
          <EmptyState
            icon={<ChartColumn />}
            title="No started projects yet"
            description="Numbers appear here once a team starts working on one of your projects."
            action={
              <Button asChild>
                <Link to="/client/projects">See your projects</Link>
              </Button>
            }
          />
        </Card>
      </>
    );
  }
  return (
    <>
      {header}
      <div className="space-y-6">
        <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
          <StatCard label="Milestones on time" value={a.on_time_rate == null ? 0 : Number(a.on_time_rate) * 100}
                    format={(v) => (a.on_time_rate == null ? "—" : `${String(Math.round(v))}%`)} />
          <StatCard label="Spent" value={a.spent_paisa} format={(v) => formatMoney(Math.round(v))}
                    hint={`of ${formatMoney(a.budget_paisa)} budgeted, fees included`} />
          <StatCard label="Revisions per milestone"
                    value={a.revisions_per_milestone == null ? 0 : Number(a.revisions_per_milestone)}
                    format={(v) => (a.revisions_per_milestone == null ? "—" : v.toFixed(1))} />
          <StatCard label="Completed projects" value={a.completed_projects}
                    hint={`${String(a.started_projects)} started`} />
        </div>
        <p className="text-body-sm text-text-muted">{ratingWords(a.my_rating)}.</p>
        <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
          <Card>
            <CardHeader title="Your projects" />
            <ul className="divide-y divide-border px-5 pb-3" aria-label="Your projects">
              {a.projects.map((r) => (
                <li key={r.project_id} className="py-3">
                  <p className="font-medium text-text">
                    <Link className="hover:underline" to={`/w/${r.project_id}/overview`}>{r.title}</Link>
                  </p>
                  <p className="text-body-sm text-text-muted">
                    {r.milestones_on_time} of {r.milestones_finished} finished milestones on time;{" "}
                    {r.revisions} {r.revisions === 1 ? "revision" : "revisions"}; spent{" "}
                    {formatMoney(r.spent_paisa)} of {formatMoney(r.budget_paisa)}
                    {r.completed_at ? (
                      <span data-volatile>; completed {formatDate(r.completed_at)}</span>
                    ) : null}
                    .
                  </p>
                </li>
              ))}
            </ul>
          </Card>
          <Card>
            <CardHeader title="Team performance" description="Your average milestone rating per project." />
            <div className="px-5 pb-5">
              {a.projects.some((r) => r.average_rating != null) ? (
                <RatingsChart rows={a.projects} />
              ) : (
                <p className="text-body-sm text-text-muted">Ratings appear after you approve a milestone.</p>
              )}
            </div>
          </Card>
        </div>
      </div>
    </>
  );
} // prettier-ignore
