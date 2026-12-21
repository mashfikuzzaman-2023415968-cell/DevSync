/**
 * Who handles a case and what they can do (§25.6.3 stage 3, policy 14.3; D382): take it with the
 * no-conflict statement, assign it (senior admins), step back, refer it to a senior admin, ask a
 * party a question, open a misconduct case about a fabricated item, close it. Private notes and
 * the history of who handled it are for admins only.
 */
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import type { AdminCaseProcess, AdminDisputeDetail } from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { Checkbox } from "@/components/ui/Choice";
import { Badge, Card, CardHeader } from "@/components/ui/Display";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { useAdminStep, useRefreshDisputes } from "@/features/disputes/api";
import { evidenceLabel } from "@/features/disputes/labels";
import { issueSanction } from "@/features/sanctions/api";
import { sanctionTitle } from "@/features/sanctions/labels";
import { SanctionDialog } from "@/features/sanctions/SanctionDialog";
import { formatDateTime } from "@/lib/format";
import { textLength } from "@/lib/text";

const NO_CONFLICT =
  "I have no personal relationship with either party, no financial interest in the outcome, did not take part in this project and have no other conflict of interest";

/** Taking a case or an appeal needs the statement of §25.6.3, which is recorded. */
function Claim({ caseId, path, what }: { caseId: string; path: string; what: "case" | "appeal" }) {
  const [open, setOpen] = useState(false);
  const [sure, setSure] = useState(false);
  const step = useAdminStep(caseId);
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) {
          setSure(false);
          step.reset();
        }
      }}
      trigger={<Button>Take this {what}</Button>}
      title={`Take this ${what}?`}
      description="Your statement is recorded with the case."
      footer={
        <Button
          disabled={!sure}
          loading={step.isPending}
          onClick={() => {
            step.mutate(
              { path, body: { no_conflict: true } },
              {
                onSuccess: () => {
                  setOpen(false);
                  toast({ tone: "success", title: `You are handling this ${what}` });
                },
              },
            );
          }}
        >
          Take this {what}
        </Button>
      }
    >
      <Checkbox
        label={NO_CONFLICT}
        checked={sure}
        onCheckedChange={(on) => {
          setSure(on === true);
        }}
      />
      {step.error ? (
        <Alert tone="danger" className="mt-3">
          {step.error instanceof ApiError ? step.error.message : "That didn’t work. Try again."}
        </Alert>
      ) : null}
    </Dialog>
  );
}

function PickDialog({
  trigger,
  title,
  description,
  label,
  options,
  text,
  action,
  second,
  onSubmit,
}: {
  trigger: ReactNode;
  title: string;
  description: string;
  label: string;
  options: { value: string; label: string }[];
  /** A text next to the choice, with its limits. */
  text?: { label: string; min: number; max: number };
  /** Another choice, e.g. the item a misconduct case is about. */
  second?: { label: string; options: { value: string; label: string }[] };
  action: string;
  onSubmit: (choice: string, text: string, second: string) => Promise<unknown>;
}) {
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState("");
  const [other, setOther] = useState("");
  const [words, setWords] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready =
    choice !== "" && (!second || other !== "") && (!text || textLength(words.trim()) >= text.min);
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) {
          setChoice("");
          setOther("");
          setWords("");
          setError(null);
        }
      }}
      trigger={trigger}
      title={title}
      description={description}
      footer={
        <Button
          disabled={!ready}
          loading={busy}
          onClick={() => {
            setBusy(true);
            setError(null);
            onSubmit(choice, words.trim(), other)
              .then(() => {
                setOpen(false);
              })
              .catch((e: unknown) => {
                setError(e instanceof ApiError ? e.message : "That didn’t work. Try again.");
              })
              .finally(() => {
                setBusy(false);
              });
          }}
        >
          {action}
        </Button>
      }
    >
      <div className="flex flex-col gap-4">
        <FormField label={label} required>
          {(a11y) => (
            <Select
              {...a11y}
              value={choice || undefined}
              onChange={setChoice}
              placeholder="Choose a person"
              options={options}
            />
          )}
        </FormField>
        {second ? (
          <FormField label={second.label} required>
            {(a11y) => (
              <Select
                {...a11y}
                value={other || undefined}
                onChange={setOther}
                placeholder="Choose an item"
                options={second.options}
              />
            )}
          </FormField>
        ) : null}
        {text ? (
          <FormField
            label={text.label}
            hint={`Between ${String(text.min)} and ${text.max.toLocaleString("en-IN")} characters.`}
            required
          >
            <Textarea
              value={words}
              maxLength={text.max}
              counter
              rows={4}
              onChange={(e) => {
                setWords(e.target.value);
              }}
            />
          </FormField>
        ) : null}
        {error ? <Alert tone="danger">{error}</Alert> : null}
      </div>
    </Dialog>
  );
}

export function CaseDesk({
  c,
  process: p,
  onDecide,
}: {
  c: AdminDisputeDetail;
  process: AdminCaseProcess;
  /** Opens the decision's tab. */
  onDecide: () => void;
}) {
  const step = useAdminStep(c.id);
  const refresh = useRefreshDisputes();
  const at = `/admin/disputes/${c.id}`;
  const act = (path: string, body: unknown, done: string) =>
    step.mutateAsync({ path, body }).then(() => {
      toast({ tone: "success", title: done });
    });
  const people = p.people.map((x) => ({ value: x.user_id, label: x.name }));
  const filed = p.appeals.find((a) => a.status === "FILED");
  const items = [
    ...c.statements.map((s) => ({
      value: `STATEMENT ${s.id}`,
      label: `Statement by ${s.author}, ${formatDateTime(s.created_at)}`,
    })),
    ...c.evidence.map((e) => ({
      value: `SNAPSHOT ${e.kind}`,
      label: `Project records: ${evidenceLabel(e.kind)}`,
    })),
  ];
  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-body font-semibold text-text">Handling</h2>
        {p.senior_review ? <Badge tone="warning">Senior review</Badge> : null}
      </div>
      <p className="text-body-sm text-text">
        {p.assigned_to_me
          ? "You are handling this case."
          : p.assigned_to
            ? `${p.assigned_to.name} is handling this case.`
            : "Nobody is handling this case yet."}
      </p>
      {p.conflict ? <Alert tone="info">{p.conflict}</Alert> : null}
      {!c.can_decide && c.cannot_decide_reason && c.cannot_decide_reason !== p.conflict ? (
        <p className="text-body-sm text-text-muted">{c.cannot_decide_reason}</p>
      ) : null}
      {p.waiting_to_run && p.held_until ? (
        <p className="text-body-sm text-text-muted" data-volatile>
          The decision is carried out on {formatDateTime(p.held_until)}, unless someone appeals or
          everyone accepts it first.
        </p>
      ) : null}
      {p.sanctions.length ? (
        <ul className="text-body-sm text-text">
          {p.sanctions.map((s) => (
            <li key={s.id}>
              {s.protective ? "Protective measure for " : "Sanction for "}
              {s.name}: {sanctionTitle(s.kind, s.scopes)}
              {s.ends_at ? <span data-volatile> until {formatDateTime(s.ends_at)}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {p.closed_at ? (
        <p className="text-body-sm text-text-muted">
          <span data-volatile>Closed {formatDateTime(p.closed_at)}.</span> {p.closing_note}
        </p>
      ) : null}
      {p.closing_blocked_by.length ? (
        <p className="text-body-sm text-text-muted">
          Can’t be closed yet: {p.closing_blocked_by.join(", ")}.
        </p>
      ) : null}
      <div className="flex flex-col gap-2">
        {p.can_claim ? <Claim caseId={c.id} path={`${at}/claim`} what="case" /> : null}
        {p.can_claim_appeal && filed ? (
          <Claim caseId={c.id} path={`/admin/appeals/${filed.id}/claim`} what="appeal" />
        ) : null}
        {p.can_decide_now || p.can_decide_appeal ? (
          <Button onClick={onDecide}>
            {p.can_decide_appeal ? "Decide the appeal" : "Write the decision"}
          </Button>
        ) : null}
        {p.can_investigate ? (
          <>
            {c.status === "UNDER_REVIEW" ? (
              <PickDialog
                trigger={<Button variant="outline">Ask a question</Button>}
                title="Ask a question"
                description="They get three working days. The case goes on if they don’t answer."
                label="To"
                options={people}
                text={{ label: "Question", min: 20, max: 1000 }}
                action="Send question"
                onSubmit={(addressed_to, question) =>
                  act(`${at}/info-requests`, { addressed_to, question }, "Question sent")
                }
              />
            ) : null}
            {p.senior_review ? null : (
              <ReasonDialog
                trigger={<Button variant="outline">Refer to a senior admin</Button>}
                title="Refer to a senior admin"
                description="Only a senior admin can decide the case after this."
                label="Reason"
                actionLabel="Refer case"
                onSubmit={(reason) => act(`${at}/senior-review`, { reason }, "Case referred")}
              />
            )}
            <PickDialog
              trigger={<Button variant="outline">Open a misconduct case</Button>}
              title="Open a misconduct case"
              description="For an item that doesn’t appear to be genuine. The person gets their own case and is heard there; this case isn’t delayed. Another admin handles it."
              label="Who submitted it"
              options={people}
              second={{ label: "Item", options: items }}
              text={{ label: "What makes it doubtful", min: 50, max: 2000 }}
              action="Open misconduct case"
              onSubmit={(respondent_id, description, item) => {
                const [kind, ref] = item.split(" ");
                return act(
                  `${at}/escalate-misconduct`,
                  { respondent_id, item: { kind, ref, note: "" }, description },
                  "Misconduct case opened",
                );
              }}
            />
            <SanctionDialog
              trigger={<Button variant="outline">Protect people meanwhile</Button>}
              title="Protect people while the case is open"
              description="For harassment, threats or a risk to others. It is not a finding, the person can appeal it, and it ends with your decision. You’ll be asked for an authenticator code."
              actionLabel="Apply measure"
              kinds={["RESTRICTION", "SUSPENSION"]}
              sections={p.policy_sections}
              people={p.people}
              onSubmit={async (body, userId) => {
                await issueSanction(userId, { ...body, dispute_id: c.id });
                await refresh();
                toast({ tone: "success", title: "Protective measure applied" });
              }}
            />
            <ReasonDialog
              trigger={<Button variant="outline">Step back from this case</Button>}
              title="Step back from this case"
              description="Another admin takes it. You can’t take it again."
              label="Reason"
              actionLabel="Step back"
              onSubmit={(reason) => act(`${at}/recuse`, { reason }, "You stepped back")}
            />
          </>
        ) : null}
        {p.can_assign && p.eligible_admins.length ? (
          <PickDialog
            trigger={<Button variant="outline">Assign the case</Button>}
            title="Assign the case"
            description="Only admins without a part in this project are listed."
            label="Admin"
            options={p.eligible_admins.map((a) => ({
              value: a.user_id,
              label: a.senior ? `${a.name} (senior)` : a.name,
            }))}
            action="Assign case"
            onSubmit={(admin_id) => act(`${at}/assign`, { admin_id }, "Case assigned")}
          />
        ) : null}
        {p.can_close ? (
          <ReasonDialog
            trigger={<Button variant="outline">Close the case</Button>}
            title="Close the case"
            description="The case becomes read-only. The parties read your note."
            label="Closing note"
            actionLabel="Close case"
            min={1}
            max={200}
            onSubmit={(note) => act(`${at}/close`, { note }, "Case closed")}
          />
        ) : null}
      </div>
      {p.linked_dispute_id || p.linked_cases.length ? (
        <ul className="text-body-sm">
          {[...(p.linked_dispute_id ? [p.linked_dispute_id] : []), ...p.linked_cases].map((id) => (
            <li key={id}>
              <Link
                to={`/admin/disputes/${id}`}
                className="inline-flex min-h-11 items-center text-primary hover:underline lg:min-h-0"
              >
                Open the linked case
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </Card>
  );
}

const ACTIONS = {
  CLAIMED: "took the case",
  ASSIGNED: "was assigned the case",
  RECUSED: "stepped back",
  RELEASED: "was released from the case",
} as const;

export function Notes({ caseId, process: p }: { caseId: string; process: AdminCaseProcess }) {
  const [body, setBody] = useState("");
  const step = useAdminStep(caseId);
  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader title="Private notes" description="Only admins read these." />
        {p.notes.length ? (
          <ol className="divide-y divide-border">
            {p.notes.map((n) => (
              <li key={n.id} className="px-5 py-4">
                <p className="text-body-sm">
                  <span className="font-medium text-text">{n.author}</span>{" "}
                  <span className="text-caption text-text-muted" data-volatile>
                    {formatDateTime(n.created_at)}
                  </span>
                </p>
                <p className="mt-1 whitespace-pre-line text-body text-text [overflow-wrap:anywhere]">
                  {n.body}
                </p>
              </li>
            ))}
          </ol>
        ) : (
          <p className="px-5 py-4 text-body-sm text-text-muted">No notes yet.</p>
        )}
        {p.can_investigate ? (
          <form
            className="flex flex-col gap-3 border-t border-border p-5"
            onSubmit={(e) => {
              e.preventDefault();
              step.mutate(
                { path: `/admin/disputes/${caseId}/notes`, body: { body: body.trim() } },
                {
                  onSuccess: () => {
                    setBody("");
                    toast({ tone: "success", title: "Note added" });
                  },
                },
              );
            }}
          >
            <FormField
              label="New note"
              error={
                step.error
                  ? step.error instanceof ApiError
                    ? step.error.message
                    : "That didn’t work. Try again."
                  : undefined
              }
            >
              <Textarea
                value={body}
                maxLength={4000}
                counter
                rows={3}
                onChange={(e) => {
                  setBody(e.target.value);
                }}
              />
            </FormField>
            <div>
              <Button type="submit" disabled={!body.trim()} loading={step.isPending}>
                Add note
              </Button>
            </div>
          </form>
        ) : null}
      </Card>
      <Card>
        <CardHeader title="Who handled it" />
        {p.assignments.length ? (
          <ol className="divide-y divide-border">
            {p.assignments.map((a, i) => (
              <li key={i} className="px-5 py-3 text-body-sm text-text">
                {a.admin} {ACTIONS[a.action]}
                {a.reason ? `: ${a.reason}` : ""}{" "}
                <span className="text-caption text-text-muted" data-volatile>
                  {formatDateTime(a.at)}
                </span>
              </li>
            ))}
          </ol>
        ) : (
          <p className="px-5 py-4 text-body-sm text-text-muted">Nobody yet.</p>
        )}
      </Card>
    </div>
  );
}
