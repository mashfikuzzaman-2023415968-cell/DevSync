/**
 * Settlement offers (§25.6.3 stage 1, D381): one side proposes a result the case allows, sees what
 * it would do, and sends it; the other accepts, declines or lets it lapse. Accepting settles the
 * case: there is nothing left to appeal. One offer waits at a time.
 */
import { useState } from "react";
import { ApiError } from "@/api/client";
import type {
  CaseOffer,
  CaseProcess,
  DisputePreview,
  DisputeView,
  OutcomeFacts,
} from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Badge, Card, CardHeader } from "@/components/ui/Display";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { ConfirmDialog, Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { useAgreement } from "@/features/agreement/api";
import { useIntentKey } from "@/features/payments/api";
import { formatDate, formatDateTime, formatDays, formatMoney } from "@/lib/format";
import { textLength } from "@/lib/text";
import { previewOffer, useCaseStep } from "./api";
import { offerLabel, resultLabel } from "./labels";
import {
  OutcomeFields,
  PreviewTable,
  newDraft,
  toOutcome,
  type OutcomeCase,
  type OutcomeDraft,
} from "./OutcomeFields";

/** A result in words: what it is, then its numbers. */
export function FactsList({ facts }: { facts: OutcomeFacts }) {
  const lines = [
    facts.release_bp !== null && facts.release_bp !== undefined
      ? `${String(facts.release_bp / 100)} % released to the team.`
      : null,
    facts.released_paisa ? `${formatMoney(facts.released_paisa)} to the team.` : null,
    facts.refund_paisa ? `${formatMoney(facts.refund_paisa)} back to the client.` : null,
    facts.your_amount_paisa ? `Your part: ${formatMoney(facts.your_amount_paisa)}.` : null,
    facts.extra_days ? `${formatDays(facts.extra_days)} more.` : null,
    facts.due_date ? `Pay by ${formatDate(facts.due_date)}.` : null,
    facts.shares?.length
      ? `Split: ${facts.shares.map((s) => `${s.name} ${String(s.share_bp / 100)} %`).join(", ")}.`
      : null,
    ...(facts.unmet_criteria ?? []).map((u) => `To revise: ${u.explanation}`),
  ].filter((l): l is string => l !== null);
  if (lines.length === 0) return null;
  return (
    <ul className="tabular mt-1 flex flex-col gap-0.5 text-body-sm text-text-muted">
      {lines.map((l) => (
        <li key={l}>{l}</li>
      ))}
    </ul>
  );
}

const DONE = {
  accept: "Offer accepted; the dispute is settled",
  decline: "Offer declined",
  withdraw: "Offer withdrawn",
} as const;

function Offer({ offer, caseId, open }: { offer: CaseOffer; caseId: string; open: boolean }) {
  const step = useCaseStep(caseId);
  const intent = useIntentKey();
  const send = (verb: keyof typeof DONE) =>
    step.mutateAsync({ path: `/offers/${offer.id}/${verb}`, key: intent.key() }).then(
      () => {
        intent.reset();
        toast({ tone: "success", title: DONE[verb] });
      },
      () => undefined, // shown below
    );
  return (
    <li className="px-5 py-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-text">{resultLabel(offer.outcome.kind)}</p>
        <Badge
          tone={
            offer.status === "OPEN"
              ? "warning"
              : offer.status === "ACCEPTED"
                ? "success"
                : "neutral"
          }
        >
          {offerLabel(offer.status)}
        </Badge>
      </div>
      <p className="text-caption text-text-muted" data-volatile>
        Offered by {offer.mine ? "you" : offer.offered_by} on {formatDateTime(offer.created_at)}
      </p>
      <FactsList facts={offer.outcome} />
      {offer.message ? (
        <p className="mt-2 whitespace-pre-line text-body-sm text-text [overflow-wrap:anywhere]">
          {offer.message}
        </p>
      ) : null}
      {step.error ? (
        <Alert tone="danger" className="mt-3">
          {step.error instanceof ApiError ? step.error.message : "That didn’t work. Try again."}
        </Alert>
      ) : null}
      {open && offer.status === "OPEN" ? (
        <div className="mt-3 flex flex-col gap-2 sm:flex-row">
          {offer.mine ? (
            <Button
              variant="outline"
              loading={step.isPending}
              onClick={() => void send("withdraw")}
            >
              Withdraw offer
            </Button>
          ) : (
            <>
              <ConfirmDialog
                trigger={<Button>Accept offer</Button>}
                title="Accept this offer?"
                description="It is carried out now and ends the dispute. Neither side can appeal it."
                confirmLabel="Accept offer"
                destructive={false}
                onConfirm={() => send("accept")}
              />
              <Button
                variant="outline"
                loading={step.isPending}
                onClick={() => void send("decline")}
              >
                Decline offer
              </Button>
            </>
          )}
        </div>
      ) : null}
    </li>
  );
}

const AGREED_MIN = 20;

function MakeOffer({ view, process }: { view: DisputeView; process: CaseProcess }) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<OutcomeDraft>(() =>
    newDraft(process.offer_outcomes[0] ?? "NO_ACTION"),
  );
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState<DisputePreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const agreement = useAgreement(view.project_id, null, open);
  const step = useCaseStep(view.id);
  const milestones = agreement.data?.terms.milestones ?? [];
  const c: OutcomeCase = {
    outcomes: process.offer_outcomes,
    amount: null,
    hasMilestone: view.milestone_id !== null,
    splitWithRelease: false,
    members: process.split_members,
    milestones: milestones.map((m) => ({ id: m.id, name: m.name })),
    criteria: milestones.find((m) => m.id === view.milestone_id)?.acceptance_criteria ?? [],
  };
  const outcome = toOutcome(draft, c);
  const wordsNeeded = draft.kind === "NO_ACTION" && textLength(message.trim()) < AGREED_MIN;
  const show = () => {
    if (!outcome) return;
    setBusy(true);
    setError(null);
    previewOffer(view.id, outcome)
      .then(setPreview)
      .catch((e: unknown) => {
        setError(e instanceof ApiError ? e.message : "The preview didn’t load. Try again.");
      })
      .finally(() => {
        setBusy(false);
      });
  };
  const send = () => {
    if (!outcome || !preview) return;
    setError(null);
    step
      .mutateAsync({
        path: `/disputes/${view.id}/offers`,
        body: { outcome, message: message.trim(), preview_hash: preview.preview_hash },
      })
      .then(() => {
        setOpen(false);
        toast({ tone: "success", title: "Offer sent" });
      })
      .catch((e: unknown) => {
        const stale = e instanceof ApiError && e.code === "PREVIEW_STALE";
        if (stale) setPreview(null);
        setError(
          stale
            ? "Something in the project changed. Preview the offer again before sending it."
            : e instanceof ApiError
              ? e.message
              : "That didn’t work. Try again.",
        );
      });
  };
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) {
          setPreview(null);
          setError(null);
        }
      }}
      trigger={<Button>Offer a settlement</Button>}
      title="Offer a settlement"
      description="If the other side accepts, it is carried out and the dispute ends."
      size="lg"
      footer={
        <>
          <Button
            variant="outline"
            disabled={!outcome || wordsNeeded}
            loading={busy}
            onClick={show}
          >
            Preview the effect
          </Button>
          <Button disabled={!preview} loading={step.isPending} onClick={send}>
            Send offer
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-5">
        <OutcomeFields
          legend="What you propose"
          draft={draft}
          c={c}
          onChange={(next) => {
            setDraft(next);
            setPreview(null);
          }}
        />
        <FormField
          label={draft.kind === "NO_ACTION" ? "What you both agree on" : "Message (optional)"}
          hint={draft.kind === "NO_ACTION" ? "Between 20 and 1,000 characters." : undefined}
          required={draft.kind === "NO_ACTION"}
        >
          <Textarea
            value={message}
            maxLength={1000}
            counter
            rows={3}
            onChange={(e) => {
              setMessage(e.target.value);
            }}
          />
        </FormField>
        {preview ? <PreviewTable preview={preview} /> : null}
        {error ? (
          <Alert tone="danger" title="Not sent">
            {error}
          </Alert>
        ) : null}
      </div>
    </Dialog>
  );
}

export function Offers({ view, process }: { view: DisputeView; process: CaseProcess }) {
  if (process.offers.length === 0 && !process.can_offer) return null;
  return (
    <Card>
      <CardHeader
        title="Settlement offers"
        description={
          view.status === "NEGOTIATION"
            ? "A result you both agree on ends the dispute without an admin."
            : "What the two sides offered each other."
        }
        action={process.can_offer ? <MakeOffer view={view} process={process} /> : null}
      />
      {process.offers.length ? (
        <ol className="divide-y divide-border">
          {process.offers.map((o) => (
            <Offer key={o.id} offer={o} caseId={view.id} open={view.status === "NEGOTIATION"} />
          ))}
        </ol>
      ) : (
        <p className="px-5 py-4 text-body-sm text-text-muted">No offers yet.</p>
      )}
    </Card>
  );
}
