/**
 * Contesting a review about you (spec §13.5 #40; D226): a reason of 20–2000 characters. The
 * review stops counting until an admin decides; the reviewer is told, but never sees the reason.
 */
import { useState } from "react";
import { ApiError } from "@/api/client";
import type { ReviewView } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { formatDate } from "@/lib/format";
import { useContest } from "./api";
import { VERBS } from "./labels";

export const MIN_REASON = 20;

export function reasonError(reason: string): string | undefined {
  return reason.trim().length < MIN_REASON
    ? "At least 20 characters, so an admin can understand it."
    : undefined;
}

export function ContestDialog({ projectId, review }: { projectId: string; review: ReviewView }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const contest = useContest(projectId);
  const error = contest.error instanceof ApiError ? contest.error : null;
  const invalid = reasonError(reason);
  return (
    <>
      <Button
        variant="outline"
        size="sm"
        className="min-h-11 lg:min-h-9"
        onClick={() => {
          setOpen(true);
        }}
      >
        {VERBS.contest}
      </Button>
      <Dialog
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          if (!o) {
            contest.reset();
            setTouched(false);
          }
        }}
        title="Contest this review"
        description={`It won’t count while an admin looks at it. ${review.reviewer.name} is told it was contested but doesn’t see your reason.`}
        footer={
          <Button type="submit" form="contest-review" loading={contest.isPending}>
            {VERBS.contest}
          </Button>
        }
      >
        <form
          id="contest-review"
          noValidate
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (invalid) return;
            contest.mutate(
              { reviewId: review.id, body: { reason: reason.trim(), evidence_ids: [] } },
              {
                onSuccess: () => {
                  toast({ tone: "success", title: VERBS.contested });
                  setOpen(false);
                },
              },
            );
          }}
        >
          {review.contest_deadline ? (
            <p className="text-body-sm text-text-muted" data-volatile>
              You can contest until {formatDate(review.contest_deadline)}.
            </p>
          ) : null}
          <FormField
            label="Why this review is unfair"
            error={touched ? invalid : undefined}
            required
          >
            <Textarea
              value={reason}
              maxLength={2000}
              counter
              onChange={(e) => {
                setReason(e.target.value);
              }}
            />
          </FormField>
          {error ? <Alert tone="danger">{error.message}</Alert> : null}
        </form>
      </Dialog>
    </>
  );
}
