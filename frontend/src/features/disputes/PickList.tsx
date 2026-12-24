/** Choose several entries from a long list: search, add, remove. */
import { X } from "lucide-react";
import { IconButton } from "@/components/ui/Button";
import { FormField } from "@/components/ui/Field";
import { Combobox } from "@/components/ui/Select";

export interface Pick {
  value: string;
  label: string;
}

export function PickList({
  label,
  hint,
  add,
  options,
  chosen,
  max,
  required = false,
  onChange,
}: {
  label: string;
  hint?: string;
  /** The closed list's words, e.g. "Add a section". */
  add: string;
  options: Pick[];
  chosen: string[];
  max: number;
  required?: boolean;
  onChange: (next: string[]) => void;
}) {
  const words = new Map(options.map((o) => [o.value, o.label]));
  return (
    <div className="flex flex-col gap-2">
      <FormField label={label} hint={hint} required={required}>
        {(a11y) => (
          <Combobox
            {...a11y}
            value={undefined}
            placeholder={chosen.length >= max ? `At most ${String(max)}` : add}
            options={options.filter((o) => !chosen.includes(o.value))}
            onChange={(v) => {
              if (chosen.length < max && !chosen.includes(v)) onChange([...chosen, v]);
            }}
          />
        )}
      </FormField>
      {chosen.length ? (
        <ul className="divide-y divide-border rounded-md border border-border">
          {chosen.map((v) => (
            <li key={v} className="flex items-center justify-between gap-2 pl-3">
              <span className="min-w-0 py-2 text-body-sm text-text [overflow-wrap:anywhere]">
                {words.get(v) ?? v}
              </span>
              <IconButton
                aria-label={`Remove ${words.get(v) ?? v}`}
                onClick={() => {
                  onChange(chosen.filter((x) => x !== v));
                }}
              >
                <X aria-hidden="true" />
              </IconButton>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
