/**
 * Writing one review (spec §13.5 #40; D224, D225, D241): a star rating per category, an overall
 * rating and an optional comment, then a check step, because a review can't be changed once
 * sent. Star inputs are the keyboard-operable radio groups of `RatingStars`.
 */
import { useState } from "react";
import { ApiError } from "@/api/client";
import type { PendingReview, ReviewBody } from "@/api/types";
import { RatingStars, starWords } from "@/components/RatingStars";
import { Button } from "@/components/ui/Button";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { RadioGroup } from "@/components/ui/Choice";
import { Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { useSubmitReview } from "./api";
import { CATEGORIES, CATEGORY_LABELS, reviewPrompt, VERBS } from "./labels";

const AGAIN = "would_work_again";

type Scores = Record<string, number | null>;

export function emptyScores(kind: PendingReview["kind"]): Scores {
  return Object.fromEntries(CATEGORIES[kind].map((c) => [c, null]));
}

/** The request body, or the first missing rating's message. */
export function buildReview(
  pending: PendingReview,
  scores: Scores,
  overall: number | null,
  comment: string,
  again: boolean | null = null,
): ReviewBody | { missing: string } {
  for (const c of CATEGORIES[pending.kind]) {
    if (scores[c] == null) return { missing: c };
  }
  if (overall == null) return { missing: "overall" };
  const client = pending.kind === "DEV_TO_CLIENT";
  if (client && again === null) return { missing: AGAIN };
  const text = comment.trim();
  return {
    kind: pending.kind,
    reviewee_id: pending.reviewee.id,
    overall,
    scores: Object.fromEntries(CATEGORIES[pending.kind].map((c) => [c, scores[c] ?? 0])),
    ...(client ? { would_work_again: again } : {}),
    ...(text ? { comment: text } : {}),
  } as ReviewBody;
}

export function ReviewDialog({
  projectId,
  pending,
  open,
  onOpenChange,
}: {
  projectId: string;
  pending: PendingReview;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [scores, setScores] = useState<Scores>(() => emptyScores(pending.kind));
  const [overall, setOverall] = useState<number | null>(null);
  const [again, setAgain] = useState<boolean | null>(null);
  const [comment, setComment] = useState("");
  const [missing, setMissing] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const submit = useSubmitReview(projectId);
  const error = submit.error instanceof ApiError ? submit.error : null;
  const name = pending.reviewee.name;
  const built = buildReview(pending, scores, overall, comment, again);

  function close(o: boolean) {
    onOpenChange(o);
    if (!o) {
      setChecking(false);
      setMissing(null);
      submit.reset();
    }
  }

  const footer = checking ? (
    <div className="flex w-full flex-col-reverse gap-2 sm:flex-row sm:justify-end">
      <Button
        variant="outline"
        onClick={() => {
          setChecking(false);
        }}
      >
        Back to edit
      </Button>
      <Button
        loading={submit.isPending}
        onClick={() => {
          if ("missing" in built) return;
          submit.mutate(built, {
            onSuccess: () => {
              toast({ tone: "success", title: VERBS.submitted });
              close(false);
            },
          });
        }}
      >
        {VERBS.submit}
      </Button>
    </div>
  ) : (
    <Button
      onClick={() => {
        if ("missing" in built) {
          setMissing(built.missing);
          return;
        }
        setMissing(null);
        setChecking(true);
      }}
    >
      Check review
    </Button>
  );

  return (
    <Dialog
      open={open}
      onOpenChange={close}
      size="lg"
      title={`Review ${name}`}
      description="Reviews stay hidden until everyone has reviewed or the window closes."
      footer={footer}
    >
      {checking && !("missing" in built) ? (
        <div className="space-y-3" aria-live="polite">
          <Alert tone="warning">
            You can’t change a review after you submit it. Check it once more.
          </Alert>
          <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-2 text-body-sm">
            {CATEGORIES[pending.kind].map((c) => (
              <div key={c} className="contents">
                <dt className="text-text-muted">{CATEGORY_LABELS[c]}</dt>
                <dd className="text-text">
                  {starWords((built.scores as Record<string, number>)[c] ?? 0)}
                </dd>
              </div>
            ))}
            <dt className="font-medium text-text">Overall</dt>
            <dd className="font-medium text-text">{starWords(built.overall)}</dd>
            {"would_work_again" in built ? (
              <>
                <dt className="text-text-muted">Would work with them again</dt>
                <dd className="text-text">{built.would_work_again ? "Yes" : "No"}</dd>
              </>
            ) : null}
          </dl>
          {built.comment ? (
            <p className="whitespace-pre-wrap rounded-md bg-surface-2 p-3 text-body-sm text-text">
              {built.comment}
            </p>
          ) : null}
          {error ? <Alert tone="danger">{error.message}</Alert> : null}
        </div>
      ) : (
        <div className="space-y-4">
          <p className="text-body-sm text-text">{reviewPrompt(pending.kind, name)}</p>
          {CATEGORIES[pending.kind].map((c) => (
            <RatingStars
              key={c}
              legend={CATEGORY_LABELS[c] ?? c}
              value={scores[c] ?? null}
              onChange={(v) => {
                setScores((s) => ({ ...s, [c]: v }));
                if (missing === c) setMissing(null);
              }}
              error={missing === c ? "Choose a rating from 1 to 5 stars." : undefined}
            />
          ))}
          <RatingStars
            legend="Overall"
            value={overall}
            onChange={(v) => {
              setOverall(v);
              if (missing === "overall") setMissing(null);
            }}
            error={missing === "overall" ? "Choose an overall rating." : undefined}
          />
          {pending.kind === "DEV_TO_CLIENT" ? (
            <div>
              <RadioGroup
                legend={`Would you work with ${name} again?`}
                value={again === null ? "" : again ? "yes" : "no"}
                onValueChange={(v) => {
                  setAgain(v === "yes");
                  if (missing === AGAIN) setMissing(null);
                }}
                options={[
                  { value: "yes", label: "Yes" },
                  { value: "no", label: "No" },
                ]}
              />
              <p className="mt-1 text-caption text-text-muted">
                Your answer is never shown on its own: only a percentage, from three answers.
              </p>
              {missing === AGAIN ? (
                <p role="alert" className="mt-1 text-body-sm text-danger">
                  Choose yes or no.
                </p>
              ) : null}
            </div>
          ) : null}
          <FormField
            label="Comment (optional)"
            hint={
              pending.kind === "DEV_TO_CLIENT"
                ? "Plain text, shown on the client’s public profile once reviews are revealed. Leave out phone numbers, email addresses and passwords."
                : "Plain text. It’s shown to the project’s participants once reviews are revealed."
            }
          >
            <Textarea
              value={comment}
              maxLength={2000}
              counter
              onChange={(e) => {
                setComment(e.target.value);
              }}
            />
          </FormField>
        </div>
      )}
    </Dialog>
  );
}
