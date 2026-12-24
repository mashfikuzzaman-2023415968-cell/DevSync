/**
 * Pieces every dispute view shares (§13.5 screens 42 and 49): the status badge, the evidence
 * tabs (one snapshot per kind, captured when the dispute opened; read only when its tab opens),
 * the statements thread and the decision as everyone reads it.
 */
import { FileText } from "lucide-react";
import { useState, type ReactNode } from "react";
import { ApiError } from "@/api/client";
import type { DisputeEvidence, DisputeStatus, EvidenceKind, EvidenceTabInfo } from "@/api/types";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Tabs } from "@/components/ui/Disclosure";
import { Alert, EmptyState, ErrorState } from "@/components/ui/Feedback";
import { ReportButton } from "@/features/reports/ReportButton";
import { formatDateTime, formatMoney } from "@/lib/format";
import { useEvidence } from "./api";
import {
  disputeStatusLabel,
  disputeStatusTone,
  evidenceLabel,
  outcomeLabel,
  sideLabel,
  statementLabel,
  termLabel,
  type Side,
} from "./labels";

export function DisputeStatusBadge({ status }: { status: DisputeStatus }) {
  return <Badge tone={disputeStatusTone(status)}>{disputeStatusLabel(status)}</Badge>;
}

type Item = Record<string, unknown>;

function str(v: unknown): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  return JSON.stringify(v);
}
const when = (v: unknown): string => (typeof v === "string" && v ? formatDateTime(v) : "");

function Row({ title, meta, children }: { title: ReactNode; meta?: string; children?: ReactNode }) {
  return (
    <li className="px-5 py-3">
      <p className="font-medium text-text [overflow-wrap:anywhere]">{title}</p>
      {meta ? (
        <p className="text-caption text-text-muted" data-volatile>
          {meta}
        </p>
      ) : null}
      {children ? (
        <div className="mt-1 whitespace-pre-line text-body-sm text-text [overflow-wrap:anywhere]">
          {children}
        </div>
      ) : null}
    </li>
  );
}

function Files({ item }: { item: Item }) {
  const files = (item.files as { id: string; name: string }[] | undefined) ?? [];
  if (files.length === 0) return null;
  return (
    <ul className="mt-1 flex flex-wrap gap-2">
      {files.map((f) => (
        <li key={f.id} className="inline-flex items-center gap-1 text-caption text-text-muted">
          <FileText className="size-3.5" aria-hidden="true" />
          {f.name}
        </li>
      ))}
    </ul>
  );
}

/** One item of a snapshot, worded for its kind (anything unexpected shows its fields). */
function EvidenceItem({ kind, item }: { kind: EvidenceKind; item: Item }) {
  switch (kind) {
    case "REQUIREMENTS":
      return (
        <Row title={str(item.milestone_name) || str(item.project_title)}>
          {str(item.milestone_description) ||
            str(item.project_description) ||
            str(item.project_summary)}
          {item.share_bp !== null && item.share_bp !== undefined
            ? `\nShare of the budget: ${String(Number(item.share_bp) / 100)} %; planned ${str(item.duration_days)} days.`
            : null}
        </Row>
      );
    case "SUBMISSIONS":
      return (
        <Row
          title={`Round ${str(item.round)}: ${str(item.decision).toLowerCase().replaceAll("_", " ")}`}
          meta={when(item.submitted_at)}
        >
          {str(item.description)}
          {item.comment ? `\nComment: ${str(item.comment)}` : null}
          <Files item={item} />
        </Row>
      );
    case "REVISIONS":
      return (
        <Row title={`Round ${str(item.round)}: changes asked`} meta={when(item.decided_at)}>
          {str(item.comment)}
        </Row>
      );
    case "DISCUSSION":
      return (
        <Row
          title={`${str(item.author)}${item.thread ? ` in “${str(item.thread)}”` : ""}`}
          meta={[
            when(item.created_at),
            item.edited_at ? "edited" : "",
            item.deleted_at ? "deleted" : "",
          ]
            .filter(Boolean)
            .join(", ")}
        >
          {str(item.body)}
          {Array.isArray(item.history) && item.history.length
            ? `\nEarlier versions: ${(item.history as Item[]).map((h) => `“${str(h.body)}”`).join("; ")}`
            : null}
        </Row>
      );
    case "APPROVALS":
      return item.round !== undefined ? (
        <Row
          title={`Round ${str(item.round)}: ${str(item.decision).toLowerCase().replaceAll("_", " ")}${item.auto ? " (automatic)" : ""}`}
          meta={when(item.decided_at)}
        />
      ) : (
        <Row
          title={`Milestone now ${str(item.milestone_status).toLowerCase().replaceAll("_", " ")}`}
        >
          {`Revisions so far: ${str(item.revision_count)}`}
        </Row>
      );
    case "TASK_BOARD":
      return (
        <Row
          title={str(item.title)}
          meta={`${str(item.status).toLowerCase().replaceAll("_", " ")}${item.assignee ? `, ${str(item.assignee)}` : ""}, ${str(item.estimate_hours)} h`}
        />
      );
    case "CHECKINS":
      return (
        <Row title={`${str(item.member)}, week of ${str(item.week_start)}`}>
          {`Done: ${str(item.done)}\nNext: ${str(item.next)}`}
          {item.blockers ? `\nBlockers: ${str(item.blockers)}` : null}
        </Row>
      );
    case "SPLIT":
      return (
        <Row title={`Split: ${str(item.status).toLowerCase().replaceAll("_", " ")}`}>
          {(Array.isArray(item.shares) ? (item.shares as Item[]) : [])
            .map((s) => `${str(s.member)} ${String(Number(s.share_bp) / 100)} %`)
            .join(", ")}
        </Row>
      );
    case "REVIEW":
      return (
        <Row title={`${str(item.reviewer)} about ${str(item.reviewee)}: ${str(item.overall)} of 5`}>
          {str(item.comment)}
          {item.weight !== undefined ? `\nWeight ${str(item.weight)}` : null}
        </Row>
      );
    case "GITHUB": {
      const login = item.author ? `@${str(item.author)}` : "Someone without a GitHub account";
      const pull = item.kind === "PULL_REQUEST";
      return (
        <Row
          title={pull ? `Pull request #${str(item.id)}` : `Commit ${str(item.id).slice(0, 7)}`}
          meta={when(item.at)}
        >
          {item.member ? `${str(item.member)} (${login})` : login}
          {pull
            ? item.merged_at
              ? `, merged ${when(item.merged_at)}`
              : `, ${item.state === "OPEN" ? "open" : "closed without merging"}`
            : null}
        </Row>
      );
    }
    case "AGREEMENT":
      return (
        <Row
          title={`Version ${str(item.version)}: ${str(item.status).toLowerCase()}`}
          meta={when(item.accepted_at)}
        >
          {item.reason ? `Changed because: ${str(item.reason)}` : null}
        </Row>
      );
    case "PAYMENTS":
      return (
        <Row
          title={`${str(item.milestone_name)}: ${str(item.kind).replaceAll("_", " ").toLowerCase()}`}
          meta={when(item.at)}
        >
          {typeof item.amount_paisa === "number" ? formatMoney(item.amount_paisa) : null}
        </Row>
      );
    default:
      return <Row title={JSON.stringify(item)} />;
  }
}

function EvidencePanel({
  disputeId,
  kind,
  admin,
}: {
  disputeId: string;
  kind: EvidenceKind;
  admin: boolean;
}) {
  const q = useEvidence(disputeId, kind, admin);
  if (q.isPending) return <Skeleton className="m-5 h-24" />;
  if (q.isError) {
    return (
      <ErrorState
        requestId={q.error instanceof ApiError ? q.error.requestId : null}
        onRetry={() => void q.refetch()}
      />
    );
  }
  const e: DisputeEvidence = q.data;
  const items = e.items as Item[];
  return (
    <div>
      <p className="px-5 pt-4 text-caption text-text-muted" data-volatile>
        {e.source === "MIGRATION"
          ? "Captured when disputes were added to DevSync, not when this one opened."
          : e.as_of
            ? `Captured ${formatDateTime(e.as_of)}, when the dispute opened. Later changes don’t alter it.`
            : null}
      </p>
      {e.note ? <p className="px-5 pt-2 text-body-sm text-text-muted">{e.note}</p> : null}
      {items.length === 0 && !e.note ? (
        <p className="px-5 py-4 text-body-sm text-text-muted">Nothing of this kind.</p>
      ) : (
        <ul className="divide-y divide-border">
          {items.map((item, i) => (
            <EvidenceItem key={i} kind={kind} item={item} />
          ))}
        </ul>
      )}
      {e.truncated ? (
        <p className="px-5 pb-4 text-caption text-text-muted">
          Showing {items.length} of {e.total}: the snapshot keeps the first part of a long list.
        </p>
      ) : null}
    </div>
  );
}

export function EvidenceTabs({
  disputeId,
  tabs,
  admin = false,
}: {
  disputeId: string;
  tabs: EvidenceTabInfo[];
  admin?: boolean;
}) {
  const [kind, setKind] = useState<EvidenceKind | null>(tabs[0]?.kind ?? null);
  if (tabs.length === 0 || kind === null) return null;
  return (
    <Card>
      <CardHeader
        title="Evidence"
        description="What the project held when the dispute opened, frozen so neither side can change it."
      />
      <Tabs
        label="Evidence"
        value={kind}
        onValueChange={(v) => {
          setKind(v as EvidenceKind);
        }}
        className="px-5"
        items={tabs.map((t) => ({
          value: t.kind,
          label: `${evidenceLabel(t.kind)}${t.total ? ` (${String(t.total)})` : ""}`,
          content: <EvidencePanel disputeId={disputeId} kind={t.kind} admin={admin} />,
        }))}
      />
    </Card>
  );
}

export interface ThreadEntry {
  id: string;
  author: string;
  side?: Side | null;
  mine?: boolean;
  body: string;
  created_at: string;
  file_ids?: string[] | null;
  kind?: Parameters<typeof statementLabel>[0];
  terms?: string[];
}

export function StatementsThread({
  statements,
  empty,
  reportable = false,
}: {
  statements: ThreadEntry[];
  empty: string;
  /** A party reads it: others' statements can be reported (§25.8). */
  reportable?: boolean;
}) {
  if (statements.length === 0) {
    return <EmptyState title="No statements yet" description={empty} />;
  }
  return (
    <ol className="divide-y divide-border">
      {statements.map((s) => (
        <li key={s.id} className="px-5 py-4">
          <p className="flex flex-wrap items-baseline gap-x-2">
            <span className="font-medium text-text">{s.mine ? "You" : s.author}</span>
            {s.side ? (
              <span className="text-caption text-text-muted">{sideLabel(s.side)}</span>
            ) : null}
            {s.kind && s.kind !== "STATEMENT" ? (
              <span className="text-caption text-text-muted">{statementLabel(s.kind)}</span>
            ) : null}
            <span className="text-caption text-text-muted" data-volatile>
              {formatDateTime(s.created_at)}
            </span>
            {reportable && !s.mine ? (
              <span className="ml-auto">
                <ReportButton compact targetType="DISPUTE_STATEMENT" targetId={s.id} />
              </span>
            ) : null}
          </p>
          <p className="mt-1 whitespace-pre-line text-body text-text [overflow-wrap:anywhere]">
            {s.body}
          </p>
          {s.terms?.length ? (
            <p className="mt-1 text-caption text-text-muted">
              About: {s.terms.map(termLabel).join("; ")}
            </p>
          ) : null}
          {s.file_ids && s.file_ids.length > 0 ? (
            <p className="mt-1 text-caption text-text-muted">
              {s.file_ids.length} {s.file_ids.length === 1 ? "file" : "files"} attached
            </p>
          ) : null}
        </li>
      ))}
    </ol>
  );
}

export function OutcomeCard({
  outcome,
  yourAmount,
}: {
  outcome: {
    kind: Parameters<typeof outcomeLabel>[0];
    release_bp?: number | null;
    reason: string;
    decided_at: string;
    waiting?: boolean;
  };
  yourAmount?: number | null;
}) {
  return (
    <Alert tone="success" title={`Decided: ${outcomeLabel(outcome.kind)}`}>
      <p className="whitespace-pre-line [overflow-wrap:anywhere]">{outcome.reason}</p>
      <p className="mt-2 text-body-sm text-text-muted" data-volatile>
        {outcome.release_bp !== null &&
        outcome.release_bp !== undefined &&
        outcome.kind === "PARTIAL"
          ? `${String(outcome.release_bp / 100)} % released. `
          : ""}
        {yourAmount ? `Your part: ${formatMoney(yourAmount)}. ` : ""}
        Decided {formatDateTime(outcome.decided_at)}.
        {outcome.waiting ? " It is carried out once the time to appeal has passed." : ""}
      </p>
    </Alert>
  );
}
