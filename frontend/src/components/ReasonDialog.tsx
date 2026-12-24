/**
 * A dialog that asks for a reason before an action (leave, decline, lead change, reject): the
 * text area counts characters, the action stays disabled until the length is right, and the
 * server's message appears inline if it refuses (the dialog stays open).
 *
 * Phase 12 (D287): `stepUp` asks for an authenticator code when the server wants a step-up and
 * retries once (`useStepUp`); `confirmText` adds a type-to-confirm field for serious actions
 * (suspension, cancellation): the action stays disabled until the phrase matches.
 */
import { useState, type ReactNode } from "react";
import { ApiError } from "@/api/client";
import { StepUpField, useStepUp } from "@/components/StepUp";
import { Button } from "@/components/ui/Button";
import { Field, FormField, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { textLength } from "@/lib/text";

export function ReasonDialog({
  trigger,
  title,
  description,
  label,
  actionLabel,
  min = 20,
  max = 500,
  optional = false,
  destructive = false,
  stepUp = false,
  confirmText,
  ready = true,
  children,
  onSubmit,
}: {
  trigger: ReactNode;
  title: string;
  description: ReactNode;
  label: string;
  actionLabel: string;
  min?: number;
  max?: number;
  optional?: boolean;
  destructive?: boolean;
  /** The server may ask for an authenticator code (403 STEP_UP_REQUIRED). */
  stepUp?: boolean;
  /** Type this phrase to enable the action. */
  confirmText?: string;
  /** False while the fields in `children` aren't complete. */
  ready?: boolean;
  /** More fields above the reason (e.g. a sanction checkbox). */
  children?: ReactNode;
  onSubmit: (reason: string) => Promise<unknown>;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const step = useStepUp();
  const length = textLength(reason.trim());
  // An optional reason has only a maximum; a required one has both bounds (like the server).
  const lengthOk = optional ? length <= max : length >= min && length <= max;
  const typedOk = !confirmText || typed.trim() === confirmText;
  const codeOk = !step.needed || /^\d{6}$/.test(step.code);
  const ok = lengthOk && typedOk && codeOk && ready;
  const submit = () => {
    setBusy(true);
    setError(null);
    const done = step.needed
      ? step.confirm()
      : stepUp
        ? step.run(() => onSubmit(reason.trim()))
        : onSubmit(reason.trim()).then(() => true);
    done
      .then((went) => {
        if (went) setOpen(false);
      })
      .catch((e: unknown) => {
        // A refused code is shown by the step-up field itself.
        if (step.needed && e instanceof ApiError && e.status === 401) return;
        setError(e instanceof ApiError ? e.message : "That didn’t work. Try again.");
      })
      .finally(() => {
        setBusy(false);
      });
  };
  const hint = optional
    ? `Optional, up to ${String(max)} characters.`
    : `Between ${String(min)} and ${String(max)} characters.`;
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) {
          setReason("");
          setTyped("");
          setError(null);
          step.reset();
        }
      }}
      trigger={trigger}
      title={title}
      description={description}
      footer={
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Cancel
          </Button>
          <Button
            variant={destructive ? "destructive" : "primary"}
            disabled={!ok}
            loading={busy}
            onClick={submit}
          >
            {step.needed ? "Confirm and continue" : actionLabel}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        {children}
        <FormField label={label} hint={hint} error={error ?? undefined} required={!optional}>
          <Textarea
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
            }}
            maxLength={max}
            counter
            rows={4}
          />
        </FormField>
        {confirmText ? (
          <Field
            label={`Type “${confirmText}” to confirm`}
            value={typed}
            autoComplete="off"
            onChange={(e) => {
              setTyped(e.target.value);
            }}
          />
        ) : null}
        <StepUpField stepUp={step} />
      </div>
    </Dialog>
  );
}
