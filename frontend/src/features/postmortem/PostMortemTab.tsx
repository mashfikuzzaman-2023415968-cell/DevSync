/**
 * Post-mortem tab `/w/:projectId/post-mortem` (spec §13.5 #41; D151, D233).
 *
 * Planned vs actual (duration; each milestone's planned and actual span as a custom SVG chart
 * with "View as table", D95), the delays and the milestones that caused them, team changes
 * (dates only, never reasons), and every member's reputation change with its reason. The client
 * sees the budget; a member sees only their own payments (D181, D220).
 */
import { CalendarClock, ClipboardList } from "lucide-react";
import { useState } from "react";
import { ApiError } from "@/api/client";
import type { PostMortem } from "@/api/types";
import { RatingStars } from "@/components/RatingStars";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState } from "@/components/ui/Feedback";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { useWorkspace } from "@/features/workspace/context";
import { usePostMortem } from "@/features/reviews/api";
import { formatDate, formatMoney, formatScore } from "@/lib/format";

type Row = PostMortem["milestones"][number];

function dayOf(start: string | null | undefined, d: string | null | undefined): number | null {
  if (!start || !d) return null;
  return Math.round((Date.parse(d) - Date.parse(start)) / 86_400_000);
}

export function durationSentence(pm: PostMortem): string {
  const { planned_days: planned, actual_days: actual } = pm.duration;
  if (actual == null) return `Planned for ${String(planned)} days.`;
  const diff = actual - planned;
  if (diff === 0) return `Finished in ${String(actual)} days, exactly as planned.`;
  return diff > 0
    ? `Finished in ${String(actual)} days, ${String(diff)} ${diff === 1 ? "day" : "days"} later than the ${String(planned)} planned.`
    : `Finished in ${String(actual)} days, ${String(-diff)} ${diff === -1 ? "day" : "days"} earlier than the ${String(planned)} planned.`;
}

export function delaySentence(d: PostMortem["delays"][number]): string {
  const names = d.causes.map((c) => `${c.name} finished late`).join(" and ");
  const added = `+${String(d.added_days)} ${d.added_days === 1 ? "day" : "days"}`;
  return names ? `${added} because ${names}` : added;
}

function ScheduleChart({ pm }: { pm: PostMortem }) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const start = pm.duration.start_date;
  const rows = pm.milestones;
  const spans = rows.flatMap((m) => [
    dayOf(start, m.planned_finish),
    dayOf(start, m.actual_finish),
  ]);
  const max = Math.max(1, pm.duration.planned_days, ...spans.filter((v): v is number => v != null));
  const H = 28;
  const pct = (v: number) => `${String((v / max) * 100)}%`;
  return (
    <figure className="space-y-3">
      <SegmentedControl<"chart" | "table">
        label="Schedule view"
        size="sm"
        value={view}
        onChange={setView}
        segments={[
          { value: "chart", label: "Chart" },
          { value: "table", label: "View as table" },
        ]}
      />
      {view === "chart" ? (
        <div>
          <ul className="space-y-3" aria-label="Planned and actual dates by milestone">
            {rows.map((m: Row) => {
              const ps = dayOf(start, m.planned_start) ?? 0;
              const pf = dayOf(start, m.planned_finish) ?? ps;
              const as = dayOf(start, m.actual_start);
              const af = dayOf(start, m.actual_finish);
              return (
                <li key={m.id}>
                  <p className="mb-1 flex flex-wrap items-center gap-2 text-body-sm text-text">
                    <span className="font-medium">{m.name}</span>
                    {m.days_late > 0 ? (
                      <Badge tone="danger">{`${String(m.days_late)} ${m.days_late === 1 ? "day" : "days"} late`}</Badge>
                    ) : null}
                  </p>
                  <svg
                    width="100%"
                    height={H}
                    role="img"
                    aria-label={`${m.name}: planned day ${String(ps)} to ${String(pf)}${as != null && af != null ? `, actual day ${String(as)} to ${String(af)}` : ""}`}
                  >
                    <rect
                      x={pct(ps)}
                      y="2"
                      width={pct(Math.max(0.5, pf - ps))}
                      height="10"
                      rx="3"
                      className="fill-border"
                    />
                    {as != null && af != null ? (
                      <rect
                        x={pct(as)}
                        y="16"
                        width={pct(Math.max(0.5, af - as))}
                        height="10"
                        rx="3"
                        className={m.days_late > 0 ? "fill-danger" : "fill-chart-1"}
                      />
                    ) : null}
                  </svg>
                </li>
              );
            })}
          </ul>
          <p className="mt-3 flex flex-wrap gap-4 text-caption text-text-muted">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-4 rounded-sm bg-border" aria-hidden="true" />
              Planned
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-4 rounded-sm bg-chart-1" aria-hidden="true" />
              Actual, on time
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-4 rounded-sm bg-danger" aria-hidden="true" />
              Actual, late
            </span>
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-body-sm">
            <caption className="sr-only">Milestones, planned and actual</caption>
            <thead className="text-caption text-text-muted">
              <tr>
                <th scope="col" className="py-2 pr-4 font-medium">
                  Milestone
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  Planned
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  Actual
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  Revisions
                </th>
                <th scope="col" className="py-2 font-medium">
                  Rating
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border" data-volatile>
              {rows.map((m) => (
                <tr key={m.id}>
                  <th scope="row" className="py-2 pr-4 font-medium text-text">
                    {m.name}
                  </th>
                  <td className="py-2 pr-4 tabular">
                    {m.planned_start ? formatDate(m.planned_start) : "—"} to{" "}
                    {m.planned_finish ? formatDate(m.planned_finish) : "—"}
                  </td>
                  <td className="py-2 pr-4 tabular">
                    {m.actual_start ? formatDate(m.actual_start) : "—"} to{" "}
                    {m.actual_finish ? formatDate(m.actual_finish) : "—"}
                  </td>
                  <td className="py-2 pr-4 tabular">{m.revisions}</td>
                  <td className="py-2">
                    {m.rating ? <RatingStars readOnly value={m.rating} /> : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </figure>
  );
}

export default function PostMortemTab() {
  const ws = useWorkspace();
  const q = usePostMortem(ws.projectId);
  if (q.isPending) {
    return (
      <div className="space-y-3" aria-busy="true" aria-label="Loading the post-mortem">
        <Skeleton className="h-24 w-full rounded-xl" />
        <Skeleton className="h-56 w-full rounded-xl" />
      </div>
    );
  }
  if (q.isError) {
    return (
      <Card>
        <ErrorState
          title="The post-mortem didn’t load"
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  }
  const pm = q.data;
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
      <div className="min-w-0 space-y-4">
        <Card>
          <CardHeader title="Planned and actual" description={durationSentence(pm)} />
          <div className="px-5 pb-5">
            <ScheduleChart pm={pm} />
          </div>
        </Card>
        <Card>
          <CardHeader
            title="What caused the delays"
            description="Each day the forecast finish moved, and which milestones moved it."
          />
          {pm.delays.length ? (
            <ul className="space-y-2 px-5 pb-5" aria-label="Delays">
              {pm.delays.map((d) => (
                <li key={d.day} className="flex items-start gap-3">
                  <CalendarClock
                    aria-hidden="true"
                    className="mt-0.5 size-4 shrink-0 text-danger"
                  />
                  <p className="text-body-sm text-text">
                    <span className="font-medium">{delaySentence(d)}</span>{" "}
                    <span className="text-text-muted" data-volatile>
                      (noticed {formatDate(d.day)})
                    </span>
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-5 pb-5 text-body-sm text-text-muted">
              The forecast never slipped: no milestone delayed the finish.
            </p>
          )}
        </Card>
        <Card>
          <CardHeader
            title="Reputation changes"
            description="How this project changed each member’s reputation, and why."
          />
          {pm.reputation.some((r) => r.changes.length) ? (
            <ul className="divide-y divide-border px-5 pb-3">
              {pm.reputation.map((r) => (
                <li key={r.developer_id} className="py-3">
                  <p className="font-medium text-text">
                    {r.name}
                    {r.slot_label ? (
                      <span className="font-normal text-text-muted">, {r.slot_label}</span>
                    ) : null}
                  </p>
                  <ul className="mt-1 space-y-1 text-body-sm">
                    {r.changes.map((c) => (
                      <li key={c.parameter} className="text-text">
                        <span className="font-medium">{c.label}</span>{" "}
                        <span className="tabular">
                          {formatScore(Number(c.old))} to {formatScore(Number(c.new))}
                        </span>
                        <span className="text-text-muted">: {c.reason}</span>
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-5 pb-5 text-body-sm text-text-muted">
              Reputations are being updated. They appear here in a minute.
            </p>
          )}
        </Card>
      </div>
      <div className="min-w-0 space-y-4">
        {pm.role === "MEMBER" ? (
          <Card>
            <CardHeader
              title="Your payments"
              description="Everything paid to you for this project."
            />
            <p className="px-5 pb-5 text-h3 font-semibold tabular text-text">
              {formatMoney(pm.my_paid_paisa)}
            </p>
          </Card>
        ) : (
          <Card>
            <CardHeader title="Budget" description="What was planned, funded, paid and returned." />
            <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-2 px-5 pb-5 text-body-sm">
              {(
                [
                  ["Budget", pm.budget.budget_paisa],
                  ["Funded", pm.budget.funded_paisa],
                  ["Paid to the team", pm.budget.paid_to_members_paisa],
                  ["Platform fees", pm.budget.fees_paisa],
                  ["Refunded to you", pm.budget.refunded_paisa],
                  ["Bonus pool rewards", pm.budget.bonus_rewards_paisa],
                  ["Bonus pool returned", pm.budget.bonus_returned_paisa],
                ] as const
              ).map(([label, value]) => (
                <div key={label} className="contents">
                  <dt className="text-text-muted">{label}</dt>
                  <dd className="tabular font-medium text-text">{formatMoney(value)}</dd>
                </div>
              ))}
            </dl>
          </Card>
        )}
        <Card>
          <CardHeader title="Team changes" />
          {pm.team_changes.length ? (
            <ul className="space-y-2 px-5 pb-5 text-body-sm">
              {pm.team_changes.map((t) => (
                <li key={`${t.name}-${t.at}`} className="text-text">
                  {t.name}{" "}
                  {t.kind === "REPLACED"
                    ? "was replaced"
                    : t.kind === "REMOVED"
                      ? "was removed"
                      : "left"}
                  {t.slot_label ? ` (${t.slot_label})` : ""}{" "}
                  <span className="text-text-muted" data-volatile>
                    on {formatDate(t.at)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState
              className="py-6"
              icon={<ClipboardList />}
              title="The team stayed together"
              description="Nobody left or was replaced during the project."
            />
          )}
        </Card>
        <p className="text-body-sm text-text-muted">
          {pm.reviews_submitted} of {pm.reviews_expected} reviews were submitted.
        </p>
      </div>
    </div>
  );
}
