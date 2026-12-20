/**
 * A confirm dialog for an admin action that needs an authenticator code but no reason
 * (recalculate, verify a run): the action is sent; if the server asks for a step-up, the code
 * field appears and the action is retried once (`useStepUp`). The server's refusal shows inline.
 */
import { useState, type ReactNode } from "react";
import { ApiError } from "@/api/client";
import { StepUpField, useStepUp } from "@/components/StepUp";
import { Button } from "@/components/ui/Button";
import { Alert } from "@/components/ui/Feedback";
import { Dialog } from "@/components/ui/Overlay";

export function StepUpAction({
  trigger,
  title,
  description,
  actionLabel,
  onConfirm,
}: {
  trigger: ReactNode;
  title: string;
  description: string;
  actionLabel: string;
  onConfirm: () => Promise<unknown>;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const step = useStepUp();
  const go = () => {
    setBusy(true);
    setError(null);
    (step.needed ? step.confirm() : step.run(onConfirm))
      .then((went) => {
        if (went) setOpen(false);
      })
      .catch((e: unknown) => {
        if (step.needed && e instanceof ApiError && e.status === 401) return;
        setError(e instanceof ApiError ? e.message : "That didn’t work. Try again.");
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
          <Button loading={busy} disabled={step.needed && !/^\d{6}$/.test(step.code)} onClick={go}>
            {step.needed ? "Confirm and continue" : actionLabel}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        {error ? (
          <Alert tone="danger" title="Not done">
            {error}
          </Alert>
        ) : null}
        <StepUpField stepUp={step} />
      </div>
    </Dialog>
  );
}
