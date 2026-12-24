/**
 * "Report" on a person or an item (§25.8). The reported person never learns who reported; the
 * reporter is told the outcome in general terms on /reports.
 */
import { Flag } from "lucide-react";
import { useState } from "react";
import type { ReportCategory, ReportTarget } from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { FormField } from "@/components/ui/Field";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { useSendReport } from "./api";
import { REPORT_CATEGORIES, REPORT_CATEGORY_LABELS } from "./labels";

const WHAT: Record<ReportTarget, string> = {
  USER: "this person",
  REVIEW: "this review",
  REVIEW_RESPONSE: "this response",
  TASK_COMMENT: "this comment",
  DISCUSSION_POST: "this post",
  DISPUTE_STATEMENT: "this statement",
};

export function ReportButton({
  targetType,
  targetId,
  compact = false,
  defaultCategory,
}: {
  targetType: ReportTarget;
  targetId: string;
  /** An icon-sized button for lists of comments and posts. */
  compact?: boolean;
  defaultCategory?: ReportCategory;
}) {
  const send = useSendReport();
  const [category, setCategory] = useState<ReportCategory | undefined>(defaultCategory);
  const label = `Report ${WHAT[targetType]}`;
  return (
    <ReasonDialog
      trigger={
        <Button
          variant="ghost"
          size={compact ? "sm" : "md"}
          aria-label={compact ? label : undefined}
          className="min-h-11 min-w-11"
        >
          <Flag className="size-4" aria-hidden="true" />
          {compact ? null : <span>Report</span>}
        </Button>
      }
      title={label}
      description="An admin reviews every report. The person won’t learn who reported them, and you’ll see the outcome under Your reports."
      label="What happened"
      actionLabel="Send report"
      min={20}
      max={2000}
      ready={category !== undefined}
      onSubmit={async (description) => {
        if (category === undefined) return;
        await send.mutateAsync({
          target_type: targetType,
          target_id: targetId,
          category,
          description,
          file_ids: [],
        });
        setCategory(defaultCategory);
        toast({
          tone: "success",
          title: "Report sent",
          description:
            category === "HARASSMENT_OR_THREAT"
              ? "An admin will look at it first. If you’re in danger, contact the police."
              : "An admin will review it. You’ll see the outcome under Your reports.",
        });
      }}
    >
      <FormField label="What kind of problem is it?" required>
        {(a11y) => (
          <Select
            {...a11y}
            value={category}
            onChange={(v) => {
              setCategory(v as ReportCategory);
            }}
            placeholder="Choose a category"
            options={REPORT_CATEGORIES.map((c) => ({ value: c, label: REPORT_CATEGORY_LABELS[c] }))}
          />
        )}
      </FormField>
    </ReasonDialog>
  );
}
