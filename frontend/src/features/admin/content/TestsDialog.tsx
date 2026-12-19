/** A challenge's tests and reference solution (D313, D327). The whole ordered list is saved at
 * once; verifying runs the saved solution against the saved tests in a job. Locked challenges are
 * read-only (D345). A background refresh never replaces what the admin is typing (D283). */
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Controller, useFieldArray, useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import "@/features/auth/schemas"; // applies z.config({ jitless: true }) for the strict CSP
import { api, ApiError } from "@/api/client";
import type {
  ChallengeSolution,
  ChallengeTest,
  ChallengeVerification,
  CodingChallenge,
  JobOut,
} from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Switch } from "@/components/ui/Choice";
import { Badge, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { VERDICT } from "@/features/challenges/labels";
import { formatDateTime } from "@/lib/format";
import { keys, message } from "./shared";

const MAX = 10;
const POLL_MS = 1000;
const bytes = (text: string) => new TextEncoder().encode(text).length;
const io = z.string().refine((v) => bytes(v) <= 16 * 1024, "At most 16 KB.");
/** The rules of the set, as `problem_with_tests` in the backend states them. */
const testsSchema = z
  .object({
    tests: z.array(z.object({ stdin: io, expected_stdout: io, hidden: z.boolean() })),
  })
  .superRefine(({ tests }, ctx) => {
    const hidden = tests.filter((t) => t.hidden).length;
    const samples = tests.length - hidden;
    const ok =
      tests.length >= 4 && tests.length <= MAX && samples >= 1 && samples <= 3 && hidden >= 3;
    if (!ok || hidden <= samples)
      ctx.addIssue({
        code: "custom",
        path: ["tests"],
        message:
          "Use 4 to 10 tests: 1 to 3 samples, and at least 3 hidden ones that outnumber them.",
      });
  });
type TestsForm = z.infer<typeof testsSchema>;
const solutionSchema = z.object({
  source: z
    .string()
    .min(1, "Write a solution first.")
    .refine((v) => bytes(v) <= 64 * 1024, "At most 64 KB."),
});
const mono = "font-mono lg:text-body-sm";

function Tests({ c, saved }: { c: CodingChallenge; saved: ChallengeTest[] }) {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const values = useMemo<TestsForm>(
    () => ({
      tests: saved.map(({ stdin, expected_stdout, hidden }) => ({
        stdin,
        expected_stdout,
        hidden,
      })),
    }),
    [saved],
  );
  const form = useForm<TestsForm>({
    resolver: zodResolver(testsSchema),
    values,
    resetOptions: { keepDirtyValues: true },
  });
  const { fields, append, remove } = useFieldArray({ control: form.control, name: "tests" });
  const rows = useWatch({ control: form.control, name: "tests" });
  const { errors, isDirty, isSubmitting } = form.formState;
  const save = form.handleSubmit(async (body) => {
    setError(null);
    try {
      const out = await api<ChallengeTest[]>(`/admin/coding-challenges/${c.id}/tests`, {
        method: "PUT",
        body,
      });
      form.reset(body);
      qc.setQueryData(keys.tests(c.id), out);
      await qc.invalidateQueries({ queryKey: keys.challenges });
      toast({ tone: "success", title: "Tests saved" });
    } catch (e) {
      setError(message(e));
    }
  });
  const setProblem = errors.tests?.root?.message ?? errors.tests?.message;
  return (
    <section aria-labelledby="tests-title">
      <h3 id="tests-title" className="text-body font-semibold text-text">
        Tests
      </h3>
      <p className="mt-1 text-body-sm text-text-muted">
        Developers see the samples. Hidden tests decide whether a solution really works and are
        never shown to anyone but admins.
      </p>
      <form onSubmit={(e) => void save(e)} noValidate>
        <fieldset disabled={c.locked} className="min-w-0">
          <legend className="sr-only">Tests of {c.title}</legend>
          <ol className="mt-3 flex flex-col gap-3">
            {fields.map((f, i) => (
              <li key={f.id} className="rounded-lg border border-border p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-body-sm font-medium text-text">Test {i + 1}</span>
                  <span className="flex items-center gap-3">
                    <Controller
                      control={form.control}
                      name={`tests.${i}.hidden`}
                      render={({ field }) => (
                        <Switch
                          label={rows[i]?.hidden ? "Hidden" : "Sample"}
                          aria-label={`Test ${String(i + 1)} is hidden`}
                          checked={field.value}
                          disabled={c.locked}
                          onCheckedChange={field.onChange}
                        />
                      )}
                    />
                    {c.locked ? null : (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="min-h-11 lg:min-h-9"
                        aria-label={`Remove test ${String(i + 1)}`}
                        onClick={() => {
                          remove(i);
                        }}
                      >
                        Remove
                      </Button>
                    )}
                  </span>
                </div>
                <div className="mt-2 grid gap-3 sm:grid-cols-2">
                  <FormField label="Input" error={errors.tests?.[i]?.stdin?.message}>
                    {(a11y) => (
                      <Textarea
                        {...a11y}
                        {...form.register(`tests.${i}.stdin`)}
                        rows={3}
                        spellCheck={false}
                        className={mono}
                      />
                    )}
                  </FormField>
                  <FormField
                    label="Expected output"
                    error={errors.tests?.[i]?.expected_stdout?.message}
                  >
                    {(a11y) => (
                      <Textarea
                        {...a11y}
                        {...form.register(`tests.${i}.expected_stdout`)}
                        rows={3}
                        spellCheck={false}
                        className={mono}
                      />
                    )}
                  </FormField>
                </div>
              </li>
            ))}
          </ol>
        </fieldset>
        {setProblem ? (
          <p role="alert" className="mt-3 text-body-sm font-medium text-danger">
            {setProblem}
          </p>
        ) : null}
        {error ? (
          <Alert tone="danger" title="Tests not saved" className="mt-3">
            {error}
          </Alert>
        ) : null}
        {c.locked ? null : (
          <div className="mt-3 flex flex-wrap gap-2">
            <Button
              variant="outline"
              disabled={fields.length >= MAX}
              onClick={() => {
                append({ stdin: "", expected_stdout: "", hidden: fields.length > 1 });
              }}
            >
              Add test
            </Button>
            <Button type="submit" variant="outline" disabled={!isDirty} loading={isSubmitting}>
              Save tests
            </Button>
          </div>
        )}
      </form>
    </section>
  );
}

function LastCheck({ check }: { check: ChallengeVerification }) {
  const title = {
    PASSED: "The solution passed every test",
    FAILED: "The solution failed some tests",
    COMPILE_ERROR: "The solution didn’t compile",
    ERROR: "The code runner didn’t answer. Try again soon.",
  }[check.status];
  return (
    <Alert tone={check.status === "PASSED" ? "success" : "warning"} title={title} className="mt-3">
      <span data-volatile="">Checked {formatDateTime(check.at)}.</span>
      {check.compile_output ? (
        <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-caption">
          {check.compile_output}
        </pre>
      ) : null}
      {check.tests.length ? (
        <ul className="mt-2 flex flex-col gap-1">
          {check.tests.map((t) => (
            <li key={t.position}>
              Test {t.position}: {VERDICT[t.verdict]}
              {t.time_ms === null ? "" : `, ${String(t.time_ms)} ms`}
              {t.memory_kb === null ? "" : `, ${String(t.memory_kb)} KB`}
            </li>
          ))}
        </ul>
      ) : null}
    </Alert>
  );
}

function Solution({ c, saved }: { c: CodingChallenge; saved: ChallengeSolution }) {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const values = useMemo(() => ({ source: saved.source }), [saved.source]);
  const form = useForm<{ source: string }>({
    resolver: zodResolver(solutionSchema),
    values,
    resetOptions: { keepDirtyValues: true },
  });
  const { errors, isDirty, isSubmitting } = form.formState;
  const job = useQuery({
    queryKey: ["jobs", jobId],
    enabled: jobId !== null,
    queryFn: () => api<JobOut>(`/jobs/${jobId ?? ""}`),
    refetchInterval: POLL_MS,
  });
  const status = jobId ? job.data?.status : undefined;
  useEffect(() => {
    if (!status || status === "QUEUED" || status === "RUNNING") return;
    setJobId(null);
    if (status !== "SUCCEEDED") setError("The check didn’t finish. Verify again.");
    void qc.invalidateQueries({ queryKey: keys.challenges });
  }, [status, qc]);
  const save = form.handleSubmit(async (body) => {
    setError(null);
    try {
      const out = await api<ChallengeSolution>(`/admin/coding-challenges/${c.id}/solution`, {
        method: "PUT",
        body,
      });
      form.reset(body);
      qc.setQueryData(keys.solution(c.id), out);
      await qc.invalidateQueries({ queryKey: keys.challenges });
      toast({ tone: "success", title: "Solution saved" });
    } catch (e) {
      setError(message(e));
    }
  });
  const verify = () => {
    setError(null);
    setAsking(true);
    api<{ job_id: string }>(`/admin/coding-challenges/${c.id}/verify`, { method: "POST" })
      .then((r) => {
        setJobId(r.job_id);
      })
      .catch((e: unknown) => {
        setError(message(e));
      })
      .finally(() => {
        setAsking(false);
      });
  };
  const running = asking || jobId !== null;
  return (
    <section aria-labelledby="solution-title">
      <h3
        id="solution-title"
        className="flex flex-wrap items-center gap-2 text-body font-semibold text-text"
      >
        Reference solution
        {saved.verified ? <Badge tone="success">Verified</Badge> : null}
      </h3>
      <p className="mt-1 text-body-sm text-text-muted">
        Verifying runs it against every saved test. It also proves the expected outputs are right.
      </p>
      <form onSubmit={(e) => void save(e)} noValidate className="mt-3">
        <FormField label="Solution code" error={errors.source?.message}>
          {(a11y) => (
            <Textarea
              {...a11y}
              {...form.register("source")}
              rows={10}
              disabled={c.locked}
              spellCheck={false}
              className={mono}
            />
          )}
        </FormField>
        {error ? (
          <Alert tone="danger" title="That didn’t work" className="mt-3">
            {error}
          </Alert>
        ) : null}
        <p aria-live="polite" className="text-body-sm text-text-muted">
          {running ? "Running the solution against every test…" : ""}
        </p>
        {!running && saved.last_check ? <LastCheck check={saved.last_check} /> : null}
        <div className="mt-3 flex flex-wrap gap-2">
          {c.locked ? null : (
            <Button type="submit" variant="outline" disabled={!isDirty} loading={isSubmitting}>
              Save solution
            </Button>
          )}
          <Button
            disabled={isDirty || !c.has_solution || !c.hidden}
            loading={running}
            onClick={verify}
          >
            Verify solution
          </Button>
        </div>
      </form>
    </section>
  );
}

function Panels({ c }: { c: CodingChallenge }) {
  const url = `/admin/coding-challenges/${c.id}`;
  const tests = useQuery({
    queryKey: keys.tests(c.id),
    queryFn: () => api<ChallengeTest[]>(`${url}/tests`),
  });
  const solution = useQuery({
    queryKey: keys.solution(c.id),
    queryFn: () => api<ChallengeSolution>(`${url}/solution`),
  });
  const failed = tests.error ?? solution.error;
  if (failed)
    return (
      <ErrorState
        requestId={failed instanceof ApiError ? failed.requestId : null}
        onRetry={() => {
          void tests.refetch();
          void solution.refetch();
        }}
      />
    );
  if (!tests.data || !solution.data) return <Skeleton className="h-64" />;
  return (
    <div className="flex flex-col gap-8">
      {c.locked ? (
        <Alert tone="info" title="Read-only for now">
          {c.active
            ? "Deactivate the challenge to change its tests or solution. A score must always mean the same tests."
            : "A developer’s session on it isn’t finished yet."}
        </Alert>
      ) : null}
      <Tests c={c} saved={tests.data} />
      <Solution c={c} saved={solution.data} />
    </div>
  );
}

export function TestsDialog({ c }: { c: CodingChallenge }) {
  return (
    <Dialog
      size="lg"
      title={`Tests and solution for “${c.title}”`}
      trigger={
        <Button
          variant="ghost"
          size="sm"
          className="min-h-11 lg:min-h-9"
          aria-label={`Tests and solution for ${c.title}`}
        >
          Tests and solution
        </Button>
      }
    >
      <Panels c={c} />
    </Dialog>
  );
}
