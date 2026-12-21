/** One sanction with its reason, rules and appeal; the person's page and the admin's share it. */
import type { ReactNode } from "react";
import { Link } from "react-router";
import type { Sanction } from "@/api/types";
import { Badge, type Tone } from "@/components/ui/Display";
import { appealResultLabel, appealStatusLabel } from "@/features/disputes/labels";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { isTimed } from "./SanctionFields";
import { SANCTION_STATUS_LABELS, sanctionTitle, untilText } from "./labels";

function tone(s: Sanction): Tone {
  if (s.status === "FINAL") return "danger";
  if (s.status !== "ACTIVE") return "neutral";
  return s.kind === "SUSPENSION" || s.kind === "BAN" ? "danger" : "warning";
}

export function SanctionItem({
  s,
  caseLink,
  highlight = false,
  children,
}: {
  s: Sanction;
  /** Where its dispute opens for this reader. */
  caseLink: (disputeId: string) => string;
  highlight?: boolean;
  children?: ReactNode;
}) {
  const a = s.appeal;
  return (
    <li
      id={`sanction-${s.id}`}
      className={cn("flex scroll-mt-24 flex-col gap-3 p-5", highlight && "bg-primary-soft")}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-medium text-text">{sanctionTitle(s.kind, s.scopes)}</h3>
        <Badge tone={tone(s)}>{SANCTION_STATUS_LABELS[s.status]}</Badge>
      </div>
      <p className="text-caption text-text-muted" data-volatile>
        Since {formatDateTime(s.starts_at)}.{isTimed(s.kind) ? ` ${untilText(s.ends_at)}.` : ""}
        {s.final_at ? ` Final since ${formatDateTime(s.final_at)}.` : ""}
      </p>
      {s.protective ? (
        <p className="text-body-sm text-text">
          This protects people while a case is looked into. It is not a finding.
        </p>
      ) : null}
      <p className="whitespace-pre-line text-body-sm text-text [overflow-wrap:anywhere]">
        {s.reason}
      </p>
      <p className="text-body-sm text-text-muted">
        Policy sections:{" "}
        {s.policy_sections.map((p) => (p.heading ? `${p.id} ${p.heading}` : p.id)).join("; ")}
      </p>
      {s.lifted_reason ? (
        <p className="text-body-sm text-text [overflow-wrap:anywhere]">
          <span className="text-text-muted">Why it ended early: </span>
          {s.lifted_reason}
        </p>
      ) : null}
      {s.dispute_id ? (
        <p>
          <Link
            to={caseLink(s.dispute_id)}
            className="inline-flex min-h-11 items-center text-body-sm font-medium text-primary hover:underline lg:min-h-0"
          >
            Open the dispute it belongs to
          </Link>
        </p>
      ) : null}
      {a ? (
        <div className="flex flex-col gap-2 rounded-md border border-border bg-surface p-4">
          <p className="text-body-sm font-medium text-text">
            Appeal: {a.result ? appealResultLabel(a.result) : appealStatusLabel(a.status)}
          </p>
          <p className="text-caption text-text-muted" data-volatile>
            Filed {formatDateTime(a.created_at)}
          </p>
          <p className="whitespace-pre-line text-body-sm text-text [overflow-wrap:anywhere]">
            {a.grounds}
          </p>
          {a.overlooked_evidence ? (
            <p className="text-body-sm text-text [overflow-wrap:anywhere]">
              <span className="text-text-muted">Overlooked evidence: </span>
              {a.overlooked_evidence}
            </p>
          ) : null}
          {a.procedural_issue ? (
            <p className="text-body-sm text-text [overflow-wrap:anywhere]">
              <span className="text-text-muted">Procedure: </span>
              {a.procedural_issue}
            </p>
          ) : null}
          {a.result_reason ? (
            <p className="text-body-sm text-text [overflow-wrap:anywhere]">
              <span className="text-text-muted">Answer: </span>
              {a.result_reason}
            </p>
          ) : null}
        </div>
      ) : null}
      {children}
    </li>
  );
}
