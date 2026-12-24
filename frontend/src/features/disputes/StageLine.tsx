/**
 * Where a case is (§25.6.3): five named stages, the current one with its target date and who acts
 * next. A stage the case skipped says so. Dates are service targets, "We aim to…" (§25.6.5).
 */
import { Check } from "lucide-react";
import type { DisputeCategory, DisputeStatus } from "@/api/types";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { RULES } from "./rules";

const STAGES = [
  { key: "NEGOTIATION", label: "Direct resolution" },
  { key: "EVIDENCE", label: "Formal case" },
  { key: "UNDER_REVIEW", label: "Investigation" },
  { key: "DECISION", label: "Decision" },
  { key: "APPEAL", label: "Appeal" },
] as const;

const AT: Record<DisputeStatus, number> = {
  OPEN: 0,
  NEGOTIATION: 0,
  EVIDENCE: 1,
  UNDER_REVIEW: 2,
  APPEAL_WINDOW: 4,
  APPEALED: 4,
  RESOLVED: 5,
  SETTLED: 5,
  WITHDRAWN: 5,
  CLOSED: 5,
};

const NEXT: Partial<Record<DisputeStatus, { title: string; who: string; target?: string }>> = {
  NEGOTIATION: {
    title: "Direct resolution",
    who: "The two sides talk it through. Either one can offer a settlement or ask for a formal case.",
    target: "It becomes a formal case on",
  },
  EVIDENCE: {
    title: "Formal case",
    who: "Each side states its case and attaches its files. It moves on once everyone has posted.",
    target: "We aim to finish this stage by",
  },
  UNDER_REVIEW: {
    title: "Investigation",
    who: "An admin with no part in the project reads the records, and may ask either side a question.",
  },
  APPEAL_WINDOW: {
    title: "Decided, can be appealed",
    who: "Each side can accept the decision or appeal it once.",
    target: "Appeals close on",
  },
  APPEALED: {
    title: "Appeal in progress",
    who: "A senior admin who had no part in the decision reviews it.",
  },
};

export function StageLine({
  status,
  category,
  deadline,
  skipped = false,
}: {
  status: DisputeStatus;
  category: DisputeCategory;
  deadline: string | null | undefined;
  /** The opener reported a threat, so nobody was asked to talk it through. */
  skipped?: boolean;
}) {
  const at = AT[status];
  const next = NEXT[status];
  const rule = category in RULES ? RULES[category as keyof typeof RULES] : null;
  const noDirect =
    skipped || category === "UNFAIR_REVIEW" || (rule !== null && !rule.direct && at > 0);
  // How a case that ended early got there: nothing after its last stage happened.
  const early = status === "SETTLED" || status === "WITHDRAWN";
  return (
    <section aria-label="Stage of the case">
      <ol className="flex gap-1.5">
        {STAGES.map((s, i) => {
          const skip = i === 0 && noDirect;
          const done = !early && !skip && i < at;
          const active = i === at;
          return (
            <li
              key={s.key}
              aria-current={active ? "step" : undefined}
              className={cn(
                "min-w-0 flex-1 border-t-4 pt-2 text-caption sm:text-body-sm",
                active || done ? "border-primary" : "border-border",
                active ? "font-semibold text-text" : "text-text-muted",
              )}
            >
              <span className={cn("items-center gap-1", active ? "flex" : "hidden sm:flex")}>
                {done ? (
                  <Check className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
                ) : null}
                <span>{s.label}</span>
              </span>
              <span className="sr-only">
                {active ? "" : ` ${s.label}`}
                {done ? " (done)" : skip ? " (not needed here)" : ""}
              </span>
              {skip ? (
                <span className="hidden text-caption sm:block" aria-hidden="true">
                  Not needed here
                </span>
              ) : null}
            </li>
          );
        })}
      </ol>
      {next ? (
        <p className="mt-3 text-body-sm text-text">
          {next.who}
          {next.target && deadline ? (
            <>
              {" "}
              <span className="text-text-muted" data-volatile>
                {next.target} {formatDateTime(deadline)}.
              </span>
            </>
          ) : null}
        </p>
      ) : null}
    </section>
  );
}
