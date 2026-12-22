/** One written review about a client, with the client's single public response (§25.3.5). */
import { useState } from "react";
import { ApiError } from "@/api/client";
import type { ClientReview } from "@/api/types";
import { RatingStars } from "@/components/RatingStars";
import { Badge } from "@/components/ui/Display";
import { Button } from "@/components/ui/Button";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { Sheet } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { CATEGORY_LABELS } from "@/features/reviews/labels";
import { formatDate } from "@/lib/format";
import { useMe } from "@/features/auth/api";
import { ReportButton } from "@/features/reports/ReportButton";
import { useRespond } from "./api";
import { CATEGORY_ORDER } from "./labels";

const MIN = 20;

function RespondSheet({ clientId, review }: { clientId: string; review: ClientReview }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [short, setShort] = useState(false);
  const respond = useRespond(clientId);
  const error = respond.error instanceof ApiError ? respond.error : null;
  return (
    <Sheet
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) respond.reset();
      }}
      title="Respond to this review"
      description={`Your response appears under ${review.reviewer.name}’s review for everyone on DevSync.`}
      trigger={<Button variant="outline">Respond</Button>}
      footer={
        <Button
          loading={respond.isPending}
          onClick={() => {
            const body = text.trim();
            setShort(body.length < MIN);
            if (body.length < MIN) return;
            respond.mutate(
              { reviewId: review.id, body },
              {
                onSuccess: () => {
                  setOpen(false);
                  toast({ tone: "success", title: "Response published" });
                },
              },
            );
          }}
        >
          Publish response
        </Button>
      }
    >
      <div className="space-y-4">
        <Alert tone="warning">
          You can respond once, and you can’t change it afterwards. The review stays as it is.
        </Alert>
        <FormField
          label="Your response"
          hint="Plain text. Leave out phone numbers, email addresses and passwords."
          error={short ? `Write at least ${String(MIN)} characters.` : error?.fields.body}
        >
          <Textarea
            value={text}
            maxLength={1000}
            counter
            rows={6}
            onChange={(e) => {
              setText(e.target.value);
              if (short) setShort(false);
            }}
          />
        </FormField>
        {error && !error.fields.body ? <Alert tone="danger">{error.message}</Alert> : null}
      </div>
    </Sheet>
  );
}

export function ReviewItem({ clientId, review }: { clientId: string; review: ClientReview }) {
  const { response } = review;
  const me = useMe().data;
  // Others' words can be reported (§25.8); a text an admin hid has nothing left to report.
  const canReport = me !== undefined && me !== null && me.role !== "ADMIN";
  return (
    <li>
      <article aria-label={`Review by ${review.reviewer.name}`} className="py-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="font-medium text-text [overflow-wrap:anywhere]">
              {review.reviewer.name}
            </h3>
            <p className="text-caption text-text-muted [overflow-wrap:anywhere]">
              {review.project_title}, {formatDate(review.submitted_at)}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {review.being_checked ? <Badge tone="warning">Being checked</Badge> : null}
            <RatingStars readOnly value={review.overall} />
            {canReport && review.comment && me.id !== review.reviewer.id ? (
              <ReportButton compact targetType="REVIEW" targetId={review.id} />
            ) : null}
          </div>
        </div>
        {review.hidden_reason ? (
          <p className="mt-3 text-body-sm text-text-muted">
            Hidden by an administrator: {review.hidden_reason}
          </p>
        ) : review.comment ? (
          <p className="mt-3 max-w-prose whitespace-pre-wrap text-body text-text [overflow-wrap:anywhere]">
            {review.comment}
          </p>
        ) : null}
        <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-body-sm">
          {CATEGORY_ORDER.map((c) => {
            const value = review.scores[c];
            return value === undefined ? null : (
              <div key={c} className="flex gap-1.5">
                <dt className="text-text-muted">{CATEGORY_LABELS[c]}</dt>
                <dd className="font-medium tabular text-text">{value} of 5</dd>
              </div>
            );
          })}
        </dl>
        {response ? (
          <div className="mt-4 rounded-md bg-surface-2 p-4">
            <div className="flex items-start justify-between gap-2">
              <p className="text-body-sm font-medium text-text">
                Response from the client, {formatDate(response.created_at)}
              </p>
              {canReport && response.body && me.id !== clientId ? (
                <ReportButton compact targetType="REVIEW_RESPONSE" targetId={response.id} />
              ) : null}
            </div>
            <p className="mt-1 max-w-prose whitespace-pre-wrap text-body-sm text-text [overflow-wrap:anywhere]">
              {response.body ?? `Hidden by an administrator: ${response.hidden_reason ?? ""}`}
            </p>
          </div>
        ) : review.can_respond ? (
          <div className="mt-4">
            <RespondSheet clientId={clientId} review={review} />
          </div>
        ) : null}
      </article>
    </li>
  );
}
