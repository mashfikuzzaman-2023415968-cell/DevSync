/**
 * A milestone's money as a short path (spec §13.3 EscrowTimeline; D199): Not funded → Funded →
 * In review → Paid. A frozen escrow (a dispute) or a refund ends the path instead of "Paid".
 * Each step is an icon and a word, never colour alone; the current step is `aria-current`.
 */
import { Check, CircleDashed, Lock, RotateCcw, Snowflake } from "lucide-react";
import { paymentStageLabel, type PaymentStage } from "@/features/payments/labels";
import { cn } from "@/lib/cn";

const PATH: PaymentStage[] = ["NOT_FUNDED", "FUNDED", "IN_REVIEW", "PAID"];

export function stagesFor(stage: PaymentStage): PaymentStage[] {
  if (stage === "FROZEN" || stage === "REFUNDED") return ["NOT_FUNDED", "FUNDED", stage];
  return PATH;
}

export function EscrowTimeline({ stage, className }: { stage: PaymentStage; className?: string }) {
  const steps = stagesFor(stage);
  const at = steps.indexOf(stage);
  return (
    <ol
      aria-label={`Payment: ${paymentStageLabel(stage)}`}
      className={cn("flex flex-wrap items-center gap-x-2 gap-y-1 text-caption", className)}
    >
      {steps.map((s, i) => {
        const done = i < at || (i === at && s === "PAID");
        const current = i === at;
        const Icon =
          s === "FROZEN"
            ? Snowflake
            : s === "REFUNDED"
              ? RotateCcw
              : done
                ? Check
                : current
                  ? Lock
                  : CircleDashed;
        return (
          <li
            key={s}
            aria-current={current ? "step" : undefined}
            className="flex items-center gap-2"
          >
            {i > 0 ? (
              <span
                aria-hidden="true"
                className={cn("h-px w-4 sm:w-6", i <= at ? "bg-primary" : "bg-border")}
              />
            ) : null}
            <span
              className={cn(
                "inline-flex items-center gap-1 rounded-full px-2 py-0.5",
                current && s === "FROZEN" && "bg-warning-bg font-medium text-warning",
                current && s !== "FROZEN" && "bg-primary-soft font-medium text-text",
                !current && done && "text-text-muted",
                !current && !done && "text-text-subtle",
              )}
            >
              <Icon className="size-3.5" aria-hidden="true" />
              {paymentStageLabel(s)}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
