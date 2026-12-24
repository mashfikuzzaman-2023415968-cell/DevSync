/**
 * What a sanction must say before anyone can issue it (§25.7, policy 10.4): its kind, what it
 * stops and for how long, the reason, the policy sections and the six factors. The same fields
 * serve the Users screen, a dispute's decision, an appeal and a confirmed flag.
 */
import type {
  SanctionBody,
  SanctionFactors,
  SanctionKind,
  SanctionScope,
  SuspensionBody,
} from "@/api/types";
import { Checkbox, RadioGroup } from "@/components/ui/Choice";
import { Field, FormField, Textarea } from "@/components/ui/Field";
import { PickList } from "@/features/disputes/PickList";
import { textLength } from "@/lib/text";
import { FACTORS, SANCTION_EFFECTS, SANCTION_LABELS, SCOPE_LABELS, SCOPES } from "./labels";

const REASON = { min: 50, max: 2000 };
const FACTOR = { min: 2, max: 300 };
export const MAX_DAYS = 90;

export interface SanctionDraft {
  kind: SanctionKind;
  scopes: SanctionScope[];
  days: string;
  reason: string;
  sections: string[];
  factors: SanctionFactors;
}

export const newSanction = (kind: SanctionKind): SanctionDraft => ({
  kind,
  scopes: [],
  days: "",
  reason: "",
  sections: [],
  factors: { severity: "", intent: "", harm: "", repeat: "", cooperation: "", remediation: "" },
});

export const isTimed = (kind: SanctionKind) => kind === "RESTRICTION" || kind === "SUSPENSION";

/** What is still missing, in the order of the form. */
export function sanctionTodo(d: SanctionDraft, maxDays = MAX_DAYS): string[] {
  const days = Number(d.days);
  const daysOk = /^\d{1,2}$/.test(d.days.trim()) && days >= 1 && days <= maxDays;
  const reason = textLength(d.reason.trim());
  const weighed = FACTORS.every(([k]) => textLength(d.factors[k].trim()) >= FACTOR.min);
  return [
    d.kind === "RESTRICTION" && d.scopes.length === 0 && "what it stops",
    isTimed(d.kind) && !daysOk && `a length of 1 to ${String(maxDays)} days`,
    (reason < REASON.min || reason > REASON.max) && "the reason",
    d.sections.length === 0 && "a policy section",
    !weighed && "all six factors",
  ].filter((x): x is string => typeof x === "string");
}

/** The body of the routes that only suspend. */
export function toSuspension(d: SanctionDraft): SuspensionBody {
  const { reason, policy_sections, factors } = toSanction(d);
  return { days: Number(d.days), reason, policy_sections, factors };
}

/** The body the server takes; only for a draft with nothing left to do. */
export function toSanction(d: SanctionDraft): SanctionBody {
  return {
    kind: d.kind,
    scopes: d.kind === "RESTRICTION" ? d.scopes : [],
    days: isTimed(d.kind) ? Number(d.days) : null,
    reason: d.reason.trim(),
    policy_sections: d.sections,
    factors: {
      severity: d.factors.severity.trim(),
      intent: d.factors.intent.trim(),
      harm: d.factors.harm.trim(),
      repeat: d.factors.repeat.trim(),
      cooperation: d.factors.cooperation.trim(),
      remediation: d.factors.remediation.trim(),
    },
  };
}

export function SanctionFields({
  draft: d,
  kinds,
  sections,
  maxDays = MAX_DAYS,
  onChange,
}: {
  draft: SanctionDraft;
  /** One kind hides the choice. */
  kinds: SanctionKind[];
  sections: { id: string; heading: string }[];
  maxDays?: number;
  onChange: (next: SanctionDraft) => void;
}) {
  const set = (part: Partial<SanctionDraft>) => {
    onChange({ ...d, ...part });
  };
  return (
    <div className="flex flex-col gap-5">
      {kinds.length > 1 ? (
        <RadioGroup
          legend="Kind of sanction"
          value={d.kind}
          onValueChange={(v) => {
            set({ kind: v as SanctionKind });
          }}
          options={kinds.map((k) => ({
            value: k,
            label: SANCTION_LABELS[k],
            description: SANCTION_EFFECTS[k],
          }))}
        />
      ) : null}
      {d.kind === "RESTRICTION" ? (
        <fieldset>
          <legend className="mb-1 text-body-sm font-medium text-text">What it stops</legend>
          {SCOPES.map((s) => (
            <Checkbox
              key={s}
              label={SCOPE_LABELS[s]}
              checked={d.scopes.includes(s)}
              onCheckedChange={(on) => {
                set({ scopes: on ? [...d.scopes, s] : d.scopes.filter((x) => x !== s) });
              }}
            />
          ))}
        </fieldset>
      ) : null}
      {isTimed(d.kind) ? (
        <Field
          label="Length in days"
          inputMode="numeric"
          autoComplete="off"
          maxLength={2}
          hint={`1 to ${String(maxDays)}. It ends by itself.`}
          value={d.days}
          onChange={(e) => {
            set({ days: e.target.value });
          }}
        />
      ) : null}
      <FormField
        label="Reason for the sanction"
        hint="The person reads it. What happened, and when. 50 to 2,000 characters. Never name who reported it."
        required
      >
        <Textarea
          value={d.reason}
          maxLength={REASON.max}
          counter
          rows={4}
          onChange={(e) => {
            set({ reason: e.target.value });
          }}
        />
      </FormField>
      <PickList
        label="Policy sections it rests on"
        add="Add a section"
        required
        options={sections.map((s) => ({ value: s.id, label: `${s.id} ${s.heading}` }))}
        chosen={d.sections}
        max={50}
        onChange={(next) => {
          set({ sections: next });
        }}
      />
      <fieldset className="flex flex-col gap-3">
        <legend className="mb-1 text-body-sm font-medium text-text">What you weighed</legend>
        {FACTORS.map(([k, words]) => (
          <Field
            key={k}
            label={words}
            autoComplete="off"
            maxLength={FACTOR.max}
            value={d.factors[k]}
            onChange={(e) => {
              set({ factors: { ...d.factors, [k]: e.target.value } });
            }}
          />
        ))}
      </fieldset>
    </div>
  );
}
