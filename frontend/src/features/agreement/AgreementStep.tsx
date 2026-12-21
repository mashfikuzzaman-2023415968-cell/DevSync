/** The wizard's Agreement step (§25.5.2): what each milestone delivers and how it is checked,
 * then the project's terms. One milestone per accordion entry, the first unfinished one open. */
import { Check } from "lucide-react";
import { Accordion } from "@/components/ui/Disclosure";
import { Card, CardHeader } from "@/components/ui/Display";
import { FormField } from "@/components/ui/Field";
import { Select } from "@/components/ui/Select";
import type { MilestoneRow } from "@/features/projects/schemas";
import { ItemsEditor } from "./ItemsEditor";
import { listOk, REVISION_OPTIONS, type ProjectTerms } from "./terms";
import { TermsFields } from "./TermsFields";

export const milestoneAgreed = (m: MilestoneRow): boolean =>
  listOk("deliverables", m.deliverables) && listOk("acceptance_criteria", m.acceptance_criteria);

export function AgreementStep({
  milestones,
  onMilestones,
  terms,
  onTerms,
  errors,
}: {
  milestones: MilestoneRow[];
  onMilestones: (next: MilestoneRow[]) => void;
  terms: ProjectTerms;
  onTerms: (next: ProjectTerms) => void;
  errors: Record<string, string>;
}) {
  const update = (key: string, patch: Partial<MilestoneRow>) => {
    onMilestones(milestones.map((m) => (m.key === key ? { ...m, ...patch } : m)));
  };
  const texts = (items: { text: string }[]) => items.map((i) => i.text);
  return (
    <div className="grid max-w-4xl grid-cols-[minmax(0,1fr)] gap-6">
      <Card>
        <CardHeader
          title="What each milestone delivers"
          description="Developers bid on this, and work is reviewed against these criteria. Every milestone needs at least one deliverable and one criterion."
        />
        <Accordion
          className="px-5"
          items={milestones.map((m, i) => ({
            id: m.key,
            title: (
              <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
                <span className="[overflow-wrap:anywhere]">{m.name}</span>
                <span
                  className={
                    milestoneAgreed(m)
                      ? "inline-flex items-center gap-1 text-caption text-success"
                      : "text-caption text-text-muted"
                  }
                >
                  {milestoneAgreed(m) ? (
                    <>
                      <Check className="size-3.5" aria-hidden="true" /> Complete
                    </>
                  ) : (
                    "Needs a deliverable and a criterion"
                  )}
                </span>
              </span>
            ),
            content: (
              <div className="space-y-5">
                <ItemsEditor
                  kind="deliverables"
                  items={m.deliverables.map((text) => ({ text }))}
                  error={errors[`milestones.${String(i)}.deliverables`]}
                  onChange={(next) => {
                    update(m.key, { deliverables: texts(next) });
                  }}
                />
                <ItemsEditor
                  kind="acceptance_criteria"
                  items={m.acceptance_criteria.map((text) => ({ text }))}
                  error={errors[`milestones.${String(i)}.acceptance_criteria`]}
                  onChange={(next) => {
                    update(m.key, { acceptance_criteria: texts(next) });
                  }}
                />
                <FormField
                  label="Revisions included"
                  hint="How often you can ask for changes before the work is decided."
                  className="max-w-xs"
                >
                  {(a11y) => (
                    <Select
                      {...a11y}
                      value={String(m.revisions_included)}
                      options={REVISION_OPTIONS}
                      onChange={(v) => {
                        update(m.key, { revisions_included: Number(v) });
                      }}
                    />
                  )}
                </FormField>
              </div>
            ),
          }))}
        />
      </Card>
      <Card>
        <CardHeader
          title="Terms for the whole project"
          description="These are DevSync’s usual terms. Change what doesn’t fit your project."
        />
        <div className="p-5">
          <TermsFields
            value={terms}
            errors={errors}
            onChange={(patch) => {
              onTerms({ ...terms, ...patch });
            }}
          />
        </div>
      </Card>
    </div>
  );
}
