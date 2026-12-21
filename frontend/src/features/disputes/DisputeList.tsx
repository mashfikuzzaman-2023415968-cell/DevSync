/**
 * A list of disputes for their parties (client Disputes, screen 27, and the workspace's Disputes
 * tab, screen 42): category, project or milestone, state, when the stage ends; each row
 * opens the case at `/disputes/:id`.
 */
import { ChevronRight, Gavel } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import type { DisputeListItem } from "@/api/types";
import { EmptyState } from "@/components/ui/Feedback";
import { formatDate, formatRelative } from "@/lib/format";
import { DisputeStatusBadge } from "./CaseParts";
import { disputeCategoryLabel } from "./labels";

const STAGE_ENDS: Partial<Record<DisputeListItem["status"], string>> = {
  NEGOTIATION: "Becomes a formal case",
  EVIDENCE: "This stage ends",
  APPEAL_WINDOW: "Appeals close",
};

export function DisputeRows({
  items,
  showProject,
  empty,
}: {
  items: DisputeListItem[];
  showProject: boolean;
  empty: { title: string; description: string; action?: ReactNode };
}) {
  if (items.length === 0) {
    return (
      <EmptyState
        icon={<Gavel className="size-6" aria-hidden="true" />}
        title={empty.title}
        description={empty.description}
        action={empty.action}
      />
    );
  }
  return (
    <ul className="divide-y divide-border" aria-label="Disputes">
      {items.map((d) => {
        const what = [showProject ? d.project_title : null, d.milestone_name]
          .filter(Boolean)
          .join(", ");
        return (
          <li key={d.id}>
            <Link
              to={`/disputes/${d.id}`}
              aria-label={`Open the ${disputeCategoryLabel(d.category).toLowerCase()} dispute${d.milestone_name ? ` about ${d.milestone_name}` : ""}${showProject ? ` on ${d.project_title}` : ""}`}
              className="flex min-h-11 items-center gap-3 px-5 py-3 hover:bg-surface-2"
            >
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-text">{disputeCategoryLabel(d.category)}</span>
                  <DisputeStatusBadge status={d.status} />
                </span>
                <span className="mt-0.5 block text-body-sm text-text-muted" data-volatile>
                  {what ? `${what}. ` : ""}
                  {d.status === "EVIDENCE" && d.evidence_deadline
                    ? `Evidence closes ${formatRelative(d.evidence_deadline)}.`
                    : d.stage_deadline && STAGE_ENDS[d.status]
                      ? `${STAGE_ENDS[d.status] ?? ""} ${formatRelative(d.stage_deadline)}.`
                      : d.resolved_at
                        ? `Decided ${formatDate(d.resolved_at)}.`
                        : `Opened ${formatDate(d.created_at)}.`}
                </span>
              </span>
              <ChevronRight className="size-4 shrink-0 text-text-muted" aria-hidden="true" />
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
