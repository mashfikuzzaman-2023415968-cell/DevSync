/** The three documents as links that open in a sheet, so a form behind it keeps its answers
 * (§25.4.2). */
import { useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { Skeleton } from "@/components/ui/Display";
import { ErrorState } from "@/components/ui/Feedback";
import { Sheet } from "@/components/ui/Overlay";
import { useMediaQuery } from "@/design/preferences";
import { POLICIES, POLICY_KINDS, usePolicy, type PolicyKind } from "./api";
import { PendingReview, PolicyDocument } from "./PolicyDocument";

function SheetBody({ kind, version }: { kind: PolicyKind; version: number }) {
  const q = usePolicy(kind, version);
  if (q.isPending)
    return (
      <div role="status" aria-label="Loading the policy" className="space-y-3">
        <Skeleton className="h-6" />
        <Skeleton className="h-64" />
      </div>
    );
  if (q.isError)
    return (
      <ErrorState
        requestId={q.error instanceof ApiError ? q.error.requestId : null}
        onRetry={() => void q.refetch()}
      />
    );
  return (
    <div className="space-y-6">
      <PendingReview reviewed={q.data.legal_review === "REVIEWED"} />
      <PolicyDocument sections={q.data.sections} anchor="sheet" />
    </div>
  );
}

export function PolicyLinks({
  versions,
  onOpened,
}: {
  versions: Record<PolicyKind, number>;
  onOpened: (kind: PolicyKind) => void;
}) {
  const [open, setOpen] = useState<PolicyKind | null>(null);
  const [shown, setShown] = useState<PolicyKind>("RIGHTS_POLICY");
  const opener = useRef<HTMLButtonElement | null>(null);
  const phone = !useMediaQuery("(min-width: 768px)");
  return (
    <>
      <ul className="divide-y divide-border rounded-md border border-border bg-surface">
        {POLICY_KINDS.map((kind) => (
          <li key={kind}>
            <button
              type="button"
              className="flex min-h-11 w-full items-center justify-between gap-3 px-4 py-2 text-left text-body-sm font-medium text-primary"
              onClick={(e) => {
                opener.current = e.currentTarget;
                setShown(kind);
                setOpen(kind);
                onOpened(kind);
              }}
            >
              Read the {POLICIES[kind].name.toLowerCase()}
              <span className="shrink-0 text-caption font-normal text-text-muted">
                Version {versions[kind]}
              </span>
            </button>
          </li>
        ))}
      </ul>
      <Sheet
        open={open !== null}
        onOpenChange={(o) => {
          if (!o) setOpen(null);
        }}
        title={POLICIES[shown].name}
        description={`Version ${String(versions[shown])}`}
        side={phone ? "bottom" : "right"}
        full
        onCloseAutoFocus={(e) => {
          e.preventDefault();
          opener.current?.focus();
        }}
      >
        <SheetBody kind={shown} version={versions[shown]} />
      </Sheet>
    </>
  );
}
