/** A short list of texts to add, change and remove: deliverables or acceptance criteria. */
import { Plus, X } from "lucide-react";
import { useState } from "react";
import { Button, IconButton } from "@/components/ui/Button";
import { FormField, Input } from "@/components/ui/Field";
import { ITEM_RULES, itemProblem, MAX_ITEMS, type ItemKind } from "./terms";

export interface Item {
  id?: string | undefined;
  text: string;
}

export function ItemsEditor({
  kind,
  items,
  onChange,
  error,
  room = MAX_ITEMS,
}: {
  kind: ItemKind;
  items: Item[];
  onChange: (next: Item[]) => void;
  error?: string | undefined;
  room?: number;
}) {
  const rule = ITEM_RULES[kind];
  // A problem shows once the field was left, not while the first words are typed.
  const [left, setLeft] = useState<ReadonlySet<number>>(new Set());
  return (
    <fieldset className="space-y-3">
      <legend className="text-body-sm font-medium text-text">{rule.label}</legend>
      {items.map((item, i) => (
        <div key={i} className="flex items-start gap-1">
          <FormField
            label={`${rule.one} ${String(i + 1)}`}
            hideLabel
            className="min-w-0 flex-1"
            error={left.has(i) ? itemProblem(kind, item.text) : undefined}
          >
            {(a11y) => (
              <Input
                {...a11y}
                value={item.text}
                maxLength={rule.max}
                placeholder={rule.example}
                onBlur={() => {
                  setLeft((s) => new Set(s).add(i));
                }}
                onChange={(e) => {
                  onChange(items.map((x, k) => (k === i ? { ...x, text: e.target.value } : x)));
                }}
              />
            )}
          </FormField>
          <IconButton
            aria-label={`Remove ${rule.one.toLowerCase()} ${String(i + 1)}`}
            onClick={() => {
              setLeft(new Set());
              onChange(items.filter((_, k) => k !== i));
            }}
          >
            <X aria-hidden="true" />
          </IconButton>
        </div>
      ))}
      {error ? (
        <p role="alert" className="text-caption font-medium text-danger">
          {error}
        </p>
      ) : null}
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="min-h-11 sm:min-h-9"
        disabled={items.length >= room}
        onClick={() => {
          onChange([...items, { text: "" }]);
        }}
      >
        <Plus aria-hidden="true" />
        {rule.add}
      </Button>
    </fieldset>
  );
}
