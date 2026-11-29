/**
 * Milestones tab `/w/:projectId/milestones` (spec §13.5 #32; D141, D152, D184–D189, D199, D217):
 * each milestone's status, share, dates and progress (from the plan) beside its money (from the
 * payments overview): the escrow path, the amount held, the countdown to automatic approval, and
 * the actions the caller may take — fund (client), submit (lead), review and dispute (client) —
 * shown only when the server's flag says the write would succeed. Every round is listed.
 * `?milestone=<id>` scrolls to that milestone and focuses it; a foreign id shows the tab as usual.
 */
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import type { MilestoneMoney } from "@/api/types";
import { Countdown } from "@/components/Countdown";
import { EscrowTimeline } from "@/components/EscrowTimeline";
import { dayToDate } from "@/components/Gantt";
import { Badge, Card, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState, Progress } from "@/components/ui/Feedback";
import { usePayments } from "@/features/payments/api";
import { milestoneLabel, type MilestoneStatus } from "@/features/payments/labels";
import {
  FundButton,
  ReviewPanel,
  Rounds,
  SubmitButton,
} from "@/features/payments/MilestoneActions";
import { formatBp } from "@/features/payments/parse";
import { useProjectPlan } from "@/features/projects/api";
import { formatDate, formatMoney } from "@/lib/format";
import { useWorkspace } from "./context";

type Tone = "neutral" | "info" | "success" | "warning";

const TONE: Record<MilestoneStatus, Tone> = {
  PLANNED: "neutral",
  FUNDED: "neutral",
  ACTIVE: "info",
  SUBMITTED: "info",
  CHANGES_REQUESTED: "warning",
  DISPUTED: "warning",
  APPROVED: "success",
  AUTO_APPROVED: "success",
  PAID: "success",
  REFUNDED: "neutral",
};

/** The rounds load when opened, not for every milestone on the page. */
function RoundsDisclosure({ projectId, milestoneId }: { projectId: string; milestoneId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details
      onToggle={(e) => {
        setOpen(e.currentTarget.open);
      }}
    >
      <summary className="inline-flex min-h-11 cursor-pointer items-center text-body-sm font-medium text-primary lg:min-h-9">
        Rounds
      </summary>
      {open ? (
        <div className="mt-2">
          <Rounds projectId={projectId} milestoneId={milestoneId} />
        </div>
      ) : null}
    </details>
  );
}

export default function MilestonesTab() {
  const ws = useWorkspace();
  const plan = useProjectPlan(ws.projectId);
  const payments = usePayments(ws.projectId);
  const [params] = useSearchParams();
  const focusId = params.get("milestone");
  const focused = useRef<string | null>(null);

  const ready = plan.isSuccess && payments.isSuccess;
  useEffect(() => {
    if (!ready || !focusId || focused.current === focusId) return;
    const el = document.getElementById(`milestone-${focusId}`);
    if (!el) return; // not this project's milestone: the tab shows as usual
    focused.current = focusId;
    el.scrollIntoView({ block: "start" });
    el.focus({ preventScroll: true });
  }, [ready, focusId]);

  if (plan.isPending || payments.isPending) {
    return <Skeleton className="h-64 w-full rounded-xl" aria-busy="true" />;
  }
  if (plan.isError || payments.isError) {
    const error = plan.error ?? payments.error;
    return (
      <Card>
        <ErrorState
          title="Milestones didn’t load"
          requestId={error instanceof ApiError ? error.requestId : null}
          onRetry={() => {
            void plan.refetch();
            void payments.refetch();
          }}
        />
      </Card>
    );
  }
  const p = plan.data;
  const money = payments.data;
  const f = p.forecast;
  const start = f?.start_date ?? null;
  const day = (d: number) => (start ? formatDate(dayToDate(start, d)) : `day ${String(d)}`);
  const live = new Map((f?.nodes ?? []).map((n) => [n.key, n]));
  const byId = new Map(money.milestones.map((m) => [m.milestone_id, m]));
  const wallet = "wallet_paisa" in money ? money.wallet_paisa : null;

  return (
    <ul className="space-y-3">
      {p.nodes.map((n) => {
        const node = live.get(n.key);
        const m: MilestoneMoney | undefined = byId.get(n.key);
        // The payments overview lists every milestone; the plan alone has no money state.
        const status: MilestoneStatus = m?.status ?? "PLANNED";
        return (
          <li key={n.key}>
            <Card
              id={`milestone-${n.key}`}
              tabIndex={-1}
              className="scroll-mt-24 space-y-3 p-4 outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
            >
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="font-medium text-text">{n.name}</h2>
                <Badge tone={m?.waiting_for_funding ? "warning" : TONE[status]}>
                  {milestoneLabel(status, m?.waiting_for_funding ?? false)}
                </Badge>
                {n.critical ? <Badge tone="danger">Critical path</Badge> : null}
                <span className="ml-auto tabular text-body-sm text-text-muted">
                  {formatBp(n.share_bp ?? 0)}% of the budget
                </span>
              </div>
              {m ? (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <EscrowTimeline stage={m.payment_stage} />
                  <span className="text-body-sm text-text-muted tabular">
                    {m.is_quote ? "Will hold" : "Holds"} {formatMoney(m.amount_paisa)}
                  </span>
                </div>
              ) : null}
              {node ? (
                <Progress
                  value={node.progress_pct}
                  label={`${String(node.progress_pct)}% of its tasks done`}
                  showValue
                />
              ) : null}
              <p className="text-body-sm text-text-muted" data-volatile>
                Planned {day(n.es)} to {day(Math.max(n.es, n.ef - 1))}
                {node
                  ? `; forecast to ${day(Math.max(node.forecast_es, node.forecast_ef - 1))}`
                  : ""}
                {node && node.days_late > 0 ? ` (${String(node.days_late)} days late)` : ""}.
                {m && m.revision_count > 0
                  ? ` ${String(m.revision_count)} ${m.revision_count === 1 ? "revision" : "revisions"}.`
                  : ""}
              </p>
              {m?.submission?.auto_approve_at ? (
                <Countdown
                  deadline={m.submission.auto_approve_at}
                  serverTime={money.server_time}
                  onExpire={() => void payments.refetch()}
                />
              ) : null}
              {m?.frozen_reason ? (
                <Alert tone="warning" title="The escrow is frozen">
                  {m.frozen_reason}. Nothing is paid out until an admin decides.
                </Alert>
              ) : null}
              {m?.waiting_for_funding && !m.can_fund ? (
                <p className="text-body-sm text-text-muted">
                  Its earlier milestones are done; the client funds it before work starts.
                </p>
              ) : null}
              {m && (m.can_fund || m.can_submit) ? (
                <div className="flex flex-wrap gap-2">
                  {m.can_fund ? (
                    <FundButton projectId={ws.projectId} milestone={m} wallet={wallet} />
                  ) : null}
                  {m.can_submit ? <SubmitButton projectId={ws.projectId} milestone={m} /> : null}
                </div>
              ) : null}
              {m?.can_review ? <ReviewPanel projectId={ws.projectId} milestone={m} /> : null}
              {m && m.status !== "PLANNED" && m.status !== "FUNDED" ? (
                <RoundsDisclosure projectId={ws.projectId} milestoneId={m.milestone_id} />
              ) : null}
            </Card>
          </li>
        );
      })}
    </ul>
  );
}
