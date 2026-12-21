/**
 * Open a dispute from the workspace (§13.5 screen 42, D266): "a member left" (the client or the
 * lead; the work pauses until it is decided) or "something else" (the client or an active
 * member, with or without a milestone). A quality dispute opens from a milestone in review and a
 * split objection from the Payments tab, where they happen. The claim is 20–4000 characters;
 * the evidence is captured the moment it opens.
 */
import { useState } from "react";
import { useNavigate } from "react-router";
import { ApiError } from "@/api/client";
import type { DisputeIn, MilestoneMoney } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { RadioGroup } from "@/components/ui/Choice";
import { Alert } from "@/components/ui/Feedback";
import { Field, FormField, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { usePayments } from "@/features/payments/api";
import { useWorkspace } from "@/features/workspace/context";
import { textLength } from "@/lib/text";
import { useOpenDispute } from "./api";
import { OPENABLE_HERE } from "./labels";

const NONE = "__none";
// §8 "any of ACTIVE/SUBMITTED → DISPUTED": a milestone in another state can't be named.
const NAMEABLE = new Set(["ACTIVE", "SUBMITTED", "PLANNED", "FUNDED"]);

export function OpenDisputeDialog() {
  const ctx = useWorkspace();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<DisputeIn["category"]>("OTHER");
  const [milestone, setMilestone] = useState(NONE);
  const [subject, setSubject] = useState(NONE);
  const [claim, setClaim] = useState("");
  const [asked, setAsked] = useState("");
  const payments = usePayments(ctx.projectId, open);
  const submit = useOpenDispute();
  const members = ctx.team.members;
  const me = ctx.myUserId;
  const left = members.filter((m) => m.status === "LEFT" || m.status === "REMOVED");
  const active = members.filter((m) => m.status === "ACTIVE" && m.developer_id !== me);
  const canMemberLeft = (ctx.isClient || ctx.isLead) && left.length > 0;
  const choices = OPENABLE_HERE.filter((c) => c.value !== "MEMBER_LEFT" || canMemberLeft);
  const subjects = category === "MEMBER_LEFT" ? left : active;
  const milestones: MilestoneMoney[] = (payments.data?.milestones ?? []).filter((m) =>
    NAMEABLE.has(m.status),
  );
  const claimOk = textLength(claim.trim()) >= 20 && claim.length <= 4000;
  const ready =
    claimOk && asked.trim().length >= 1 && (category !== "MEMBER_LEFT" || subject !== NONE);
  const reset = () => {
    setCategory("OTHER");
    setMilestone(NONE);
    setSubject(NONE);
    setClaim("");
    setAsked("");
    submit.reset();
  };
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) reset();
      }}
      trigger={<Button variant="outline">Open a dispute</Button>}
      title="Open a dispute"
      description="An admin decides after both sides have had 72 hours to add statements. What the project holds now is captured as evidence."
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
          <Button
            disabled={!ready}
            loading={submit.isPending}
            onClick={() => {
              submit.mutate(
                {
                  category,
                  project_id: ctx.projectId,
                  milestone_id: milestone === NONE ? null : milestone,
                  subject_user_id: subject === NONE ? null : subject,
                  claim: claim.trim(),
                  requested_outcome: asked.trim(),
                },
                {
                  onSuccess: (d) => {
                    setOpen(false);
                    toast({ tone: "success", title: "Dispute opened" });
                    void navigate(`/disputes/${d.id}`);
                  },
                },
              );
            }}
          >
            Open dispute
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-5">
        <RadioGroup
          legend="What is it about?"
          cards
          value={category}
          onValueChange={(v) => {
            setCategory(v as DisputeIn["category"]);
            setSubject(NONE);
          }}
          options={choices.map((c) => ({ value: c.value, label: c.label, description: c.hint }))}
        />
        <FormField label="Milestone" hint="Optional. Its money is held until an admin decides.">
          {(a11y) => (
            <Select
              {...a11y}
              value={milestone}
              onChange={setMilestone}
              options={[
                { value: NONE, label: "No milestone" },
                ...milestones.map((m) => ({ value: m.milestone_id, label: m.name })),
              ]}
            />
          )}
        </FormField>
        {subjects.length > 0 ? (
          <FormField
            label={category === "MEMBER_LEFT" ? "Who left" : "About a teammate (optional)"}
            required={category === "MEMBER_LEFT"}
          >
            {(a11y) => (
              <Select
                {...a11y}
                value={subject}
                onChange={setSubject}
                placeholder="Choose a person"
                options={[
                  ...(category === "MEMBER_LEFT"
                    ? []
                    : [{ value: NONE, label: "Nobody in particular" }]),
                  ...subjects.map((m) => ({ value: m.developer_id, label: m.developer_name })),
                ]}
              />
            )}
          </FormField>
        ) : null}
        <FormField label="What happened" hint="Between 20 and 4,000 characters." required>
          <Textarea
            value={claim}
            maxLength={4000}
            counter
            rows={5}
            onChange={(e) => {
              setClaim(e.target.value);
            }}
          />
        </FormField>
        <Field
          label="What would put it right"
          required
          maxLength={1000}
          value={asked}
          onChange={(e) => {
            setAsked(e.target.value);
          }}
        />
        {submit.error ? (
          <Alert tone="danger" title="Not opened">
            {submit.error instanceof ApiError ? submit.error.message : "Try again."}
          </Alert>
        ) : null}
      </div>
    </Dialog>
  );
}
