/** What to solve: the statement as plain text with code blocks, the limits, and the sample tests
 * (D326). Every part is a text node; nothing is set as HTML. */
import { Card } from "@/components/ui/Display";
import type { CodingSample } from "@/api/types";
import { languageName, limitsText } from "./labels";
import { splitStatement } from "./statement";

export interface CodingTask {
  title: string;
  languageId: number;
  statement: string;
  starter: string;
  timeMs: number;
  memoryKb: number;
  samples: CodingSample[];
}

const block =
  "whitespace-pre-wrap rounded-md [overflow-wrap:anywhere] bg-surface-2 p-3 font-mono text-body-sm text-text [font-variant-ligatures:none]";

export function Pre({ label, text }: { label: string; text: string }) {
  return (
    <div className="min-w-0">
      <p className="mb-1 text-caption font-medium text-text-muted">{label}</p>
      <pre className={block}>{text || "(nothing)"}</pre>
    </div>
  );
}

export function TaskPane({ task, onCopy }: { task: CodingTask; onCopy?: () => void }) {
  return (
    <Card
      className="flex min-h-0 flex-1 flex-col"
      {...(onCopy
        ? {
            onCopy: (e) => {
              e.preventDefault();
              onCopy();
            },
          }
        : {})}
    >
      {/* Scrolls on its own, so keyboard users must be able to focus it (axe:
          scrollable-region-focusable). */}
      <div
        className="flex min-h-0 flex-1 flex-col gap-4 rounded-lg p-5 lg:overflow-y-auto"
        role="region"
        aria-label="Task"
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
      >
        {splitStatement(task.statement).map((p, i) =>
          p.kind === "code" ? (
            <pre key={i} className={block}>
              {p.text}
            </pre>
          ) : (
            <p key={i} className="whitespace-pre-wrap text-body text-text">
              {p.text}
            </p>
          ),
        )}
        <p className="text-body-sm text-text-muted">
          {languageName(task.languageId)}, {limitsText(task.timeMs, task.memoryKb)}. Read the input
          from standard input and print the answer. Spaces at the end of a line and blank lines at
          the end don’t matter; everything else must match.
        </p>
        <h2 className="text-body font-semibold text-text">Sample tests</h2>
        {task.samples.map((s, i) => (
          <div key={s.ordinal} className="rounded-lg border border-border p-4">
            <p className="mb-2 text-body-sm font-medium text-text">Sample {i + 1}</p>
            <div className="flex flex-col gap-3">
              <Pre label="Input" text={s.stdin} />
              <Pre label="Expected output" text={s.expected_stdout} />
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}
