/** Which agreed criteria the work doesn't meet yet, each with an explanation (§25.5.3). */
import type { AgreementItem, ChangesBody } from "@/api/types";
import { Checkbox } from "@/components/ui/Choice";
import { FormField, Textarea } from "@/components/ui/Field";
import { textLength } from "@/lib/text";

/** Explanations by criterion id; an id is present while its box is ticked. */
export type Unmet = Record<string, string>;
export const MIN_EXPLANATION = 20;
const short = (text: string) => textLength(text.trim()) < MIN_EXPLANATION;

export const unmetOk = (unmet: Unmet): boolean =>
  Object.keys(unmet).length > 0 && !Object.values(unmet).some(short);
export const unmetBody = (unmet: Unmet): ChangesBody["unmet_criteria"] =>
  Object.entries(unmet).map(([criterion_id, text]) => ({ criterion_id, explanation: text.trim() }));

export function CriteriaPicker({
  criteria,
  value,
  onChange,
  touched,
}: {
  criteria: AgreementItem[];
  value: Unmet;
  onChange: (next: Unmet) => void;
  touched: boolean;
}) {
  return (
    <fieldset className="space-y-3">
      <legend className="mb-1 text-body-sm font-medium text-text">
        Which criteria aren’t met yet?
      </legend>
      {criteria.map((c) => {
        const text = value[c.id];
        return (
          <div key={c.id} className="rounded-lg border border-border px-3 pb-1">
            <Checkbox
              label={<span className="[overflow-wrap:anywhere]">{c.text}</span>}
              checked={text !== undefined}
              onCheckedChange={(on) => {
                onChange(
                  on === true
                    ? { ...value, [c.id]: "" }
                    : Object.fromEntries(Object.entries(value).filter(([id]) => id !== c.id)),
                );
              }}
            />
            {text !== undefined ? (
              <FormField
                label="What is missing"
                className="pb-2"
                required
                error={
                  touched && short(text)
                    ? `Explain it in at least ${String(MIN_EXPLANATION)} characters.`
                    : undefined
                }
              >
                <Textarea
                  rows={2}
                  maxLength={500}
                  value={text}
                  onChange={(e) => {
                    onChange({ ...value, [c.id]: e.target.value });
                  }}
                />
              </FormField>
            ) : null}
          </div>
        );
      })}
      {touched && Object.keys(value).length === 0 ? (
        <p role="alert" className="text-caption font-medium text-danger">
          Choose at least one criterion.
        </p>
      ) : null}
    </fieldset>
  );
}
