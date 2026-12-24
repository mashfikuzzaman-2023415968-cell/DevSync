/**
 * Open a dispute (§13.5 screen 42, §25.6.3 item 2): what it is about, who it is about, the
 * milestone where one is needed, what happened (50–4000 characters) with dated events, what would
 * put it right and supporting files. The form says how the evidence is used and who reads it. A
 * review dispute opens from the review, a split objection from the Payments tab.
 */
import { Plus, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { ApiError } from "@/api/client";
import type { CaseIn, MilestoneMoney } from "@/api/types";
import { Button, IconButton } from "@/components/ui/Button";
import { Checkbox } from "@/components/ui/Choice";
import { Alert } from "@/components/ui/Feedback";
import { Field, FormField, Input, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { usePayments } from "@/features/payments/api";
import { useWorkspace } from "@/features/workspace/context";
import { textLength } from "@/lib/text";
import { useOpenDispute } from "./api";
import { disputeCategoryLabel, wishLabel } from "./labels";
import { ProjectFilePicker } from "./ProjectFilePicker";
import {
  RULES,
  milestonesFor,
  openable,
  peopleOf,
  respondents,
  today,
  type OpenableCategory,
} from "./rules";

const NONE = "__none";
const MIN = 50;
const MAX = 4000;
const MAX_EVENTS = 20;
interface Event {
  date: string;
  text: string;
}

function Events({ events, onChange }: { events: Event[]; onChange: (next: Event[]) => void }) {
  const put = (i: number, part: Partial<Event>) => {
    onChange(events.map((e, j) => (j === i ? { ...e, ...part } : e)));
  };
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1 text-body-sm font-medium text-text">
        What happened when (at least one)
      </legend>
      {events.map((e, i) => (
        <div key={i} className="flex items-end gap-2">
          <div className="grid min-w-0 flex-1 gap-2 sm:grid-cols-[10rem_minmax(0,1fr)]">
            <FormField label={`Date of event ${String(i + 1)}`} hideLabel>
              <Input
                type="date"
                max={today()}
                value={e.date}
                onChange={(x) => {
                  put(i, { date: x.target.value });
                }}
              />
            </FormField>
            <FormField label={`Event ${String(i + 1)}`} hideLabel>
              <Input
                value={e.text}
                maxLength={300}
                placeholder="For example: asked for the missing screens"
                onChange={(x) => {
                  put(i, { text: x.target.value });
                }}
              />
            </FormField>
          </div>
          {events.length > 1 ? (
            <IconButton
              aria-label={`Remove event ${String(i + 1)}`}
              onClick={() => {
                onChange(events.filter((_, j) => j !== i));
              }}
            >
              <X aria-hidden="true" />
            </IconButton>
          ) : null}
        </div>
      ))}
      {events.length < MAX_EVENTS ? (
        <div>
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              onChange([...events, { date: "", text: "" }]);
            }}
          >
            <Plus aria-hidden="true" />
            Add event
          </Button>
        </div>
      ) : null}
    </fieldset>
  );
}

function errorText(e: unknown): string | null {
  if (!e) return null;
  if (!(e instanceof ApiError)) return "Try again.";
  return Object.values(e.fields)[0] ?? e.message;
}

export function OpenDisputeDialog({
  trigger,
  only,
  milestoneId,
}: {
  trigger?: ReactNode;
  /** Open for this milestone and category, chosen where the button is. */
  only?: OpenableCategory;
  milestoneId?: string;
}) {
  const ws = useWorkspace();
  const navigate = useNavigate();
  const { role, people } = peopleOf(ws);
  const choices = only ? [only] : openable(ws.team.project_status, role, people);
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<OpenableCategory | null>(null);
  const [milestone, setMilestone] = useState(NONE);
  const [person, setPerson] = useState(NONE);
  const [text, setText] = useState("");
  const [events, setEvents] = useState<Event[]>([{ date: "", text: "" }]);
  const [asked, setAsked] = useState("");
  const [askedText, setAskedText] = useState("");
  const [files, setFiles] = useState<string[]>([]);
  const [serious, setSerious] = useState(false);
  const payments = usePayments(ws.projectId, open);
  const submit = useOpenDispute();
  const category = picked ?? only ?? null;
  if (role === null || choices.length === 0) return null;

  const rule = category ? RULES[category] : null;
  const others = category ? respondents(category, role, people) : [];
  const milestones: MilestoneMoney[] =
    category && rule?.milestone ? milestonesFor(category, payments.data?.milestones ?? []) : [];
  const chosen = milestoneId ?? (milestone === NONE ? null : milestone);
  const who = others.length === 1 ? (others[0]?.id ?? null) : person === NONE ? null : person;
  const dated = events.filter((e) => e.date !== "" || e.text.trim() !== "");
  const missing = [
    rule === null && "what it is about",
    rule !== null && who === null && "who it is about",
    rule?.milestone === "required" && chosen === null && "the milestone",
    textLength(text.trim()) < MIN && `what happened, in at least ${String(MIN)} characters`,
    (dated.length === 0 || dated.some((e) => e.date === "" || e.text.trim() === "")) &&
      "an event with its date",
    (asked === "" || (asked === "OTHER" && askedText.trim() === "")) && "what would put it right",
  ].filter((m): m is string => typeof m === "string");
  const talks = rule?.direct && !serious;

  const reset = () => {
    setPicked(null);
    setMilestone(NONE);
    setPerson(NONE);
    setText("");
    setEvents([{ date: "", text: "" }]);
    setAsked("");
    setAskedText("");
    setFiles([]);
    setSerious(false);
    submit.reset();
  };
  const send = () => {
    if (category === null || missing.length > 0) return;
    const body: CaseIn = {
      category,
      project_id: ws.projectId,
      milestone_id: rule?.milestone ? chosen : null,
      respondent_id: who,
      description: text.trim(),
      events: dated.map((e) => ({ date: e.date, text: e.text.trim() })),
      requested_outcome: asked,
      requested_text: askedText.trim() || null,
      file_ids: files,
      serious,
    };
    submit.mutate(body, {
      onSuccess: (d) => {
        setOpen(false);
        toast({ tone: "success", title: "Dispute opened" });
        void navigate(`/disputes/${d.id}`);
      },
    });
  };
  const failed = errorText(submit.error);
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) reset();
      }}
      trigger={trigger ?? <Button variant="outline">Open a dispute</Button>}
      title="Open a dispute"
      description="Opening a dispute is not a finding against anyone, and it changes nobody’s reputation."
      size="lg"
      footer={
        <>
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Cancel
          </Button>
          <Button disabled={missing.length > 0} loading={submit.isPending} onClick={send}>
            Open dispute
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-5">
        {only ? null : (
          <FormField label="What is it about?" hint={rule?.hint} required>
            {(a11y) => (
              <Select
                {...a11y}
                value={category ?? undefined}
                onChange={(v) => {
                  setPicked(v as OpenableCategory);
                  setPerson(NONE);
                  setMilestone(NONE);
                  setAsked("");
                }}
                placeholder="Choose one"
                options={choices.map((c) => ({ value: c, label: disputeCategoryLabel(c) }))}
              />
            )}
          </FormField>
        )}
        {others.length > 1 ? (
          <FormField label="Who is it about?" required>
            {(a11y) => (
              <Select
                {...a11y}
                value={person === NONE ? undefined : person}
                onChange={setPerson}
                placeholder="Choose a person"
                options={others.map((p) => ({ value: p.id, label: p.name }))}
              />
            )}
          </FormField>
        ) : null}
        {rule?.milestone && !milestoneId ? (
          <FormField
            label="Milestone"
            required={rule.milestone === "required"}
            hint={
              rule.milestone === "required" && !payments.isPending && milestones.length === 0
                ? "No milestone can be disputed this way now."
                : rule.holds
                  ? "Money held for it waits until the case ends. No other payment is affected."
                  : undefined
            }
          >
            {(a11y) => (
              <Select
                {...a11y}
                value={rule.milestone === "required" && milestone === NONE ? undefined : milestone}
                onChange={setMilestone}
                placeholder="Choose a milestone"
                options={[
                  ...(rule.milestone === "required"
                    ? []
                    : [{ value: NONE, label: "No milestone" }]),
                  ...milestones.map((m) => ({ value: m.milestone_id, label: m.name })),
                ]}
              />
            )}
          </FormField>
        ) : null}
        <FormField label="What happened" hint="Between 50 and 4,000 characters." required>
          <Textarea
            value={text}
            maxLength={MAX}
            counter
            rows={5}
            onChange={(e) => {
              setText(e.target.value);
            }}
          />
        </FormField>
        <Events events={events} onChange={setEvents} />
        {rule ? (
          <>
            <FormField
              label="What would put it right"
              hint="An admin follows the findings, so the result can differ."
              required
            >
              {(a11y) => (
                <Select
                  {...a11y}
                  value={asked || undefined}
                  onChange={setAsked}
                  placeholder="Choose a result"
                  options={[...rule.asks, "OTHER"].map((a) => ({ value: a, label: wishLabel(a) }))}
                />
              )}
            </FormField>
            <Field
              label={asked === "OTHER" ? "In your words" : "In your words (optional)"}
              value={askedText}
              maxLength={500}
              required={asked === "OTHER"}
              onChange={(e) => {
                setAskedText(e.target.value);
              }}
            />
          </>
        ) : null}
        {open ? (
          <ProjectFilePicker projectId={ws.projectId} chosen={files} onChange={setFiles} />
        ) : null}
        <Checkbox
          label="This involves threats, harassment, fraud or a security risk"
          description="It goes straight to a formal case, and DevSync’s admins are alerted now."
          checked={serious}
          onCheckedChange={(on) => {
            setSerious(on === true);
          }}
        />
        <Alert tone="info" title="What happens next">
          {talks
            ? "You and the other side first have three working days to settle it yourselves. "
            : rule
              ? "The other side has three working days to respond, then an admin investigates. "
              : ""}
          What the project’s records show now is saved as evidence that nobody can change. The
          people in the dispute and DevSync’s admins read it; nobody else does.
        </Alert>
        {missing.length > 0 && (picked || only) ? (
          <p className="text-body-sm text-text-muted">Still needed: {missing.join(", ")}.</p>
        ) : null}
        {failed ? (
          <Alert tone="danger" title="Not opened">
            {failed}
          </Alert>
        ) : null}
      </div>
    </Dialog>
  );
}
