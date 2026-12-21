/**
 * The decision record (§25.6.3 stage 4, policy 9.4–9.5; D383, D385): what an admin found, the
 * records and rules it rests on, all nine checks done by hand, the result with its preview, and a
 * step-up. An appeal's record starts with its result: only a changed or reversed decision carries
 * a new outcome. A template fills in text to edit; it never chooses a result, the evidence or a
 * check. The draft lives in the page, so reading the evidence in another tab doesn't lose it.
 */
import { useState } from "react";
import { ApiError } from "@/api/client";
import type {
  AdminCaseProcess,
  AdminDisputeDetail,
  AppealDecisionBody,
  DecisionBody,
  DisputePreview,
  EvidenceRef,
} from "@/api/types";
import { StepUpField, useStepUp } from "@/components/StepUp";
import { Button } from "@/components/ui/Button";
import { Checkbox, RadioGroup } from "@/components/ui/Choice";
import { Card } from "@/components/ui/Display";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { useAgreement } from "@/features/agreement/api";
import {
  previewRecord,
  sendRecord,
  useDecisionTemplates,
  useRefreshDisputes,
} from "@/features/disputes/api";
import {
  LEGAL_BOUNDARY,
  appealResultLabel,
  evidenceLabel,
  findingLabel,
} from "@/features/disputes/labels";
import {
  OutcomeFields,
  PreviewTable,
  newDraft,
  toOutcome,
  type OutcomeCase,
  type OutcomeDraft,
} from "@/features/disputes/OutcomeFields";
import { PickList } from "@/features/disputes/PickList";
import { SANCTION_KINDS, sanctionTitle } from "@/features/sanctions/labels";
import {
  newSanction,
  SanctionFields,
  sanctionTodo,
  toSanction,
  type SanctionDraft,
} from "@/features/sanctions/SanctionFields";
import { formatDateTime } from "@/lib/format";
import { textLength } from "@/lib/text";

const CHECKS = [
  ["agreement", "The agreement and its versions"],
  ["deliverables", "The deliverables and acceptance criteria"],
  ["task_history", "The task history"],
  ["messages", "The messages"],
  ["payments", "The payments"],
  ["revisions_and_approvals", "The revisions and approvals"],
  ["party_evidence", "What each side submitted"],
  ["policy_provisions", "The policy sections that apply"],
  ["reasoning", "My reasoning follows from these records"],
] as const;
type Check = (typeof CHECKS)[number][0];
const AGAINST = ["CLIENT", "DEVELOPER", "BOTH", "NONE"] as const;
const RESULTS = ["CONFIRMED", "MODIFIED", "REVERSED", "RETURNED"] as const;
const NONE = "__none";

export interface RecordDraft {
  result: (typeof RESULTS)[number];
  template: string | null;
  outcome: OutcomeDraft;
  checks: Check[];
  evidence: string[];
  terms: string[];
  sections: string[];
  summary: string;
  findings: string;
  explanation: string;
  against: (typeof AGAINST)[number] | null;
  subjects: string[];
  /** By person; kept while the finding changes, sent only for people it is about. */
  sanctions: Record<string, SanctionDraft>;
  /** Of the decision under appeal, the sanctions a changed decision ends. */
  overturn: string[];
  /** A changed decision that keeps its outcome and changes only its sanctions. */
  keepOutcome: boolean;
}

export const newRecord = (c: AdminDisputeDetail): RecordDraft => ({
  result: "CONFIRMED",
  template: null,
  outcome: newDraft(c.allowed_outcomes[0] ?? "NO_ACTION"),
  checks: [],
  evidence: [],
  terms: [],
  sections: [],
  summary: "",
  findings: "",
  explanation: "",
  against: null,
  subjects: [],
  sanctions: {},
  overturn: [],
  keepOutcome: false,
});

function evidenceOptions(c: AdminDisputeDetail, p: AdminCaseProcess) {
  return [
    ...c.evidence.map((e) => ({
      value: `SNAPSHOT ${e.kind}`,
      label: `Project records: ${evidenceLabel(e.kind)}`,
    })),
    ...c.statements.map((s) => ({
      value: `STATEMENT ${s.id}`,
      label: `Statement by ${s.author}, ${formatDateTime(s.created_at)}`,
    })),
    ...[...new Set([...p.file_ids, ...c.statements.flatMap((s) => s.file_ids)])].map((id, i) => ({
      value: `FILE ${id}`,
      label: `Attached file ${String(i + 1)}`,
    })),
  ];
}

const between = (text: string, min: number, max: number) => {
  const n = textLength(text.trim());
  return n >= min && n <= max;
};

/** What still has to be done, in the order of the form. */
function todo(
  d: RecordDraft,
  outcomeOk: boolean,
  needsOutcome: boolean,
  measures: string[],
): string[] {
  const subjectsOk =
    d.against === "NONE" ? d.subjects.length === 0 : d.subjects.length >= (d.against === "BOTH" ? 2 : 1); // prettier-ignore
  return [
    needsOutcome && !outcomeOk && "the result’s details",
    d.checks.length < CHECKS.length && "all nine checks",
    d.evidence.length === 0 && "the records you considered",
    d.sections.length === 0 && "a policy section",
    !between(d.summary, 20, 2000) && "a summary",
    !between(d.findings, 20, 4000) && "the findings",
    (d.against === null || !subjectsOk) && "who the finding is about",
    !between(d.explanation, 50, 4000) && "the explanation",
    ...measures,
  ].filter((x): x is string => typeof x === "string");
}

export function RecordForm({
  c,
  process: p,
  appealId,
  draft,
  onChange,
}: {
  c: AdminDisputeDetail;
  process: AdminCaseProcess;
  /** Deciding this appeal instead of the case. */
  appealId?: string;
  draft: RecordDraft;
  onChange: (next: RecordDraft) => void;
}) {
  const templates = useDecisionTemplates(true);
  const agreement = useAgreement(c.project_id);
  const refresh = useRefreshDisputes();
  const step = useStepUp();
  const [preview, setPreview] = useState<DisputePreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // One key per decision: a retry after a step-up resends the same intent (D182).
  const [key] = useState(() => crypto.randomUUID());
  const set = (part: Partial<RecordDraft>) => {
    onChange({ ...draft, ...part });
    setError(null);
  };
  const at = appealId ? `/admin/appeals/${appealId}` : `/admin/disputes/${c.id}`;
  const canChange = !appealId || draft.result === "MODIFIED" || draft.result === "REVERSED";
  const onlySanctions = Boolean(appealId) && draft.result === "MODIFIED" && draft.keepOutcome;
  const needsOutcome = canChange && !onlySanctions;
  const issued = canChange
    ? Object.entries(draft.sanctions).filter(([id]) => draft.subjects.includes(id))
    : [];
  const overturn = appealId && draft.result === "MODIFIED" ? draft.overturn : [];
  const name = (id: string) => p.people.find((x) => x.user_id === id)?.name ?? "";
  const measures = [
    ...issued.flatMap(([id, s]) =>
      sanctionTodo(s).length ? [`${name(id)}’s sanction (${sanctionTodo(s).join(", ")})`] : [],
    ),
    ...(onlySanctions && !issued.length && !overturn.length ? ["the sanction that changes"] : []),
  ];
  const existing = p.sanctions.filter((s) => !s.protective);
  const milestones = agreement.data?.terms.milestones ?? [];
  const oc: OutcomeCase = {
    outcomes: c.allowed_outcomes,
    amount: c.amount_paisa,
    hasMilestone: c.milestone_id !== null,
    splitWithRelease:
      c.category === "MEMBER_LEFT" && c.escrow_status === "FROZEN" && !c.new_split_note,
    members: c.split_members,
    milestones: milestones.map((m) => ({ id: m.id, name: m.name })),
    criteria: milestones.find((m) => m.id === c.milestone_id)?.acceptance_criteria ?? [],
  };
  const outcome = needsOutcome ? toOutcome(draft.outcome, oc) : null;
  const missing = todo(draft, outcome !== null, needsOutcome, measures);
  const ready =
    missing.length === 0 &&
    (!needsOutcome || preview !== null) &&
    (!step.needed || /^\d{6}$/.test(step.code));

  const showPreview = () => {
    if (!outcome) return;
    setBusy(true);
    setError(null);
    previewRecord(at, outcome)
      .then(setPreview)
      .catch((e: unknown) => {
        setError(e instanceof ApiError ? e.message : "The preview didn’t load. Try again.");
      })
      .finally(() => {
        setBusy(false);
      });
  };
  const send = () => {
    if (draft.against === null) return;
    const record = {
      template_key: draft.template,
      summary: draft.summary.trim(),
      terms_cited: draft.terms,
      evidence_considered: draft.evidence.map((e): EvidenceRef => {
        const [kind = "", ref = ""] = e.split(" ");
        return { kind: kind as EvidenceRef["kind"], ref, note: "" };
      }),
      policy_sections: draft.sections,
      checklist: Object.fromEntries(CHECKS.map(([k]) => [k, draft.checks.includes(k)])),
      findings: draft.findings.trim(),
      finding_against: draft.against,
      finding_subjects: draft.subjects,
      explanation: draft.explanation.trim(),
    };
    const sanctions = issued.map(([user_id, s]) => ({ ...toSanction(s), user_id }));
    let body: DecisionBody | AppealDecisionBody;
    if (appealId) {
      body = {
        ...record,
        result: draft.result,
        ...(canChange ? { sanctions, overturn_sanctions: overturn } : {}),
        ...(outcome && preview ? { outcome, preview_hash: preview.preview_hash } : {}),
      };
    } else {
      if (!outcome || !preview) return;
      body = { ...record, sanctions, outcome, preview_hash: preview.preview_hash };
    }
    setBusy(true);
    setError(null);
    (step.needed ? step.confirm() : step.run(() => sendRecord(at, body, key)))
      .then(async (went) => {
        if (!went) return;
        toast({ tone: "success", title: appealId ? "Appeal decided" : "Dispute decided" });
        await refresh();
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError && e.code === "PREVIEW_STALE") {
          setPreview(null);
          setError("The case changed since the preview. Preview it again before confirming.");
          return;
        }
        if (step.needed && e instanceof ApiError && e.status === 401) return;
        const field = e instanceof ApiError ? Object.values(e.fields)[0] : undefined;
        setError(field ?? (e instanceof ApiError ? e.message : "That didn’t work. Try again."));
      })
      .finally(() => {
        setBusy(false);
      });
  };
  const template = (value: string) => {
    const t = templates.data?.items.find((x) => x.key === value);
    if (!t) {
      set({ template: null });
      return;
    }
    set({ template: t.key, findings: t.finding, summary: t.decision, explanation: t.reason });
  };
  return (
    <Card className="flex flex-col gap-6 p-5">
      <h2 className="text-body font-semibold text-text">
        {appealId ? "Decide the appeal" : "Decision"}
      </h2>
      {p.final_decision && !appealId ? (
        <Alert tone="info" title="This decision is final">
          An appeal sent the case back, so the parties can’t appeal again.
        </Alert>
      ) : null}
      {appealId ? (
        <RadioGroup
          legend="Result of the appeal"
          value={draft.result}
          onValueChange={(v) => {
            set({ result: v as RecordDraft["result"] });
            setPreview(null);
          }}
          options={RESULTS.filter((r) => r !== "RETURNED" || !p.final_decision).map((r) => ({
            value: r,
            label: appealResultLabel(r),
          }))}
        />
      ) : null}
      {appealId && draft.result === "MODIFIED" ? (
        <fieldset>
          <legend className="mb-1 text-body-sm font-medium text-text">What changes</legend>
          <Checkbox
            label="Keep the outcome and change only the sanctions"
            checked={draft.keepOutcome}
            onCheckedChange={(on) => {
              set({ keepOutcome: on === true });
              setPreview(null);
            }}
          />
          {existing.map((s) => (
            <Checkbox
              key={s.id}
              label={`End ${s.name}’s ${sanctionTitle(s.kind, s.scopes).toLowerCase()}`}
              checked={draft.overturn.includes(s.id)}
              onCheckedChange={(on) => {
                set({
                  overturn: on
                    ? [...draft.overturn, s.id]
                    : draft.overturn.filter((x) => x !== s.id),
                });
              }}
            />
          ))}
        </fieldset>
      ) : null}
      {appealId && existing.length && draft.result !== "MODIFIED" ? (
        <p className="text-body-sm text-text-muted">
          {draft.result === "CONFIRMED"
            ? "The sanctions of the decision stay."
            : "The sanctions of the decision end."}
        </p>
      ) : null}
      {needsOutcome ? (
        <OutcomeFields
          legend={appealId ? "New outcome" : "Outcome"}
          draft={draft.outcome}
          c={oc}
          onChange={(next) => {
            set({ outcome: next });
            setPreview(null);
          }}
        />
      ) : null}
      {needsOutcome && c.new_split_note ? (
        <p className="text-body-sm text-text-muted">{c.new_split_note}</p>
      ) : null}
      <fieldset className="flex flex-col">
        <legend className="mb-1 text-body-sm font-medium text-text">I have reviewed</legend>
        <div className="grid sm:grid-cols-2 sm:gap-x-6">
          {CHECKS.map(([k, words]) => (
            <Checkbox
              key={k}
              label={words}
              checked={draft.checks.includes(k)}
              onCheckedChange={(on) => {
                set({ checks: on ? [...draft.checks, k] : draft.checks.filter((x) => x !== k) });
              }}
            />
          ))}
        </div>
      </fieldset>
      <PickList
        label="Records this rests on"
        add="Add a record"
        required
        options={evidenceOptions(c, p)}
        chosen={draft.evidence}
        max={50}
        onChange={(evidence) => {
          set({ evidence });
        }}
      />
      <PickList
        label="Policy sections"
        add="Add a section"
        required
        options={p.policy_sections.map((s) => ({ value: s.id, label: `${s.id} ${s.heading}` }))}
        chosen={draft.sections}
        max={50}
        onChange={(sections) => {
          set({ sections });
        }}
      />
      {p.agreement_terms.length ? (
        <PickList
          label="Agreement terms (optional)"
          add="Add a term"
          options={p.agreement_terms.map((t) => ({ value: t.key, label: t.text }))}
          chosen={draft.terms}
          max={50}
          onChange={(terms) => {
            set({ terms });
          }}
        />
      ) : null}
      <FormField
        label="Start from a template (optional)"
        hint="It replaces the three texts below, for you to edit. It decides nothing."
      >
        {(a11y) => (
          <Select
            {...a11y}
            value={draft.template ?? NONE}
            onChange={template}
            options={[
              { value: NONE, label: "No template" },
              ...(templates.data?.items ?? []).map((t) => ({ value: t.key, label: t.situation })),
            ]}
          />
        )}
      </FormField>
      <FormField label="Findings" hint="What the records show. 20 to 4,000 characters." required>
        <Textarea
          value={draft.findings}
          maxLength={4000}
          counter
          rows={4}
          onChange={(e) => {
            set({ findings: e.target.value });
          }}
        />
      </FormField>
      <RadioGroup
        legend="Who the finding is against"
        value={draft.against ?? ""}
        onValueChange={(v) => {
          const against = v as (typeof AGAINST)[number];
          const client = p.people.filter((x) => x.is_client).map((x) => x.user_id);
          const team = p.people.filter((x) => !x.is_client).map((x) => x.user_id);
          const only = team.length === 1 ? team : [];
          set({
            against,
            subjects: { CLIENT: client, DEVELOPER: only, BOTH: [...client, ...only], NONE: [] }[
              against
            ],
          });
        }}
        options={AGAINST.map((a) => ({ value: a, label: findingLabel(a) }))}
      />
      {(draft.against === "DEVELOPER" || draft.against === "BOTH") &&
      p.people.filter((x) => !x.is_client).length > 1 ? (
        <fieldset>
          <legend className="mb-1 text-body-sm font-medium text-text">Which developer</legend>
          {p.people
            .filter((x) => !x.is_client)
            .map((x) => (
              <Checkbox
                key={x.user_id}
                label={x.name}
                checked={draft.subjects.includes(x.user_id)}
                onCheckedChange={(on) => {
                  set({
                    subjects: on
                      ? [...draft.subjects, x.user_id]
                      : draft.subjects.filter((s) => s !== x.user_id),
                  });
                }}
              />
            ))}
        </fieldset>
      ) : null}
      {canChange && draft.subjects.length ? (
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-body-sm font-medium text-text">Sanctions (optional)</legend>
          <p className="text-body-sm text-text-muted">
            They apply at once and are appealed with the decision. Choose the mildest one that fits.
          </p>
          {draft.subjects.map((id) => {
            const s = draft.sanctions[id];
            return (
              <div key={id} className="flex flex-col gap-3">
                <Checkbox
                  label={`Issue a sanction for ${name(id)}`}
                  checked={s !== undefined}
                  onCheckedChange={(on) => {
                    const rest = Object.fromEntries(
                      Object.entries(draft.sanctions).filter(([k]) => k !== id),
                    );
                    set({
                      sanctions: on ? { ...rest, [id]: newSanction("FORMAL_WARNING") } : rest,
                    });
                  }}
                />
                {s ? (
                  <div className="rounded-md border border-border p-4">
                    <SanctionFields
                      draft={s}
                      kinds={SANCTION_KINDS.filter((k) => k !== "BAN" || p.can_ban)}
                      sections={p.policy_sections}
                      onChange={(next) => {
                        set({ sanctions: { ...draft.sanctions, [id]: next } });
                      }}
                    />
                  </div>
                ) : null}
              </div>
            );
          })}
        </fieldset>
      ) : null}
      <FormField label="Summary" hint="The decision in short. 20 to 2,000 characters." required>
        <Textarea
          value={draft.summary}
          maxLength={2000}
          counter
          rows={3}
          onChange={(e) => {
            set({ summary: e.target.value });
          }}
        />
      </FormField>
      <FormField
        label="Explanation"
        hint="Why, in words both sides can follow. 50 to 4,000 characters."
        required
      >
        <Textarea
          value={draft.explanation}
          maxLength={4000}
          counter
          rows={5}
          onChange={(e) => {
            set({ explanation: e.target.value });
          }}
        />
      </FormField>
      <p className="text-caption text-text-muted">
        Added for the parties: how and until when they can appeal, and this. {LEGAL_BOUNDARY}
      </p>
      {preview && needsOutcome ? <PreviewTable preview={preview} /> : null}
      <StepUpField stepUp={step} />
      {missing.length ? (
        <p className="text-body-sm text-text-muted">Still needed: {missing.join(", ")}.</p>
      ) : null}
      {error ? (
        <Alert tone="danger" title="Not decided">
          {error}
        </Alert>
      ) : null}
      <div className="flex flex-col gap-2 sm:flex-row">
        {needsOutcome ? (
          <Button variant="outline" disabled={!outcome || busy} onClick={showPreview}>
            Preview the effect
          </Button>
        ) : null}
        <Button disabled={!ready} loading={busy && ready} onClick={send}>
          {step.needed ? "Confirm and decide" : appealId ? "Decide appeal" : "Decide"}
        </Button>
      </div>
    </Card>
  );
}
