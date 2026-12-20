/**
 * Fairness analytics (§13.5 screen 52, §19 E3; D280). For a range of days (the last 90 by
 * default, in the URL): how many team places went to newcomers against their share of the
 * candidates (what picking at random would give), the Gini of selections, how many developers won
 * 0, 1, 2 or 3+ places, and each run's cost of fairness; one-series bar charts, each with a table
 * view. "Run simulation" queues E3 (DevSync against top-rated on simulated jobs); the latest
 * results compare the two side by side.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { api, ApiError } from "@/api/client";
import type { FairnessAnalytics, Simulation, SimulationList } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FilterBar } from "@/components/ui/FilterBar";
import { toast } from "@/components/ui/toast-store";
import { formatDateTime } from "@/lib/format";

const pct = (v: number | null | undefined) => (v == null ? "None" : `${(v * 100).toFixed(1)} %`);

function isoDaysAgo(days: number): string {
  const d = new Date(Date.now() - days * 86_400_000);
  return d.toISOString().slice(0, 10);
}

function Bars({
  title,
  caption,
  data,
}: {
  title: string;
  caption: string;
  data: { label: string; count: number }[];
}) {
  const [table, setTable] = useState(false);
  const max = Math.max(1, ...data.map((d) => d.count));
  return (
    <Card>
      <CardHeader
        title={title}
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
        {table ? (
          <table className="w-full text-body-sm">
            <caption className="sr-only">{caption}</caption>
            <tbody>
              {data.map((d) => (
                <tr key={d.label} className="border-b border-border last:border-0">
                  <th scope="row" className="py-1.5 text-left font-normal text-text">
                    {d.label}
                  </th>
                  <td className="py-1.5 text-right tabular text-text">
                    {d.count.toLocaleString("en-IN")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <ul className="flex flex-col gap-2" aria-label={caption}>
            {data.map((d) => (
              <li
                key={d.label}
                className="grid grid-cols-[7rem_minmax(0,1fr)_3.5rem] items-center gap-3 text-body-sm"
              >
                <span className="text-text-muted">{d.label}</span>
                <span className="h-4 rounded-r bg-surface-2" aria-hidden="true">
                  <span
                    className="block h-4 rounded-r bg-accent"
                    title={`${d.label}: ${String(d.count)}`}
                    style={{ width: `${String((d.count / max) * 100)}%` }}
                  />
                </span>
                <span className="text-right tabular text-text">
                  {d.count.toLocaleString("en-IN")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function Real() {
  const [params] = useSearchParams();
  const from = params.get("from") ?? isoDaysAgo(89);
  const to = params.get("to") ?? isoDaysAgo(0);
  const q = useQuery({
    queryKey: ["admin-fairness", from, to],
    queryFn: () => api<FairnessAnalytics>(`/admin/analytics/fairness?from=${from}&to=${to}`),
  });
  if (q.isPending) return <Skeleton className="h-64" />;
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
  const s = f.snapshot;
  return (
    <div className="flex flex-col gap-6">
      <Card className="p-5">
        <p className="text-body-sm text-text-muted">
          {s.teams} {s.teams === 1 ? "team" : "teams"} formed from {f.date_from} to {f.date_to},{" "}
          {s.places} places, {s.candidates} candidates.
        </p>
        <dl className="mt-4 grid gap-6 sm:grid-cols-2">
          <div>
            <dt className="text-body-sm text-text-muted">Newcomer share of places</dt>
            <dd className="mt-1 text-h3 font-semibold tabular text-text">
              {pct(s.newcomer_share)}
            </dd>
            <dd className="mt-1 text-body-sm text-text-muted">
              Against {pct(f.baseline_newcomer_share)} of the candidates, what picking at random
              would give.
            </dd>
          </div>
          <div>
            <dt className="text-body-sm text-text-muted">Gini of selections</dt>
            <dd className="mt-1 text-h3 font-semibold tabular text-text">
              {s.gini == null ? "None" : s.gini.toFixed(2)}
            </dd>
            <dd className="mt-1 text-body-sm text-text-muted">
              0 is even; 1 is one person winning every place.
            </dd>
          </div>
        </dl>
      </Card>
      <div className="grid gap-6 xl:grid-cols-2">
        <Bars title="Places per developer" caption="Developers by places won" data={f.selections} />
        <Bars
          title="Cost of fairness per run"
          caption="Formation runs by cost of fairness"
          data={f.cost_of_fairness}
        />
      </div>
    </div>
  );
}

function Method({ name, m }: { name: string; m: Record<string, number> }) {
  return (
    <tr className="border-b border-border last:border-0">
      <th scope="row" className="py-1.5 text-left font-medium text-text">
        {name}
      </th>
      <td className="py-1.5 text-right tabular text-text">{pct(m.newcomer_share)}</td>
      <td className="py-1.5 text-right tabular text-text">{(m.gini ?? 0).toFixed(2)}</td>
      <td className="py-1.5 text-right tabular text-text">{(m.mean_fitness ?? 0).toFixed(3)}</td>
      <td className="py-1.5 text-right tabular text-text">{(m.mean_latent ?? 0).toFixed(3)}</td>
    </tr>
  );
}

function SimulationResult({ s }: { s: Simulation }) {
  const r = s.result as {
    devsync: Record<string, number>;
    top_rated: Record<string, number>;
  } | null;
  return (
    <li className="py-4">
      <p className="text-body-sm text-text">
        {String(s.params.jobs)} simulated jobs, seed {String(s.params.seed)}{" "}
        <span className="text-text-muted" data-volatile>
          ({formatDateTime(s.created_at)})
        </span>
      </p>
      {r ? (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-body-sm">
            <caption className="sr-only">DevSync against top-rated</caption>
            <thead>
              <tr className="border-b border-border text-left text-text-muted">
                <th scope="col" className="py-1.5 font-medium">
                  Method
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  Newcomer share
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  Gini
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  Mean fitness
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  True quality
                </th>
              </tr>
            </thead>
            <tbody>
              <Method name="DevSync" m={r.devsync} />
              <Method name="Top-rated" m={r.top_rated} />
            </tbody>
          </table>
        </div>
      ) : (
        <p className="mt-1 text-body-sm text-text-muted">Running, or it didn’t finish.</p>
      )}
    </li>
  );
}

function Simulations() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["admin-simulations"],
    queryFn: () => api<SimulationList>("/admin/analytics/simulations"),
  });
  const run = useMutation({
    mutationFn: () =>
      api<Simulation>("/admin/analytics/simulate", {
        method: "POST",
        body: { jobs: 300, seed: 2026 },
      }),
    meta: { inlineErrors: true },
    onSuccess: () => {
      toast({
        tone: "success",
        title: "Simulation queued",
        description: "300 jobs; it takes a few minutes.",
      });
      void qc.invalidateQueries({ queryKey: ["admin-simulations"] });
    },
  });
  return (
    <Card className="mt-6">
      <CardHeader
        title="Simulation: DevSync against top-rated"
        description="The same simulated jobs staffed both ways (§19 E3). True quality is the simulated people’s real ability, which newcomers’ scores understate."
        action={
          <Button
            variant="outline"
            loading={run.isPending}
            onClick={() => {
              run.mutate();
            }}
          >
            Run simulation
          </Button>
        }
      />
      {run.isError ? (
        <div className="px-5">
          <Alert tone="danger" title="Not started">
            {run.error instanceof ApiError ? run.error.message : "Try again."}
          </Alert>
        </div>
      ) : null}
      {q.isPending ? (
        <Skeleton className="m-5 h-24" />
      ) : q.isError ? (
        <ErrorState requestId={null} onRetry={() => void q.refetch()} />
      ) : q.data.items.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">No simulation yet.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5">
          {q.data.items.map((s) => (
            <SimulationResult key={s.id} s={s} />
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function AdminFairness() {
  return (
    <>
      <PageHeader
        title="Fairness analytics"
        description="Who gets the places: newcomers against everyone, from real teams and from a simulation."
      />
      <FilterBar dates />
      <Real />
      <Simulations />
    </>
  );
}
