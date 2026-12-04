/**
 * The lead's contribution split (spec §9.13, §13.3 SplitEditor; D187): one percentage per member
 * beside the suggestion from finished work, a live total that must be exactly 100 %, and "Use the
 * suggestion". Values are basis points end to end (parsePercentBp), so 33.33 + 33.33 + 33.34 is
 * exactly 100. The total's state is words and an icon, not colour alone.
 */
import { CircleAlert, CircleCheck } from "lucide-react";
import { useState } from "react";
import type { SplitShare } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { FormField, Input } from "@/components/ui/Field";
import { formatBp, parsePercentBp } from "@/features/payments/parse";
import { cn } from "@/lib/cn";

const FULL = 10_000;

export function SplitEditor({
  members,
  submitLabel,
  busy = false,
  error,
  onSubmit,
}: {
  members: SplitShare[];
  submitLabel: string;
  busy?: boolean;
  error?: string | null;
  onSubmit: (shares: Record<string, number>) => void;
}) {
  const initial = (m: SplitShare) => formatBp(m.share_bp ?? m.suggested_bp);
  const [text, setText] = useState<Record<string, string>>(() =>
    Object.fromEntries(members.map((m) => [m.member_id, initial(m)])),
  );
  const parsed = Object.fromEntries(
    members.map((m) => [m.member_id, parsePercentBp(text[m.member_id] ?? "")]),
  );
  const invalid = members.filter((m) => parsed[m.member_id] === null);
  const total = members.reduce((sum, m) => sum + (parsed[m.member_id] ?? 0), 0);
  const ready = invalid.length === 0 && total === FULL;

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!ready) return;
        onSubmit(Object.fromEntries(members.map((m) => [m.member_id, parsed[m.member_id] ?? 0])));
      }}
    >
      <ul className="space-y-3">
        {members.map((m) => (
          <li key={m.member_id} className="grid grid-cols-[1fr_7rem] items-end gap-3">
            <div className="min-w-0 pb-2.5">
              <p className="truncate font-medium text-text">
                {m.name}
                {m.is_lead ? <span className="text-text-muted"> (lead)</span> : null}
              </p>
              <p className="text-caption text-text-muted tabular">
                Suggested {formatBp(m.suggested_bp)}%
              </p>
            </div>
            <FormField
              label={`${m.name}’s share in percent`}
              hideLabel
              error={parsed[m.member_id] === null ? "0 to 100, two decimals" : undefined}
            >
              {(a11y) => (
                <div className="relative">
                  <Input
                    {...a11y}
                    inputMode="decimal"
                    autoComplete="off"
                    enterKeyHint="done"
                    value={text[m.member_id] ?? ""}
                    onChange={(e) => {
                      setText((t) => ({ ...t, [m.member_id]: e.target.value }));
                    }}
                    className="pr-8 text-right tabular"
                  />
                  <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-text-muted">
                    %
                  </span>
                </div>
              )}
            </FormField>
          </li>
        ))}
      </ul>
      <p
        aria-live="polite"
        className={cn(
          "flex items-center gap-2 text-body-sm font-medium tabular",
          ready ? "text-success" : "text-warning",
        )}
      >
        {ready ? (
          <CircleCheck className="size-4" aria-hidden="true" />
        ) : (
          <CircleAlert className="size-4" aria-hidden="true" />
        )}
        Total {formatBp(total)}%
        {ready
          ? ""
          : total > FULL
            ? ` (${formatBp(total - FULL)}% too much)`
            : ` (${formatBp(FULL - total)}% left)`}
      </p>
      {error ? (
        <p role="alert" className="text-body-sm text-danger">
          {error}
        </p>
      ) : null}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            setText(
              Object.fromEntries(members.map((m) => [m.member_id, formatBp(m.suggested_bp)])),
            );
          }}
        >
          Use the suggestion
        </Button>
        <Button type="submit" disabled={!ready} loading={busy}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
