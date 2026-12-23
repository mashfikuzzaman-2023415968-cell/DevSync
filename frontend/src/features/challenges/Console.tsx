/** Under the editor (D326): the sample tests' results, your own input, and the output. */
import { CircleCheck, CircleX } from "lucide-react";
import type { ReactNode } from "react";
import type { CodingAttempt, CodingSample, CodingTestResult } from "@/api/types";
import { Switch } from "@/components/ui/Choice";
import { Tabs } from "@/components/ui/Disclosure";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { cn } from "@/lib/cn";
import { statusText, VERDICT } from "./labels";
import { diffLines } from "./statement";
import { Pre } from "./TaskPane";

export function VerdictLine({ result, name }: { result: CodingTestResult; name: string }) {
  const ok = result.verdict === "PASSED";
  const Icon = ok ? CircleCheck : CircleX;
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-body-sm">
      <Icon
        className={cn("size-4 shrink-0", ok ? "text-success" : "text-danger")}
        aria-hidden="true"
      />
      <span className="font-medium text-text">
        {name}: {VERDICT[result.verdict]}
      </span>
      <span className="text-text-muted tabular" data-volatile="">
        {result.time_ms === null ? "" : `${String(result.time_ms)} ms`}
        {result.memory_kb === null ? "" : `, ${String(result.memory_kb)} KB`}
      </span>
    </p>
  );
}

function Diff({ sample, actual }: { sample: CodingSample; actual: string }) {
  return (
    <div className="mt-2 rounded-md border border-border">
      <table className="w-full table-fixed border-collapse text-left font-mono text-body-sm">
        <caption className="sr-only">Expected and actual output, line by line</caption>
        <thead className="font-sans text-caption text-text-muted">
          <tr className="border-b border-border">
            <th className="w-10 px-2 py-1 font-medium">Line</th>
            <th className="px-2 py-1 font-medium">Expected</th>
            <th className="px-2 py-1 font-medium">Yours</th>
            <th className="w-24 px-2 py-1 font-medium">Match</th>
          </tr>
        </thead>
        <tbody>
          {diffLines(sample.expected_stdout, actual).map((d) => (
            <tr key={d.line} className={d.same ? "" : "bg-danger-bg"}>
              <td className="px-2 text-text-muted">{d.line}</td>
              <td className="whitespace-pre-wrap px-2 [overflow-wrap:anywhere] text-text">
                {d.expected ?? "(no line)"}
              </td>
              <td className="whitespace-pre-wrap px-2 [overflow-wrap:anywhere] text-text">
                {d.actual ?? "(no line)"}
              </td>
              <td className={cn("px-2 font-sans", d.same ? "text-text-muted" : "text-danger")}>
                {d.same ? "Same" : "Different"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Results({ run, samples }: { run: CodingAttempt | null; samples: CodingSample[] }) {
  if (!run || run.custom_input || !run.results.length)
    return (
      <p className="text-body-sm text-text-muted">
        Run your code to check it against the sample tests.
      </p>
    );
  return (
    <ul className="flex flex-col gap-4">
      {run.results.map((r, i) => {
        const sample = samples.find((s) => s.ordinal === r.ordinal);
        return (
          <li key={r.ordinal}>
            <VerdictLine result={r} name={`Sample ${String(i + 1)}`} />
            {r.verdict === "WRONG_ANSWER" && sample ? (
              <Diff sample={sample} actual={r.stdout} />
            ) : null}
            {r.stderr ? (
              <div className="mt-2">
                <Pre label="Error output" text={r.stderr} />
              </div>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

function Output({ run }: { run: CodingAttempt | null }) {
  if (!run) return <p className="text-body-sm text-text-muted">Nothing has run yet.</p>;
  if (run.compile_output) return <Pre label="Compiler output" text={run.compile_output} />;
  return (
    <div className="flex flex-col gap-4">
      {run.results.map((r, i) => (
        <div key={r.ordinal} className="flex flex-col gap-3">
          {run.custom_input ? (
            r.verdict === "PASSED" ? null : (
              <VerdictLine result={r} name="Your input" />
            )
          ) : null}
          <Pre
            label={run.custom_input ? "Output for your input" : `Output of sample ${String(i + 1)}`}
            text={r.stdout}
          />
          {r.stderr ? <Pre label="Error output" text={r.stderr} /> : null}
          {r.truncated ? (
            <p className="text-caption text-text-muted">Cut off after 64 KB.</p>
          ) : null}
        </div>
      ))}
    </div>
  );
}

export type ConsoleTab = "results" | "input" | "output";

export function RunSummary({ run }: { run: CodingAttempt }) {
  const text = run.message ?? statusText(run.status, run.passed, run.total);
  const finished = run.custom_input && run.status === "PASSED";
  const ok = run.status === "PASSED";
  return (
    <Alert tone={ok ? "success" : "warning"} className="mb-4">
      {finished ? "Your code ran on your input." : text}
    </Alert>
  );
}

export function Console({
  tab,
  onTab,
  run,
  running,
  error,
  samples,
  input,
  onInput,
  useInput,
  onUseInput,
  action,
}: {
  tab: ConsoleTab;
  onTab: (tab: ConsoleTab) => void;
  run: CodingAttempt | null;
  running: boolean;
  error: string | null;
  samples: CodingSample[];
  input: string;
  onInput: (value: string) => void;
  useInput: boolean;
  onUseInput: (on: boolean) => void;
  action: ReactNode;
}) {
  const status = (
    <div aria-live="polite">
      {running ? <p className="mb-3 text-body-sm text-text-muted">Running your code…</p> : null}
      {error ? (
        <Alert tone="danger" title="Your code didn’t run" className="mb-4">
          {error}
        </Alert>
      ) : null}
      {!running && !error && run ? <RunSummary run={run} /> : null}
    </div>
  );
  return (
    <div className="relative flex min-h-0 flex-col lg:h-full lg:overflow-y-auto">
      <Tabs
        label="Console"
        value={tab}
        onValueChange={(v) => {
          onTab(v as ConsoleTab);
        }}
        items={[
          {
            value: "results",
            label: "Test results",
            content: (
              <>
                {status}
                <Results run={run} samples={samples} />
              </>
            ),
          },
          {
            value: "input",
            label: "Custom input",
            content: (
              <div className="flex flex-col gap-3">
                <Switch
                  label="Run my code on this input"
                  description="Instead of the sample tests. There is no expected output to compare with."
                  checked={useInput}
                  onCheckedChange={onUseInput}
                />
                <FormField label="Your input" hint="At most 16 KB.">
                  {(a11y) => (
                    <Textarea
                      {...a11y}
                      rows={4}
                      spellCheck={false}
                      className="font-mono lg:text-body-sm"
                      value={input}
                      onChange={(e) => {
                        onInput(e.target.value);
                      }}
                    />
                  )}
                </FormField>
              </div>
            ),
          },
          {
            value: "output",
            label: "Output",
            content: (
              <>
                {status}
                <Output run={run} />
              </>
            ),
          },
        ]}
      />
      {action}
    </div>
  );
}
