/** An open scored session (D326, D331): full screen, the server's clock, the code saved every 30
 * seconds, leaves reported, outside paste blocked, and one final submission. The server decides
 * everything that matters; this window reports and shows. */
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { MonitorX, TriangleAlert } from "lucide-react";
import { ApiError } from "@/api/client";
import type { CodingSessionContent, CodingSessionPulse } from "@/api/types";
import { restrictInput } from "@/components/code-editor/restrict";
import { Button } from "@/components/ui/Button";
import { CountdownTimer } from "@/components/ui/CountdownTimer";
import { Alert } from "@/components/ui/Feedback";
import { ConfirmDialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { enterFullscreen, fullscreenSupported } from "@/features/assessment/AssessmentRunner";
import { useFocusGuard } from "@/features/assessment/useFocusGuard";
import { messageFor } from "@/features/auth/errors";
import { languageName, SESSION } from "./labels";
import {
  beat,
  forgetToken,
  reportLeave,
  runInSession,
  saveSession,
  submitSession,
} from "./sessionApi";
import { Workbench } from "./Workbench";

export const AUTOSAVE_MS = 30_000;
const HEARTBEAT_MS = 15_000;
const AGE_TICK_MS = 5000;
const MOVED = new Set(["ATTEMPT_MOVED", "ATTEMPT_TOKEN_INVALID", "ATTEMPT_TOKEN_REQUIRED"]);
const ENDED = new Set(["ATTEMPT_CLOSED", "DEADLINE_PASSED"]);
const ANNOUNCE_AT = [600, 300, 60] as const;

type Save = { state: "saved" | "saving" | "lost"; at: number };

function SaveState({ save }: { save: Save }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => {
      setNow(Date.now());
    }, AGE_TICK_MS);
    return () => {
      window.clearInterval(timer);
    };
  }, []);
  const age = Math.max(0, Math.round((now - save.at) / 1000));
  return (
    <span className="text-body-sm text-text-muted" data-volatile="">
      {save.state === "saving"
        ? "Saving…"
        : save.state === "lost"
          ? "Not saved: reconnecting"
          : `Saved ${String(age)} s ago`}
    </span>
  );
}

/** The warning takes the focus, so nobody keeps typing behind it. */
const focusOnce = (button: HTMLButtonElement | null) => {
  button?.focus();
};

export function leaveFullscreen() {
  if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
}

export function SessionRunner({
  id,
  content,
  onEnded,
  onClose,
}: {
  id: string;
  content: CodingSessionContent;
  /** The session is over (submitted, ended or out of time): show how it went. */
  onEnded: () => void;
  onClose: () => void;
}) {
  const [moved, setMoved] = useState(false);
  const [over, setOver] = useState(false);
  const [warning, setWarning] = useState<string | null>(null);
  const [leaves, setLeaves] = useState(content.focus_leaves);
  const [offset, setOffset] = useState(() => Date.parse(content.server_now) - Date.now());
  const [save, setSave] = useState<Save>(() => ({ state: "saved", at: Date.now() }));
  const [canFullscreen, setCanFullscreen] = useState(fullscreenSupported);
  const code = useRef(content.source);
  const stored = useRef(content.source);
  const counts = useRef({ paste_blocked: 0, large_inserts: 0 });
  const reported = useRef({ paste_blocked: 0, large_inserts: 0 });
  const done = useRef(false);
  const deadline = useMemo(() => new Date(content.deadline_at), [content.deadline_at]);
  const open = !moved && !over;

  const end = useCallback(() => {
    done.current = true;
    setOver(true);
    forgetToken(id);
    leaveFullscreen();
    onEnded();
  }, [id, onEnded]);

  /** True when the error means this window is done. */
  const handle = useCallback(
    (error: unknown): boolean => {
      if (!(error instanceof ApiError)) return false;
      if (MOVED.has(error.code)) {
        done.current = true;
        setMoved(true);
        forgetToken(id);
        leaveFullscreen();
        return true;
      }
      if (ENDED.has(error.code)) {
        end();
        return true;
      }
      return false;
    },
    [end, id],
  );

  const saveNow = useCallback(
    async (keepalive = false) => {
      const source = code.current;
      const now = { ...counts.current };
      if (done.current) return;
      if (
        source === stored.current &&
        now.paste_blocked === reported.current.paste_blocked &&
        now.large_inserts === reported.current.large_inserts
      )
        return;
      setSave((s) => ({ ...s, state: "saving" }));
      try {
        await saveSession(id, { source, ...now }, keepalive);
        stored.current = source;
        reported.current = now;
        setSave({ state: "saved", at: Date.now() });
      } catch (error) {
        if (!handle(error)) setSave((s) => ({ ...s, state: "lost" }));
      }
    },
    [handle, id],
  );

  useEffect(() => {
    if (!open) return undefined;
    const saving = window.setInterval(() => void saveNow(), AUTOSAVE_MS);
    const beating = window.setInterval(() => {
      beat(id)
        .then((p) => {
          setOffset(Date.parse(p.server_now) - Date.now());
          setSave((s) =>
            s.state === "lost" && code.current === stored.current ? { ...s, state: "saved" } : s,
          );
        })
        .catch((error: unknown) => {
          if (!handle(error)) setSave((s) => ({ ...s, state: "lost" }));
        });
    }, HEARTBEAT_MS);
    return () => {
      window.clearInterval(saving);
      window.clearInterval(beating);
    };
  }, [handle, id, open, saveNow]);

  // Hiding, reloading or leaving the page keeps what was typed since the last save.
  useEffect(() => {
    const flush = () => {
      void saveNow(true);
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") flush();
    };
    window.addEventListener("pagehide", flush);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("pagehide", flush);
      document.removeEventListener("visibilitychange", onVisibility);
      flush();
    };
  }, [saveNow]);

  const onPulse = useCallback(
    (p: CodingSessionPulse) => {
      setLeaves(p.focus_leaves);
      if (p.status === "ENDED") end();
      else if (p.status === "WARNING")
        setWarning(p.focus_leaves === 1 ? SESSION.FIRST_LEAVE : SESSION.SECOND_LEAVE);
    },
    [end],
  );
  useFocusGuard({
    attemptId: id,
    send: reportLeave,
    enabled: open,
    serverLeaves: content.focus_leaves,
    debounceMs: 3000,
    fullscreenSupported: canFullscreen,
    onResult: onPulse,
    onError: handle,
  });

  const rules = useMemo(
    () => [
      restrictInput({
        onBlocked: () => {
          counts.current.paste_blocked += 1;
          toast({ tone: "warning", title: "Paste blocked", description: SESSION.PASTE_BLOCKED });
        },
        onLargeInsert: () => {
          counts.current.large_inserts += 1;
        },
      }),
    ],
    [],
  );

  const submit = async () => {
    try {
      await submitSession(id, content.challenge_id, code.current);
      end();
    } catch (error) {
      if (!handle(error))
        toast({ tone: "danger", title: "Not submitted", description: messageFor(error) });
    }
  };

  return (
    <DialogPrimitive.Root open modal>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Content
          aria-describedby={undefined}
          onEscapeKeyDown={(e) => {
            e.preventDefault();
          }}
          onInteractOutside={(e) => {
            e.preventDefault();
          }}
          className="fixed inset-0 z-50 flex h-dvh flex-col overflow-hidden bg-bg print:hidden"
          data-testid="coding-session"
        >
          <header className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-border bg-surface px-5 py-3">
            <div className="min-w-0 flex-1">
              <DialogPrimitive.Title className="truncate text-body font-semibold text-text">
                {content.title}
              </DialogPrimitive.Title>
              <p className="text-body-sm text-text-muted">{languageName(content.language_id)}</p>
            </div>
            {open ? (
              <>
                <SaveState save={save} />
                <span className="text-body-sm text-text-muted tabular">
                  Leaves: {leaves} of {content.leave_limit}
                </span>
                <CountdownTimer
                  deadline={deadline}
                  offsetMs={offset}
                  warnAt={300}
                  dangerAt={60}
                  announceAt={ANNOUNCE_AT}
                  onExpire={() => {
                    // Inside the server's five seconds of grace, then it takes the last save.
                    void saveNow().finally(end);
                  }}
                />
                <ConfirmDialog
                  destructive={false}
                  trigger={<Button>Submit</Button>}
                  title="Submit your solution?"
                  description={`You can submit once. Your code runs against ${String(content.tests_total)} tests, including hidden ones.`}
                  confirmLabel="Submit solution"
                  onConfirm={submit}
                />
              </>
            ) : null}
          </header>

          <main className="flex min-h-0 flex-1 flex-col p-4">
            {moved ? (
              <div className="m-auto flex max-w-md flex-col items-center gap-3 text-center">
                <MonitorX className="size-10 text-text-muted" aria-hidden="true" />
                <h2 className="text-h3 font-semibold text-text">{SESSION.OTHER_WINDOW}</h2>
                <p className="text-body text-text-muted">
                  This window has stopped. The timer keeps running there.
                </p>
                <Button variant="outline" onClick={onClose}>
                  Close
                </Button>
              </div>
            ) : (
              <>
                {save.state === "lost" ? (
                  <Alert tone="warning" title="Reconnecting…" className="mb-4">
                    Your code stays in the editor and is saved as soon as the connection is back.
                  </Alert>
                ) : null}
                <Workbench
                  task={{
                    title: content.title,
                    languageId: content.language_id,
                    statement: content.statement_md,
                    starter: content.starter_code,
                    timeMs: content.time_limit_ms,
                    memoryKb: content.memory_limit_kb,
                    samples: content.samples,
                  }}
                  initial={content.source}
                  onSource={(source) => {
                    code.current = source;
                  }}
                  extensions={rules}
                  onStatementCopy={() => {
                    toast({
                      tone: "warning",
                      title: "Copying the task is turned off in scored sessions",
                    });
                  }}
                  start={async (body) => {
                    try {
                      const queued = await runInSession(id, content.challenge_id, body);
                      stored.current = body.source; // a run saves the code too
                      setSave({ state: "saved", at: Date.now() });
                      return queued;
                    } catch (error) {
                      handle(error);
                      throw error;
                    }
                  }}
                />
              </>
            )}
          </main>

          {warning && open ? (
            <div
              role="alertdialog"
              aria-modal="true"
              aria-labelledby="leave-title"
              aria-describedby="leave-text"
              className="fixed inset-0 z-50 flex items-center justify-center bg-[rgb(2_6_23/0.55)] p-4"
            >
              <div className="w-full max-w-md rounded-xl border border-border bg-surface p-6 shadow-lg">
                <h2
                  id="leave-title"
                  className="flex items-center gap-2 text-h4 font-semibold text-text"
                >
                  <TriangleAlert className="size-5 text-warning" aria-hidden="true" />
                  Stay in the session
                </h2>
                <p id="leave-text" className="mt-2 text-body text-text-muted">
                  {warning}
                </p>
                <Button
                  ref={focusOnce}
                  className="mt-5 w-full"
                  onClick={() => {
                    if (!canFullscreen) {
                      setWarning(null);
                      return;
                    }
                    void enterFullscreen().then((ok) => {
                      if (ok) setWarning(null);
                      else setCanFullscreen(false);
                    });
                  }}
                >
                  {canFullscreen ? "Return to full screen" : "Continue without full screen"}
                </Button>
              </div>
            </div>
          ) : null}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
