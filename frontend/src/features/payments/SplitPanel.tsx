/**
 * One milestone's contribution split (spec §9.13, §13.5 screen 37; D187, D199): the shares (or
 * the suggestion while none is proposed), who agreed, the deadline after which silence counts
 * as agreement, and — by the server's flags — Propose / Propose again (the lead, SplitEditor),
 * Agree, or Object (a member; it opens a dispute and freezes the payment, explained first).
 */
import { useState } from "react";
import { ApiError, isVersionConflict } from "@/api/client";
import type { SplitView } from "@/api/types";
import { Countdown } from "@/components/Countdown";
import { SplitEditor } from "@/components/SplitEditor";
import { Button } from "@/components/ui/Button";
import { Badge, Skeleton } from "@/components/ui/Display";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { useAgreeSplit, useObjectSplit, useProposeSplit, useSplit } from "./api";
import { splitLabel } from "./labels";
import { formatBp } from "./parse";

function staleMessage(error: unknown): string | null {
  if (isVersionConflict(error))
    return "The split changed while you were looking. It has been reloaded.";
  return error instanceof ApiError ? error.message : null;
}

function ProposeButton({ projectId, view }: { projectId: string; view: SplitView }) {
  const [open, setOpen] = useState(false);
  const propose = useProposeSplit(projectId, view.milestone_id);
  const again = view.status === "PROPOSED";
  return (
    <>
      <Button
        variant={again ? "outline" : "primary"}
        onClick={() => {
          setOpen(true);
        }}
      >
        {again ? "Propose again" : "Propose split"}
      </Button>
      <Dialog
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          if (!o) propose.reset();
        }}
        title={again ? "Propose the split again" : "Propose a split"}
        description={`Shares must total 100 %. Members have until the deadline to agree or object; silence counts as agreement. ${String(view.proposals_left)} proposals left.`}
        size="lg"
      >
        <SplitEditor
          members={view.members}
          submitLabel="Propose split"
          busy={propose.isPending}
          error={staleMessage(propose.error)}
          onSubmit={(shares) => {
            propose.mutate(
              { shares, version: again ? view.version : null },
              {
                onSuccess: () => {
                  toast({ tone: "success", title: "Split proposed" });
                  setOpen(false);
                },
              },
            );
          }}
        />
      </Dialog>
    </>
  );
}

function ObjectButton({ projectId, view }: { projectId: string; view: SplitView }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const object = useObjectSplit(projectId);
  const short = reason.trim().length < 20;
  return (
    <>
      <Button
        variant="destructive"
        onClick={() => {
          setOpen(true);
        }}
      >
        Object to split
      </Button>
      <Dialog
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          if (!o) object.reset();
        }}
        title="Object to the split"
        description="This opens a dispute: the milestone’s payment is put on hold until an admin decides. The work and the review go on."
        footer={
          <Button
            variant="destructive"
            type="submit"
            form="object-split"
            loading={object.isPending}
          >
            Object to split
          </Button>
        }
      >
        <form
          id="object-split"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (short || !view.split_id || view.version === null) return;
            object.mutate(
              { splitId: view.split_id, version: view.version, reason: reason.trim() },
              {
                onSuccess: () => {
                  toast({ tone: "success", title: "Objection sent; the payment is on hold" });
                  setOpen(false);
                },
              },
            );
          }}
        >
          <FormField
            label="Why the split is unfair"
            error={
              touched && short
                ? "At least 20 characters, so an admin can understand it."
                : undefined
            }
            required
          >
            <Textarea
              value={reason}
              maxLength={2000}
              counter
              onChange={(e) => {
                setReason(e.target.value);
              }}
            />
          </FormField>
          {staleMessage(object.error) ? (
            <Alert tone="danger" className="mt-3">
              {staleMessage(object.error)}
            </Alert>
          ) : null}
        </form>
      </Dialog>
    </>
  );
}

export function SplitPanel({ projectId, milestoneId }: { projectId: string; milestoneId: string }) {
  const split = useSplit(projectId, milestoneId);
  const agree = useAgreeSplit(projectId);
  if (split.isPending) return <Skeleton className="h-24 w-full" aria-busy="true" />;
  if (split.isError) return <Alert tone="danger">The split didn’t load. Try again later.</Alert>;
  const v = split.data;
  const proposed = v.status !== null && v.status !== "WITHDRAWN";
  return (
    <section aria-label="Contribution split" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-body font-medium text-text">Contribution split</h4>
        <Badge
          tone={v.status === "DISPUTED" ? "warning" : v.status === "AGREED" ? "success" : "neutral"}
        >
          {v.status ? splitLabel(v.status) : "Not proposed yet"}
        </Badge>
        {v.status === "PROPOSED" && v.deadline_at ? (
          <Countdown
            deadline={v.deadline_at}
            serverTime={v.server_time}
            prefix="Agreed by silence in"
            onExpire={() => void split.refetch()}
          />
        ) : null}
      </div>
      <ul className="divide-y divide-border rounded-md border border-border">
        {v.members.map((m) => (
          <li
            key={m.member_id}
            className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-body-sm"
          >
            <span className="font-medium text-text">
              {m.name}
              {m.is_you || m.is_lead ? (
                <span className="text-text-muted">
                  {" "}
                  ({[m.is_you ? "you" : null, m.is_lead ? "lead" : null].filter(Boolean).join(", ")}
                  )
                </span>
              ) : null}
            </span>
            {proposed && v.status === "PROPOSED" ? (
              <span className="text-text-muted">{m.agreed ? "Agreed" : "Hasn’t answered"}</span>
            ) : null}
            <span className="ml-auto tabular text-text">
              {proposed && m.share_bp !== null && m.share_bp !== undefined
                ? `${formatBp(m.share_bp)}%`
                : `${formatBp(m.suggested_bp)}% suggested`}
            </span>
          </li>
        ))}
      </ul>
      {!proposed ? (
        <p className="text-body-sm text-text-muted">
          {v.suggestion_uses_prs
            ? "Without an agreed split, this suggestion is used when the milestone is paid: 70% from finished tasks and 30% from merged pull requests on GitHub."
            : "Without an agreed split, the suggestion from finished tasks is used when the milestone is paid."}
        </p>
      ) : null}
      {agree.error ? <Alert tone="danger">{staleMessage(agree.error)}</Alert> : null}
      {v.can_propose || v.can_agree || v.can_object ? (
        <div className="flex flex-wrap gap-2">
          {v.can_agree && v.split_id && v.version !== null ? (
            <Button
              loading={agree.isPending}
              onClick={() => {
                agree.mutate(
                  { splitId: v.split_id ?? "", version: v.version ?? 0 },
                  {
                    onSuccess: () => {
                      toast({ tone: "success", title: "You agreed to the split" });
                    },
                  },
                );
              }}
            >
              Agree to split
            </Button>
          ) : null}
          {v.can_object ? <ObjectButton projectId={projectId} view={v} /> : null}
          {v.can_propose ? <ProposeButton projectId={projectId} view={v} /> : null}
        </div>
      ) : null}
    </section>
  );
}
