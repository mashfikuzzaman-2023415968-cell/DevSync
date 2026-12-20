/**
 * Step-up for sensitive admin actions (spec §14.4, D270): the action is sent first; if the
 * server answers 403 STEP_UP_REQUIRED, the dialog asks for a six-digit authenticator code,
 * confirms it (`POST /auth/step-up`, valid 10 minutes) and retries the original request once,
 * with the same `Idempotency-Key` (the caller's function keeps it). A wrong code shows the
 * server's message; a code already used at sign-in is refused (replay protection), so the
 * message says to wait for the next one.
 */
import { useState } from "react";
import { ApiError, api } from "@/api/client";
import { Alert } from "@/components/ui/Feedback";
import { OtpInput } from "@/components/ui/OtpInput";

export interface StepUp {
  /** The code field is showing: the action waits for a code. */
  needed: boolean;
  code: string;
  setCode: (code: string) => void;
  error: string | null;
  /** Run the action: true when it went through, false when it now waits for a code. */
  run: (action: () => Promise<unknown>) => Promise<boolean>;
  /** Confirm the code, then retry the waiting action once (true when it went through). */
  confirm: () => Promise<boolean>;
  reset: () => void;
}

export function isStepUpRequired(e: unknown): boolean {
  return e instanceof ApiError && e.code === "STEP_UP_REQUIRED";
}

export function useStepUp(): StepUp {
  const [pending, setPending] = useState<(() => Promise<unknown>) | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const reset = () => {
    setPending(null);
    setCode("");
    setError(null);
  };
  return {
    needed: pending !== null,
    code,
    setCode,
    error,
    reset,
    run: async (action: () => Promise<unknown>): Promise<boolean> => {
      try {
        await action();
        return true;
      } catch (e) {
        if (!isStepUpRequired(e)) throw e;
        setPending(() => action);
        setError(null);
        return false;
      }
    },
    confirm: async (): Promise<boolean> => {
      if (!pending) return false;
      try {
        await api<unknown>("/auth/step-up", { method: "POST", body: { code } });
      } catch (e) {
        setCode("");
        setError(
          e instanceof ApiError && e.status === 401
            ? "That code didn’t work. If you just used it to sign in, wait for the next code."
            : e instanceof ApiError
              ? e.message
              : "That didn’t work. Try again.",
        );
        throw e;
      }
      const action = pending;
      reset();
      await action();
      return true;
    },
  };
}

/** The code field shown inside the dialog once the server asks for a step-up. */
export function StepUpField({ stepUp }: { stepUp: StepUp }) {
  if (!stepUp.needed) return null;
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border bg-surface-2 p-4">
      <p className="text-body-sm text-text">
        Confirm with the six-digit code from your authenticator app. It stays confirmed for 10
        minutes.
      </p>
      <OtpInput
        label="Authenticator code"
        value={stepUp.code}
        onChange={stepUp.setCode}
        focusFirst
      />
      {stepUp.error ? (
        <Alert tone="danger" title="Not confirmed">
          {stepUp.error}
        </Alert>
      ) : null}
    </div>
  );
}
