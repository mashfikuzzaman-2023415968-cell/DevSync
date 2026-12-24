/**
 * One result with its details (§25.6.3): what a settlement offer proposes and what an admin
 * decides use the same fields. `toOutcome` gives the request's body, or null while something is
 * missing; only the fields that go with the chosen result are sent.
 */
import type { DisputeOutcomeKind, DisputePreview, OutcomeIn } from "@/api/types";
import { SplitEditor } from "@/components/SplitEditor";
import { Checkbox, RadioGroup } from "@/components/ui/Choice";
import { Field, FormField, Input } from "@/components/ui/Field";
import { Select } from "@/components/ui/Select";
import { Slider } from "@/components/ui/Slider";
import { formatMoney } from "@/lib/format";
import { textLength } from "@/lib/text";
import { outcomeLabel } from "./labels";
import { today } from "./rules";

export interface OutcomeDraft {
  kind: DisputeOutcomeKind;
  bp: number;
  shares: Record<string, number> | null;
  milestone: string;
  days: string;
  due: string;
  unmet: Record<string, string>;
}

export const newDraft = (kind: DisputeOutcomeKind): OutcomeDraft => ({
  kind,
  bp: 5000,
  shares: null,
  milestone: "",
  days: "",
  due: "",
  unmet: {},
});

export interface OutcomeCase {
  outcomes: DisputeOutcomeKind[];
  /** The disputed milestone's amount, when the reader knows it. */
  amount: number | null;
  hasMilestone: boolean;
  /** A member-left case may set the split together with a release. */
  splitWithRelease: boolean;
  members: { member_id: string; name: string; proposed_share_bp: number | null }[];
  milestones: { id: string; name: string }[];
  criteria: { id: string; text: string }[];
}

const MAX_DAYS = 60;
const WHY_MIN = 20;
const WHY_MAX = 500;
const LATER: ReadonlySet<DisputeOutcomeKind> = new Set([
  "EXTENSION",
  "REQUEST_REVISION",
  "UPHOLD_CHANGES",
]);

function wholeDays(text: string): number | null {
  const n = /^\d{1,2}$/.test(text.trim()) ? Number(text) : 0;
  return n >= 1 && n <= MAX_DAYS ? n : null;
}

/** An ended project pays a part of the disputed milestone, if money is held for one. */
const holds = (c: OutcomeCase) => c.outcomes.includes("PARTIAL");
const splitShown = (d: OutcomeDraft, c: OutcomeCase) =>
  c.members.length > 0 &&
  (d.kind === "NEW_SPLIT" ||
    (c.splitWithRelease && (d.kind === "PARTIAL" || d.kind === "RELEASE_FULL")));

export function toOutcome(d: OutcomeDraft, c: OutcomeCase): OutcomeIn | null {
  const out: OutcomeIn = { kind: d.kind };
  if (d.kind === "PARTIAL" || (d.kind === "TERMINATION" && holds(c))) out.release_bp = d.bp;
  if (splitShown(d, c) && d.shares) {
    out.shares = Object.entries(d.shares).map(([member_id, share_bp]) => ({
      member_id,
      share_bp,
    }));
  }
  if (d.kind === "NEW_SPLIT" && !out.shares) return null;
  if (LATER.has(d.kind) && (d.days.trim() !== "" || d.kind === "EXTENSION")) {
    const days = wholeDays(d.days);
    if (days === null) return null;
    out.extra_days = days;
  }
  if (d.kind === "EXTENSION" && !c.hasMilestone) {
    if (!d.milestone) return null;
    out.milestone_id = d.milestone;
  }
  if (d.kind === "FUND_BY") {
    if (!d.due) return null;
    out.due_date = d.due;
  }
  if (d.kind === "REQUEST_REVISION") {
    const unmet = Object.entries(d.unmet).map(([criterion_id, explanation]) => ({
      criterion_id,
      explanation: explanation.trim(),
    }));
    if (unmet.some((u) => textLength(u.explanation) < WHY_MIN)) return null;
    if (unmet.length) out.unmet_criteria = unmet;
  }
  return out;
}

function Release({
  draft,
  c,
  set,
}: {
  draft: OutcomeDraft;
  c: OutcomeCase;
  set: (part: Partial<OutcomeDraft>) => void;
}) {
  const ends = draft.kind === "TERMINATION";
  const released = c.amount === null ? 0 : Math.floor((c.amount * draft.bp) / 10_000);
  return (
    <div className="flex flex-col gap-2">
      <Slider
        label={ends ? "Paid for the disputed milestone" : "Released to the team"}
        value={draft.bp / 100}
        min={ends ? 0 : 1}
        max={ends ? 100 : 99}
        onChange={(v) => {
          set({ bp: Math.round(v * 100) });
        }}
        format={(v) => `${String(v)} %`}
      />
      {c.amount === null ? null : (
        <p className="tabular text-body-sm text-text-muted">
          {formatMoney(released)} to the team, {formatMoney(c.amount - released)} back to the
          client.
        </p>
      )}
    </div>
  );
}

export function OutcomeFields({
  legend,
  draft,
  c,
  onChange,
}: {
  legend: string;
  draft: OutcomeDraft;
  c: OutcomeCase;
  onChange: (next: OutcomeDraft) => void;
}) {
  const set = (part: Partial<OutcomeDraft>) => {
    onChange({ ...draft, ...part });
  };
  const split = splitShown(draft, c);
  return (
    <div className="flex flex-col gap-5">
      <RadioGroup
        legend={legend}
        value={draft.kind}
        onValueChange={(v) => {
          set({ kind: v as DisputeOutcomeKind });
        }}
        options={c.outcomes.map((o) => ({ value: o, label: outcomeLabel(o) }))}
      />
      {draft.kind === "PARTIAL" || (draft.kind === "TERMINATION" && holds(c)) ? (
        <Release draft={draft} c={c} set={set} />
      ) : null}
      {split ? (
        <div className="flex flex-col gap-2">
          <p className="text-body-sm font-medium text-text">
            New split{draft.kind === "NEW_SPLIT" ? "" : " (optional)"}
          </p>
          <SplitEditor
            members={c.members.map((m) => ({
              member_id: m.member_id,
              name: m.name,
              share_bp: m.proposed_share_bp,
              suggested_bp: m.proposed_share_bp ?? Math.floor(10_000 / c.members.length),
              agreed: false,
              is_lead: false,
              is_you: false,
            }))}
            submitLabel={draft.shares ? "Update shares" : "Use these shares"}
            onSubmit={(shares) => {
              set({ shares });
            }}
          />
          {draft.shares ? <p className="text-body-sm text-success">Shares set.</p> : null}
        </div>
      ) : null}
      {draft.kind === "EXTENSION" && !c.hasMilestone ? (
        <FormField label="Milestone that gets more time" required>
          {(a11y) => (
            <Select
              {...a11y}
              value={draft.milestone || undefined}
              onChange={(milestone) => {
                set({ milestone });
              }}
              placeholder="Choose a milestone"
              options={c.milestones.map((m) => ({ value: m.id, label: m.name }))}
            />
          )}
        </FormField>
      ) : null}
      {LATER.has(draft.kind) ? (
        <Field
          label={`Extra days${draft.kind === "EXTENSION" ? "" : " (optional)"}`}
          hint="Between 1 and 60 days. The later dates get a new agreement version."
          inputMode="numeric"
          value={draft.days}
          required={draft.kind === "EXTENSION"}
          onChange={(e) => {
            set({ days: e.target.value });
          }}
        />
      ) : null}
      {draft.kind === "FUND_BY" ? (
        <Field
          label="Pay by"
          type="date"
          min={today()}
          value={draft.due}
          required
          onChange={(e) => {
            set({ due: e.target.value });
          }}
        />
      ) : null}
      {draft.kind === "REQUEST_REVISION" && c.criteria.length > 0 ? (
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-body-sm font-medium text-text">
            Criteria the work doesn’t meet yet
          </legend>
          {c.criteria.map((k) => {
            const why = draft.unmet[k.id];
            return (
              <div key={k.id} className="flex flex-col gap-2">
                <Checkbox
                  label={k.text}
                  checked={why !== undefined}
                  onCheckedChange={(on) => {
                    const rest = Object.entries(draft.unmet).filter(([id]) => id !== k.id);
                    set({ unmet: Object.fromEntries(on ? [...rest, [k.id, ""]] : rest) });
                  }}
                />
                {why === undefined ? null : (
                  <FormField label="What is missing" hint="Between 20 and 500 characters." required>
                    <Input
                      value={why}
                      maxLength={WHY_MAX}
                      onChange={(e) => {
                        set({ unmet: { ...draft.unmet, [k.id]: e.target.value } });
                      }}
                    />
                  </FormField>
                )}
              </div>
            );
          })}
        </fieldset>
      ) : null}
    </div>
  );
}

/** What a result does to the money and the records, before anyone agrees to it. */
export function PreviewTable({ preview }: { preview: DisputePreview }) {
  return (
    <div className="flex flex-col gap-3">
      {preview.postings.length ? (
        <table className="w-full text-body-sm">
          <caption className="sr-only">What it posts to the ledger</caption>
          <thead>
            <tr className="border-b border-border text-left text-text-muted">
              <th scope="col" className="py-1.5 font-medium">
                Account
              </th>
              <th scope="col" className="py-1.5 text-right font-medium">
                Amount
              </th>
            </tr>
          </thead>
          <tbody>
            {preview.postings.map((p, i) => (
              <tr key={i} className="border-b border-border last:border-0">
                <td className="py-1.5 text-text">
                  {p.account === "ESCROW" ? `Escrow of “${p.name}”` : p.name}
                </td>
                <td className="tabular py-1.5 text-right text-text">
                  {p.amount_paisa < 0 ? "−" : "+"}
                  {formatMoney(Math.abs(p.amount_paisa))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="text-body-sm text-text-muted">No money moves.</p>
      )}
      <ul className="flex flex-col gap-1 text-body-sm text-text-muted">
        {preview.changes.map((c, i) => (
          <li key={i}>
            {c.entity.charAt(0) + c.entity.slice(1).toLowerCase()}:{" "}
            {c.before.toLowerCase().replaceAll("_", " ")} to{" "}
            {c.after.toLowerCase().replaceAll("_", " ")}
          </li>
        ))}
      </ul>
    </div>
  );
}
