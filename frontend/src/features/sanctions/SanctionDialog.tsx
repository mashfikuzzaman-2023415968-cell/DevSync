/** Issue one sanction: the fields, what is still missing, and an authenticator code (§25.10). */
import { useState, type ReactNode } from "react";
import { ApiError } from "@/api/client";
import type { SanctionBody, SanctionKind } from "@/api/types";
import { StepUpField, useStepUp } from "@/components/StepUp";
import { Button } from "@/components/ui/Button";
import { Alert } from "@/components/ui/Feedback";
import { Field, FormField } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { Select } from "@/components/ui/Select";
import {
  MAX_DAYS,
  newSanction,
  SanctionFields,
  sanctionTodo,
  toSanction,
  type SanctionDraft,
} from "./SanctionFields";

export function SanctionDialog({
  trigger,
  title,
  description,
  actionLabel,
  kinds,
  sections,
  maxDays = MAX_DAYS,
  people,
  confirmText,
  onSubmit,
}: {
  trigger: ReactNode;
  title: string;
  description: string;
  actionLabel: string;
  kinds: [SanctionKind, ...SanctionKind[]];
  sections: { id: string; heading: string }[];
  maxDays?: number;
  /** Whom it is for, when the screen is about more than one person. */
  people?: { user_id: string; name: string }[];
  /** Type this phrase to enable the action. */
  confirmText?: string;
  onSubmit: (body: SanctionBody, userId: string) => Promise<unknown>;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<SanctionDraft>(() => newSanction(kinds[0]));
  const [who, setWho] = useState("");
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const step = useStepUp();
  const missing = [...(people && !who ? ["the person"] : []), ...sanctionTodo(draft, maxDays)];
  const ok =
    missing.length === 0 &&
    (!confirmText || typed.trim() === confirmText) &&
    (!step.needed || /^\d{6}$/.test(step.code));
  const submit = () => {
    setBusy(true);
    setError(null);
    (step.needed ? step.confirm() : step.run(() => onSubmit(toSanction(draft), who)))
      .then((went) => {
        if (went) setOpen(false);
      })
      .catch((e: unknown) => {
        // A refused code is shown by the step-up field itself.
        if (step.needed && e instanceof ApiError && e.status === 401) return;
        const field = e instanceof ApiError ? Object.values(e.fields)[0] : undefined;
        setError(field ?? (e instanceof ApiError ? e.message : "That didn’t work. Try again."));
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) {
          setDraft(newSanction(kinds[0]));
          setWho("");
          setTyped("");
          setError(null);
          step.reset();
        }
      }}
      trigger={trigger}
      title={title}
      description={description}
      size="lg"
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
          <Button variant="destructive" disabled={!ok} loading={busy} onClick={submit}>
            {step.needed ? "Confirm and continue" : actionLabel}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-5">
        {people ? (
          <FormField label="Person" required>
            {(a11y) => (
              <Select
                {...a11y}
                value={who || undefined}
                onChange={setWho}
                placeholder="Choose a person"
                options={people.map((p) => ({ value: p.user_id, label: p.name }))}
              />
            )}
          </FormField>
        ) : null}
        <SanctionFields
          draft={draft}
          kinds={kinds}
          sections={sections}
          maxDays={maxDays}
          onChange={(next) => {
            setDraft(next);
            setError(null);
          }}
        />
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
        {missing.length ? (
          <p className="text-body-sm text-text-muted">Still needed: {missing.join(", ")}.</p>
        ) : null}
        {error ? (
          <Alert tone="danger" title="Not issued">
            {error}
          </Alert>
        ) : null}
        <StepUpField stepUp={step} />
      </div>
    </Dialog>
  );
}
