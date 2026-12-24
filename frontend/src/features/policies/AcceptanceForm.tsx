/** Accepting the current policies after sign-in (§25.4.3): used by the acceptance screen and by
 * the sheet that opens when an action needs it. */
import { useState } from "react";
import { ApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState } from "@/components/ui/Feedback";
import { useMe } from "@/features/auth/api";
import { messageFor } from "@/features/auth/errors";
import { AcceptanceBoxes, allTicked, NO_BOXES, versionsOf } from "./AcceptanceBoxes";
import { POLICIES, useAcceptPolicies, usePolicies, usePolicyStatus } from "./api";

export function AcceptanceForm({ onAccepted }: { onAccepted: () => void }) {
  const me = useMe();
  const list = usePolicies();
  const status = usePolicyStatus();
  const accept = useAcceptPolicies();
  const [boxes, setBoxes] = useState(NO_BOXES);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  if (!me.data || list.isPending || status.isPending)
    return (
      <div role="status" aria-label="Loading the policies" className="space-y-4">
        <Skeleton className="h-36" />
        <Skeleton className="h-24" />
      </div>
    );
  const failed = list.error ?? status.error;
  if (failed || !list.data || !status.data)
    return (
      <ErrorState
        requestId={failed instanceof ApiError ? failed.requestId : null}
        onRetry={() => {
          void list.refetch();
          void status.refetch();
        }}
      />
    );
  const changed = status.data.required.filter((d) => d.version > 1 && d.summary_of_changes);
  const versions = versionsOf(list.data);
  return (
    <form
      noValidate
      className="space-y-6"
      onSubmit={(e) => {
        e.preventDefault();
        if (!allTicked(boxes)) {
          setMissing(true);
          return;
        }
        setError(null);
        accept.mutate(versions, {
          onSuccess: onAccepted,
          onError: (err) => {
            setBoxes(NO_BOXES);
            setError(messageFor(err));
          },
        });
      }}
    >
      {error ? <Alert tone="danger">{error}</Alert> : null}
      {changed.length ? (
        <div className="space-y-2">
          <h2 className="text-body font-semibold text-text">What changed</h2>
          <ul className="space-y-1.5 text-body-sm text-text-muted">
            {changed.map((d) => (
              <li key={d.kind}>
                <span className="font-medium text-text">
                  {POLICIES[d.kind].name}, version {d.version}:
                </span>{" "}
                {d.summary_of_changes}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <AcceptanceBoxes
        list={list.data}
        role={me.data.role}
        boxes={boxes}
        onChange={(b) => {
          setBoxes(b);
          setMissing(false);
        }}
        error={missing ? "Open the policy and tick both boxes to continue." : undefined}
      />
      <div className="sticky bottom-0 -mx-1 bg-inherit px-1 pb-[env(safe-area-inset-bottom)] pt-2">
        <Button type="submit" full loading={accept.isPending}>
          Accept and continue
        </Button>
      </div>
    </form>
  );
}
