/** The rules of a scored coding session, accepted before the task is shown (D331). The server
 * stores that they were accepted, when, and which version. Full screen is asked for in the same
 * click, as browsers require. */
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/Button";
import { Checkbox } from "@/components/ui/Choice";
import { Alert } from "@/components/ui/Feedback";
import { Dialog } from "@/components/ui/Overlay";
import { enterFullscreen } from "@/features/assessment/AssessmentRunner";
import { messageFor } from "@/features/auth/errors";
import { codingKeys } from "./api";
import { openAttemptPath } from "./openAttempt";
import { RULES_VERSION, startSession } from "./sessionApi";

export const RULES = [
  "You get one task, chosen at random, and a time limit of 15 to 90 minutes. The timer keeps running if you close the window.",
  "You submit once, and that is final. Run your code against the sample tests as often as you need first.",
  "The session runs in full screen. Leaving the tab, the window or full screen counts as leaving. You get two warnings; the third time, the session ends and your last saved code is scored.",
  "Paste from outside the editor is turned off. Copying and pasting your own code inside the editor works.",
  "Your code is saved every 30 seconds, so an admin can review how it was written.",
  "Your code is compared with other developers’ solutions.",
  "We never use your camera or microphone, and never record your screen or keystrokes.",
  "Your score goes on your profile. You can take one scored session per skill every 30 days.",
] as const;

export function CodingConsent({ skillId, skill }: { skillId: string; skill: string }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ text: string; path: string | null } | null>(null);

  const begin = async () => {
    const fullscreen = enterFullscreen();
    setBusy(true);
    setError(null);
    try {
      const id = await startSession(skillId);
      void qc.invalidateQueries({ queryKey: codingKeys.overview });
      void navigate(`/dev/challenges/code/attempt/${id}`);
    } catch (e) {
      setError({ text: messageFor(e), path: openAttemptPath(e) });
      setBusy(false);
      if (await fullscreen) void document.exitFullscreen().catch(() => undefined);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        setAgreed(false);
        setError(null);
      }}
      size="lg"
      trigger={<Button aria-label={`Start the ${skill} coding assessment`}>Start</Button>}
      title="Before you start"
      description={`Scored coding assessment for ${skill}`}
      footer={
        <>
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Not now
          </Button>
          <Button disabled={!agreed} loading={busy} onClick={() => void begin()}>
            Start assessment
          </Button>
        </>
      }
    >
      <ul className="flex list-disc flex-col gap-2 pl-5 text-body text-text">
        {RULES.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      {error ? (
        <Alert tone="danger" title="The assessment didn’t start" className="mt-4">
          <p>{error.text}</p>
          {error.path ? (
            <Button
              variant="link"
              className="min-h-11 px-0"
              onClick={() => {
                void navigate(error.path ?? "");
              }}
            >
              Open the one that’s running
            </Button>
          ) : null}
        </Alert>
      ) : null}
      <div className="mt-5">
        <Checkbox
          label="I understand and agree"
          checked={agreed}
          onCheckedChange={(v) => {
            setAgreed(v === true);
          }}
        />
        <p className="mt-1 text-caption text-text-muted">Rules version {RULES_VERSION}</p>
      </div>
    </Dialog>
  );
}
