/**
 * Reviews tab `/w/:projectId/reviews` (spec §13.5 #40; D224–D226, D229, D241, D249).
 *
 * During the window: the blind status ("3 of 9 submitted"), when it closes, and the reviews you
 * still owe; your own submitted reviews, read-only. Nobody sees anyone else's review until every
 * expected review is in or the window closes; then all are revealed at once and the project
 * completes. After that: every review, the reasons a review counts at reduced weight (never
 * naming an integrity rule), and "Contest review" on reviews about you.
 */
import { MessageSquareText, Star } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import type { PendingReview, ReviewView } from "@/api/types";
import { RatingStars } from "@/components/RatingStars";
import { Button } from "@/components/ui/Button";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState } from "@/components/ui/Feedback";
import { formatDateTime } from "@/lib/format";
import { useWorkspace } from "@/features/workspace/context";
import { useReviews, useReviewStatus } from "./api";
import { ContestDialog } from "./ContestDialog";
import {
  CATEGORIES,
  CATEGORY_LABELS,
  CONTEST_LABELS,
  KIND_LABELS,
  STATUS_LABELS,
  VISIBILITY_LABELS,
} from "./labels";
import { ReviewDialog } from "./ReviewDialog";

export function submittedSentence(submitted: number, expected: number): string {
  return `${String(submitted)} of ${String(expected)} ${expected === 1 ? "review" : "reviews"} submitted`;
}

function PendingRow({ projectId, pending }: { projectId: string; pending: PendingReview }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <p className="font-medium text-text">{pending.reviewee.name}</p>
        <p className="text-body-sm text-text-muted">{KIND_LABELS[pending.kind]}</p>
      </div>
      {pending.can_review ? (
        <>
          <Button
            onClick={() => {
              setOpen(true);
            }}
          >
            Review {pending.reviewee.name}
          </Button>
          <ReviewDialog
            projectId={projectId}
            pending={pending}
            open={open}
            onOpenChange={setOpen}
          />
        </>
      ) : (
        <span className="text-body-sm text-text-muted">The review window is closed.</span>
      )}
    </li>
  );
}

function ReviewCard({ projectId, review }: { projectId: string; review: ReviewView }) {
  const scores = review.scores as Record<string, number>;
  return (
    <li>
      <article
        aria-label={`${review.reviewer.name} about ${review.reviewee.name}`}
        className="rounded-lg border border-border bg-surface p-4"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="font-medium text-text">
              {review.mine ? "Your review of " : `${review.reviewer.name} about `}
              {review.about_me ? "you" : review.reviewee.name}
            </h3>
            <p className="text-caption text-text-muted" data-volatile>
              {KIND_LABELS[review.kind]}, sent {formatDateTime(review.submitted_at)}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {review.visibility === "HIDDEN" ? (
              <Badge tone="neutral">{VISIBILITY_LABELS.HIDDEN}</Badge>
            ) : null}
            {review.status !== "ACTIVE" ? (
              <Badge tone={review.status === "CONTESTED" ? "warning" : "danger"}>
                {STATUS_LABELS[review.status]}
              </Badge>
            ) : null}
          </div>
        </div>
        <div className="mt-3 flex items-center gap-2">
          <span className="text-body-sm font-medium text-text">Overall</span>
          <RatingStars readOnly value={review.overall} />
        </div>
        <dl className="mt-2 grid gap-x-6 gap-y-1 sm:grid-cols-3">
          {CATEGORIES[review.kind]
            .filter((c) => c in scores)
            .map((c) => (
              <div key={c} className="flex items-center justify-between gap-2 sm:block">
                <dt className="text-caption text-text-muted">{CATEGORY_LABELS[c]}</dt>
                <dd>
                  <RatingStars readOnly value={scores[c] ?? null} />
                </dd>
              </div>
            ))}
        </dl>
        {review.comment ? (
          <p className="mt-3 whitespace-pre-wrap text-body-sm text-text [overflow-wrap:anywhere]">
            {review.comment}
          </p>
        ) : null}
        {review.comment_hidden_reason ? (
          <p className="mt-3 text-body-sm text-text-muted">
            Hidden by an administrator: {review.comment_hidden_reason}
          </p>
        ) : null}
        {review.about_me && review.kind === "DEV_TO_CLIENT" && review.visibility === "VISIBLE" ? (
          <p className="mt-3 text-body-sm">
            <Link
              to={`/clients/${review.reviewee.id}`}
              className="text-primary underline-offset-4 hover:underline"
            >
              See it on your public profile, where you can respond
            </Link>
          </p>
        ) : null}
        {review.weight_reasons.length ? (
          <ul className="mt-3 space-y-1 text-body-sm text-text-muted">
            {review.weight_reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        ) : null}
        {review.contest_status ? (
          <p className="mt-2 text-body-sm text-text-muted">
            Contest: {CONTEST_LABELS[review.contest_status]}
          </p>
        ) : null}
        {review.can_contest ? (
          <div className="mt-3">
            <ContestDialog projectId={projectId} review={review} />
          </div>
        ) : null}
      </article>
    </li>
  );
}

export default function ReviewsTab() {
  const ws = useWorkspace();
  const status = useReviewStatus(ws.projectId);
  const list = useReviews(ws.projectId);
  if (status.isPending || list.isPending) {
    return (
      <div className="space-y-3" aria-busy="true" aria-label="Loading reviews">
        <Skeleton className="h-28 w-full rounded-xl" />
        <Skeleton className="h-40 w-full rounded-xl" />
      </div>
    );
  }
  if (status.isError || list.isError) {
    const err = status.error ?? list.error;
    return (
      <Card>
        <ErrorState
          title="Reviews didn’t load"
          requestId={err instanceof ApiError ? err.requestId : null}
          onRetry={() => {
            void status.refetch();
            void list.refetch();
          }}
        />
      </Card>
    );
  }
  const s = status.data;
  const items = list.data.items;
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader
          title={s.revealed ? "Reviews are revealed" : "Reviews are hidden for now"}
          description={
            s.revealed
              ? "Everyone can see every review. The project is complete."
              : "Nobody sees a review, not even the person reviewed, until everyone has reviewed or the window closes."
          }
        />
        <div className="space-y-2 px-5 pb-5">
          <p className="text-lead font-semibold text-text tabular">
            {submittedSentence(s.submitted_count, s.expected_count)}
          </p>
          {!s.revealed && s.closes_at ? (
            <p className="text-body-sm text-text-muted" data-volatile>
              The window closes {formatDateTime(s.closes_at)}.
            </p>
          ) : null}
          {s.revealed && s.revealed_at ? (
            <p className="text-body-sm text-text-muted" data-volatile>
              Revealed {formatDateTime(s.revealed_at)}.
            </p>
          ) : null}
        </div>
      </Card>

      {!s.revealed && s.my_expected_count > 0 ? (
        <Card>
          <CardHeader
            title="Your reviews"
            description={
              s.pending.length
                ? `${String(s.my_submitted_count)} of ${String(s.my_expected_count)} done. Each review is sent once and can’t be changed.`
                : "You’ve reviewed everyone. Reviews are revealed when everyone has, or when the window closes."
            }
          />
          {s.pending.length ? (
            <ul className="divide-y divide-border px-5 pb-2" aria-label="Reviews you still owe">
              {s.pending.map((p) => (
                <PendingRow key={p.reviewee.id} projectId={ws.projectId} pending={p} />
              ))}
            </ul>
          ) : null}
        </Card>
      ) : null}

      {items.length ? (
        <section aria-label={s.revealed ? "All reviews" : "Reviews you sent"} className="space-y-3">
          <h2 className="text-body font-semibold text-text">
            {s.revealed ? "All reviews" : "Reviews you sent"}
          </h2>
          <ul className="space-y-3">
            {items.map((r) => (
              <ReviewCard key={r.id} projectId={ws.projectId} review={r} />
            ))}
          </ul>
        </section>
      ) : s.revealed ? (
        <Card>
          <EmptyState
            icon={<MessageSquareText />}
            title="No reviews were written"
            description="The window closed before anyone reviewed. The project is complete."
          />
        </Card>
      ) : s.my_expected_count === 0 ? (
        <Alert tone="info" title="You don’t review on this project">
          <span className="inline-flex items-center gap-1">
            <Star aria-hidden="true" className="size-4" />
            Reviews appear here when they are revealed.
          </span>
        </Alert>
      ) : null}
    </div>
  );
}
