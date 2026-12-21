/**
 * What can be done to one milestone's money (spec §13.5 screen 32; D184–D189, D199, D217). Every
 * button is shown only when the server's flag says the write would be accepted, and every amount
 * comes from the server:
 * - Fund escrow (the client): the quote G = fee + escrow; AMOUNT_CHANGED refetches the quote,
 *   INSUFFICIENT_FUNDS shows the shortfall with "Add money" prefilled.
 * - Submit milestone (the lead): what was delivered.
 * - Review (the client): Approve and release payment with a rating, Request changes with a reason,
 *   Open dispute (freezes the escrow; explained before it happens).
 * - Rounds: every submission and its decision, newest first.
 */
import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import type { AgreementItem, MilestoneMoney, Submission } from "@/api/types";
import { RatingStars } from "@/components/RatingStars";
import { Button } from "@/components/ui/Button";
import { RadioGroup } from "@/components/ui/Choice";
import { Skeleton } from "@/components/ui/Display";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { useAgreement } from "@/features/agreement/api";
import { formatDateTime, formatMoney } from "@/lib/format";
import {
  useApprove,
  useFund,
  useIntentKey,
  useOpenDispute,
  useRequestChanges,
  useSubmissions,
  useSubmitMilestone,
} from "./api";
import { CriteriaPicker, unmetBody, unmetOk, type Unmet } from "./CriteriaPicker";
import { submissionLabel } from "./labels";
import { DepositDialog } from "./WalletCard";

function errorOf(error: unknown): ApiError | null {
  return error instanceof ApiError ? error : null;
}

// --------------------------------------------------------------------------- fund

export function FundButton({
  projectId,
  milestone,
  wallet,
}: {
  projectId: string;
  milestone: MilestoneMoney;
  wallet: number | null;
}) {
  const [open, setOpen] = useState(false);
  const [deposit, setDeposit] = useState(false);
  const fund = useFund(projectId);
  const intent = useIntentKey();
  const err = errorOf(fund.error);
  const shortfall =
    err?.code === "INSUFFICIENT_FUNDS" && typeof err.details.shortfall_paisa === "number"
      ? err.details.shortfall_paisa
      : null;
  const close = (o: boolean) => {
    setOpen(o);
    if (!o) {
      intent.reset();
      fund.reset();
    }
  };
  return (
    <>
      <Button
        onClick={() => {
          setOpen(true);
        }}
      >
        Fund escrow
      </Button>
      <Dialog
        open={open}
        onOpenChange={close}
        title={`Fund “${milestone.name}”`}
        description="The money is held in escrow and paid to the team when you approve the milestone."
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => {
                close(false);
              }}
            >
              Cancel
            </Button>
            <Button
              loading={fund.isPending}
              onClick={() => {
                fund.mutate(
                  {
                    milestoneId: milestone.milestone_id,
                    gross: milestone.gross_paisa,
                    key: intent.key(),
                  },
                  {
                    onSuccess: () => {
                      toast({ tone: "success", title: "Escrow funded" });
                      close(false);
                    },
                  },
                );
              }}
            >
              Fund {formatMoney(milestone.gross_paisa)}
            </Button>
          </>
        }
      >
        <dl className="grid grid-cols-[1fr_auto] gap-x-6 gap-y-2 text-body-sm tabular">
          <dt className="text-text-muted">Held in escrow for the team</dt>
          <dd className="text-right text-text">{formatMoney(milestone.amount_paisa)}</dd>
          <dt className="text-text-muted">Platform fee</dt>
          <dd className="text-right text-text">{formatMoney(milestone.fee_paisa)}</dd>
          <dt className="border-t border-border pt-2 font-medium text-text">You pay</dt>
          <dd className="border-t border-border pt-2 text-right font-semibold text-text">
            {formatMoney(milestone.gross_paisa)}
          </dd>
          {wallet !== null ? (
            <>
              <dt className="text-text-muted">Your wallet</dt>
              <dd className="text-right text-text">{formatMoney(wallet)}</dd>
            </>
          ) : null}
        </dl>
        {shortfall !== null ? (
          <Alert tone="warning" className="mt-4">
            Your wallet is {formatMoney(shortfall)} short.{" "}
            <Button
              variant="link"
              onClick={() => {
                setDeposit(true);
              }}
            >
              Add money
            </Button>
          </Alert>
        ) : err?.code === "AMOUNT_CHANGED" ? (
          <Alert tone="info" className="mt-4">
            The amount changed since this page loaded. Check the new amount and fund again.
          </Alert>
        ) : err ? (
          <Alert tone="danger" className="mt-4">
            {err.message}
          </Alert>
        ) : null}
      </Dialog>
      <DepositDialog open={deposit} onOpenChange={setDeposit} prefill={shortfall ?? undefined} />
    </>
  );
}

// --------------------------------------------------------------------------- submit

export function SubmitButton({
  projectId,
  milestone,
}: {
  projectId: string;
  milestone: MilestoneMoney;
}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [components, setComponents] = useState("");
  const [touched, setTouched] = useState(false);
  const submit = useSubmitMilestone(projectId);
  const err = errorOf(submit.error);
  const empty = text.trim().length === 0;
  return (
    <>
      <Button
        onClick={() => {
          setOpen(true);
        }}
      >
        Submit milestone
      </Button>
      <Dialog
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          if (!o) submit.reset();
        }}
        title={`Submit “${milestone.name}”`}
        description="The client reviews it. Without a review it is approved automatically after 7 days."
        footer={
          <Button type="submit" form="submit-milestone" loading={submit.isPending}>
            Submit milestone
          </Button>
        }
      >
        <form
          id="submit-milestone"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (empty) return;
            submit.mutate(
              {
                milestoneId: milestone.milestone_id,
                body: {
                  description: text.trim(),
                  evidence_ids: [],
                  ...(components.trim() ? { third_party_components: components.trim() } : {}),
                },
              },
              {
                onSuccess: () => {
                  toast({ tone: "success", title: "Milestone submitted" });
                  setOpen(false);
                  setText("");
                  setTouched(false);
                },
              },
            );
          }}
        >
          <FormField
            label="What was delivered"
            hint="Say what the client can check: screens, endpoints, links to the work."
            error={
              touched && empty
                ? "Describe what was delivered."
                : (err?.fields.description ?? undefined)
            }
            required
          >
            <Textarea
              value={text}
              maxLength={4000}
              counter
              onChange={(e) => {
                setText(e.target.value);
              }}
            />
          </FormField>
          <FormField
            label="Third-party components and licences"
            hint="Needed with the last milestone. Write “None” if there are none."
            className="mt-4"
            error={err?.fields.third_party_components}
          >
            <Textarea
              rows={3}
              value={components}
              maxLength={2000}
              onChange={(e) => {
                setComponents(e.target.value);
              }}
            />
          </FormField>
          {err && !err.fields.description && !err.fields.third_party_components ? (
            <Alert tone="danger" className="mt-3">
              {err.message}
            </Alert>
          ) : null}
        </form>
      </Dialog>
    </>
  );
}

// --------------------------------------------------------------------------- review

const REASONS = [
  { value: "MISUNDERSTOOD_REQUIREMENTS", label: "The requirements were misunderstood" },
  { value: "BUGS", label: "It has bugs" },
  { value: "INCOMPLETE", label: "It isn’t complete" },
  { value: "DESIGN_QUALITY", label: "The design quality isn’t there yet" },
  { value: "OTHER", label: "Something else" },
] as const;
type Reason = (typeof REASONS)[number]["value"];

export function ReviewPanel({
  projectId,
  milestone,
}: {
  projectId: string;
  milestone: MilestoneMoney;
}) {
  const submission = milestone.submission;
  const [rating, setRating] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const [ratingError, setRatingError] = useState<string>();
  const approve = useApprove(projectId);
  const intent = useIntentKey();
  const err = errorOf(approve.error);
  if (!submission) return null;
  return (
    <section
      aria-label={`Review “${milestone.name}”`}
      className="space-y-4 rounded-lg border border-border bg-surface-2 p-4"
    >
      <p className="text-body-sm text-text">
        Round {submission.round} was submitted{" "}
        <span data-volatile>{formatDateTime(submission.submitted_at)}</span>. Approving pays the
        team from the escrow; how much depends on the rating, the revisions and the timing.
      </p>
      <RevisionCount milestone={milestone} projectId={projectId} />
      <RatingStars
        legend="How was the work?"
        value={rating}
        onChange={(v) => {
          setRating(v);
          setRatingError(undefined);
        }}
        error={ratingError}
      />
      <FormField label="A note for the team (optional)">
        <Textarea
          value={note}
          maxLength={2000}
          onChange={(e) => {
            setNote(e.target.value);
          }}
        />
      </FormField>
      {err ? <Alert tone="danger">{err.message}</Alert> : null}
      <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        <Button
          loading={approve.isPending}
          onClick={() => {
            if (rating === null) {
              setRatingError("Choose a rating from 1 to 5 stars.");
              return;
            }
            approve.mutate(
              {
                submissionId: submission.id,
                body: { rating, ...(note.trim() ? { comment: note.trim() } : {}) },
                key: intent.key(),
              },
              {
                onSuccess: (r) => {
                  intent.reset();
                  toast(
                    r.held
                      ? {
                          tone: "info",
                          title: "Approved",
                          description: "The payment is on hold until the split dispute is decided.",
                        }
                      : { tone: "success", title: "Payment released" },
                  );
                },
              },
            );
          }}
        >
          Approve and release payment
        </Button>
        {milestone.can_request_changes ? (
          <ChangesButton
            projectId={projectId}
            submissionId={submission.id}
            milestoneId={milestone.milestone_id}
          />
        ) : null}
        {milestone.can_open_dispute ? (
          <DisputeButton projectId={projectId} milestone={milestone} />
        ) : null}
      </div>
    </section>
  );
}

/** "2 of 3 revisions used", and what is left to do at the limit (§25.5.3). */
export function RevisionCount({
  milestone,
  projectId,
}: {
  milestone: MilestoneMoney;
  projectId: string;
}) {
  const { revision_count: used, revisions_included: included } = milestone;
  if (used < included) {
    return (
      <p className="text-body-sm text-text-muted">
        {used} of {included} included revisions used.
      </p>
    );
  }
  return (
    <Alert tone="info" title="No included revisions are left">
      You can approve the work, open a dispute if it fails an agreed criterion, or{" "}
      <Link
        to={`/w/${projectId}/plan-changes`}
        className="font-medium text-primary underline-offset-2 hover:underline"
      >
        propose a plan change
      </Link>{" "}
      for new work.
    </Alert>
  );
}

function ChangesButton({
  projectId,
  submissionId,
  milestoneId,
}: {
  projectId: string;
  submissionId: string;
  milestoneId: string;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState<Reason | "">("");
  const [comment, setComment] = useState("");
  const [unmet, setUnmet] = useState<Unmet>({});
  const [touched, setTouched] = useState(false);
  const agreement = useAgreement(projectId, null, open);
  const criteria =
    agreement.data?.terms.milestones.find((m) => m.id === milestoneId)?.acceptance_criteria ?? [];
  const changes = useRequestChanges(projectId);
  const err = errorOf(changes.error);
  const missing = touched && (!reason || !comment.trim());
  return (
    <>
      <Button
        variant="outline"
        onClick={() => {
          setOpen(true);
        }}
      >
        Request changes
      </Button>
      <Dialog
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          if (!o) changes.reset();
        }}
        title="Request changes"
        description="The countdown stops and the team works on another round. This counts as a revision."
        footer={
          <Button type="submit" form="request-changes" loading={changes.isPending}>
            Request changes
          </Button>
        }
      >
        <form
          id="request-changes"
          noValidate
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (!reason || !comment.trim() || !unmetOk(unmet)) return;
            changes.mutate(
              {
                submissionId,
                body: { reason, comment: comment.trim(), unmet_criteria: unmetBody(unmet) },
              },
              {
                onSuccess: () => {
                  toast({ tone: "success", title: "Changes requested" });
                  setOpen(false);
                },
              },
            );
          }}
        >
          <RadioGroup
            legend="Why"
            options={REASONS.map((r) => ({ value: r.value, label: r.label }))}
            value={reason}
            onValueChange={(v) => {
              setReason(v as Reason);
            }}
          />
          {agreement.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : agreement.isError ? (
            <Alert tone="danger" title="The agreed criteria didn’t load">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void agreement.refetch()}
              >
                Try again
              </Button>
            </Alert>
          ) : (
            <CriteriaPicker
              criteria={criteria}
              value={unmet}
              onChange={setUnmet}
              touched={touched}
            />
          )}
          <FormField
            label="What should change"
            error={
              missing && !comment.trim()
                ? "Say what should change."
                : (err?.fields.comment ?? undefined)
            }
            required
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
          {missing && !reason ? (
            <p role="alert" className="text-caption font-medium text-danger">
              Choose a reason.
            </p>
          ) : null}
          {err && !err.fields.comment ? <Alert tone="danger">{err.message}</Alert> : null}
        </form>
      </Dialog>
    </>
  );
}

function DisputeButton({ projectId, milestone }: { projectId: string; milestone: MilestoneMoney }) {
  const [open, setOpen] = useState(false);
  const [claim, setClaim] = useState("");
  const [outcome, setOutcome] = useState("");
  const [touched, setTouched] = useState(false);
  const dispute = useOpenDispute(projectId);
  const err = errorOf(dispute.error);
  const claimError =
    claim.trim().length < 20 ? "At least 20 characters, so an admin can understand it." : undefined;
  const outcomeError = outcome.trim() ? undefined : "Say what you would like to happen.";
  return (
    <>
      <Button
        variant="destructive"
        onClick={() => {
          setOpen(true);
        }}
      >
        Open dispute
      </Button>
      <Dialog
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          if (!o) dispute.reset();
        }}
        title="Open a dispute"
        description="The escrow is frozen and the milestone stops counting down until an admin decides. Use this when talking it through with the team hasn’t worked."
        footer={
          <Button
            variant="destructive"
            type="submit"
            form="open-dispute"
            loading={dispute.isPending}
          >
            Open dispute
          </Button>
        }
      >
        <form
          id="open-dispute"
          noValidate
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (claimError || outcomeError) return;
            dispute.mutate(
              {
                category: "MILESTONE_QUALITY",
                milestone_id: milestone.milestone_id,
                claim: claim.trim(),
                requested_outcome: outcome.trim(),
              },
              {
                onSuccess: () => {
                  toast({ tone: "success", title: "Dispute opened; the escrow is frozen" });
                  setOpen(false);
                },
              },
            );
          }}
        >
          <FormField label="What is wrong" error={touched ? claimError : undefined} required>
            <Textarea
              value={claim}
              maxLength={4000}
              counter
              onChange={(e) => {
                setClaim(e.target.value);
              }}
            />
          </FormField>
          <FormField
            label="What you would like to happen"
            error={touched ? outcomeError : undefined}
            required
          >
            <Textarea
              value={outcome}
              maxLength={1000}
              onChange={(e) => {
                setOutcome(e.target.value);
              }}
            />
          </FormField>
          {err ? <Alert tone="danger">{err.message}</Alert> : null}
        </form>
      </Dialog>
    </>
  );
}

// --------------------------------------------------------------------------- rounds

const CHANGE_WORDS = Object.fromEntries(REASONS.map((r) => [r.value, r.label]));

function Round({ s, criteria }: { s: Submission; criteria: AgreementItem[] }) {
  return (
    <li className="space-y-1 py-3 first:pt-0 last:pb-0">
      <p className="flex flex-wrap items-center gap-2 text-body-sm">
        <span className="font-medium text-text">Round {s.round}</span>
        <span className="text-text-muted">{submissionLabel(s.decision)}</span>
        {s.rating ? <RatingStars value={s.rating} readOnly /> : null}
        <span className="text-text-muted" data-volatile>
          {formatDateTime(s.submitted_at)}
        </span>
      </p>
      <p className="whitespace-pre-line text-body-sm text-text">{s.description}</p>
      {s.reason ? (
        <p className="text-body-sm text-text-muted">
          Changes asked for: {CHANGE_WORDS[s.reason] ?? s.reason}. {s.comment}
        </p>
      ) : s.comment ? (
        <p className="text-body-sm text-text-muted">“{s.comment}”</p>
      ) : null}
      {s.unmet_criteria.length > 0 ? (
        <ul className="list-disc space-y-1 pl-5 text-body-sm text-text">
          {s.unmet_criteria.map((u) => (
            <li key={u.criterion_id}>
              <span className="text-text-muted">
                {criteria.find((c) => c.id === u.criterion_id)?.text ?? "An agreed criterion"}:
              </span>{" "}
              {u.explanation}
            </li>
          ))}
        </ul>
      ) : null}
      {s.third_party_components ? (
        <p className="whitespace-pre-line text-body-sm text-text-muted">
          Third-party components: {s.third_party_components}
        </p>
      ) : null}
    </li>
  );
}

export function Rounds({ projectId, milestoneId }: { projectId: string; milestoneId: string }) {
  const rounds = useSubmissions(projectId, milestoneId);
  const named = rounds.data?.some((s) => s.unmet_criteria.length > 0) ?? false;
  const agreement = useAgreement(projectId, null, named);
  const criteria =
    agreement.data?.terms.milestones.find((m) => m.id === milestoneId)?.acceptance_criteria ?? [];
  if (rounds.isPending) return <Skeleton className="h-16 w-full" aria-busy="true" />;
  if (rounds.isError) return <Alert tone="danger">The rounds didn’t load. Try again later.</Alert>;
  if (rounds.data.length === 0)
    return <p className="text-body-sm text-text-muted">Not submitted yet.</p>;
  return (
    <ul className="divide-y divide-border">
      {rounds.data.map((s) => (
        <Round key={s.id} s={s} criteria={criteria} />
      ))}
    </ul>
  );
}
