/**
 * Content (§13.5 screen 53; D281, D306). Skills: add one, rename it, turn it off (a skill is never
 * deleted: bids, profiles and questions point at it). Question bank: choose a CSV, check it (every
 * row's problems listed, nothing written), then import all rows at once as drafts that stay
 * inactive until approved; download the bank as CSV. Coding challenges: their metadata (running
 * them arrives in Phase 13, so none is active).
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, API_BASE, ApiError, upload } from "@/api/client";
import type { AdminSkill, CodingChallenge, ImportReport } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Switch } from "@/components/ui/Choice";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Tabs } from "@/components/ui/Disclosure";
import { Alert, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { Field, FormField, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";

const DOMAINS = [
  "FRONTEND",
  "BACKEND",
  "DATABASE",
  "MOBILE",
  "DESIGN",
  "TESTING",
  "DEVOPS",
  "DATA",
];
const domainLabel = (d: string) => d.charAt(0) + d.slice(1).toLowerCase();
const message = (e: unknown) =>
  e instanceof ApiError ? e.message : "That didn’t work. Try again.";

function useSkills() {
  return useQuery({
    queryKey: ["admin-skills"],
    queryFn: () => api<AdminSkill[]>("/admin/skills"),
  });
}

function AddSkill() {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [domain, setDomain] = useState("BACKEND");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = () => {
    setBusy(true);
    setError(null);
    api<AdminSkill>("/admin/skills", { method: "POST", body: { name: name.trim(), domain } })
      .then(async () => {
        await qc.invalidateQueries({ queryKey: ["admin-skills"] });
        toast({ tone: "success", title: "Skill added" });
        setOpen(false);
        setName("");
      })
      .catch((e: unknown) => {
        setError(message(e));
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) setError(null);
      }}
      trigger={<Button>Add skill</Button>}
      title="Add a skill"
      description="Developers can list it and clients can ask for it as soon as it is added."
      footer={
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Cancel
          </Button>
          <Button disabled={name.trim().length < 2} loading={busy} onClick={save}>
            Add skill
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        {error ? (
          <Alert tone="danger" title="Not added">
            {error}
          </Alert>
        ) : null}
        <Field
          label="Name"
          maxLength={60}
          value={name}
          onChange={(e) => {
            setName(e.target.value);
          }}
        />
        <FormField label="Domain">
          {(a11y) => (
            <Select
              {...a11y}
              value={domain}
              onChange={setDomain}
              options={DOMAINS.map((d) => ({ value: d, label: domainLabel(d) }))}
            />
          )}
        </FormField>
      </div>
    </Dialog>
  );
}

function SkillRow({ s }: { s: AdminSkill }) {
  const qc = useQueryClient();
  const [name, setName] = useState(s.name);
  const patch = (body: Record<string, unknown>, done: string) =>
    api<AdminSkill>(`/admin/skills/${s.id}`, { method: "PATCH", body })
      .then(async () => {
        await qc.invalidateQueries({ queryKey: ["admin-skills"] });
        toast({ tone: "success", title: done });
      })
      .catch((e: unknown) => {
        toast({ tone: "danger", title: "Not saved", description: message(e) });
      });
  return (
    <li className="flex flex-col gap-3 py-3 md:flex-row md:items-center md:justify-between">
      <div className="flex min-w-0 flex-1 items-end gap-2">
        <div className="min-w-0 flex-1 md:max-w-xs">
          <Field
            label={`Name of ${s.name}`}
            maxLength={60}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
            }}
          />
        </div>
        {name.trim() !== s.name && name.trim().length >= 2 ? (
          <Button
            variant="outline"
            onClick={() => void patch({ name: name.trim() }, "Skill renamed")}
          >
            Rename
          </Button>
        ) : null}
      </div>
      <span className="text-caption text-text-muted">
        {domainLabel(s.domain)}, {s.questions} questions, {s.developers} developers
      </span>
      <Switch
        label={s.active ? "In use" : "Turned off"}
        checked={s.active}
        onCheckedChange={(on) =>
          void patch({ active: on }, on ? "Skill turned on" : "Skill turned off")
        }
      />
    </li>
  );
}

function Skills() {
  const q = useSkills();
  return (
    <Card className="mt-4">
      <CardHeader
        title="Skills"
        description="Turning a skill off hides it from new profiles and projects; nothing that uses it changes."
        action={<AddSkill />}
      />
      {q.isPending ? (
        <Skeleton className="m-5 h-40" />
      ) : q.isError ? (
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {q.data.map((s) => (
            <SkillRow key={`${s.id}-${s.name}`} s={s} />
          ))}
        </ul>
      )}
    </Card>
  );
}

function QuestionImport() {
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (path: string) => {
    if (!file) return;
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.append("file", file);
    try {
      const out = await upload<ImportReport>(path, form);
      setReport(out);
      if (out.imported) {
        toast({
          tone: "success",
          title: `${String(out.imported)} questions imported`,
          description: "They are drafts until approved.",
        });
        setFile(null);
      }
    } catch (e) {
      const nested =
        e instanceof ApiError ? (e.details.report as ImportReport | undefined) : undefined;
      if (nested) setReport(nested);
      else setError(message(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="mt-4">
      <CardHeader
        title="Import questions"
        description="A UTF-8 CSV of up to 500 rows (1 MB): skill, competency, difficulty (1–3), text, option_a to option_d, correct (A–D), explanation, code_snippet. All rows or none."
        action={
          <Button asChild variant="outline">
            <a href={`${API_BASE}/admin/question-bank.csv`} download>
              Download the bank
            </a>
          </Button>
        }
      />
      <div className="flex flex-col gap-4 px-5 pb-5">
        <FormField label="CSV file">
          {(a11y) => (
            <input
              {...a11y}
              type="file"
              accept=".csv,text/csv"
              className="block min-h-11 text-body-sm text-text file:mr-3 file:min-h-11 file:rounded-md file:border file:border-border file:bg-surface file:px-3 file:text-text"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setReport(null);
              }}
            />
          )}
        </FormField>
        {error ? (
          <Alert tone="danger" title="Not checked">
            {error}
          </Alert>
        ) : null}
        {report && !report.imported ? (
          report.ok ? (
            <Alert tone="success" title={`All ${String(report.rows)} rows are fine`}>
              Import them when you’re ready.
            </Alert>
          ) : (
            <Alert
              tone="warning"
              title={`${String(report.problems.length)} of ${String(report.rows)} rows need fixing`}
            >
              <ul className="mt-1 list-disc pl-5">
                {report.problems.slice(0, 50).map((p) => (
                  <li key={p.row}>
                    Line {p.row}: {p.errors.join("; ")}
                  </li>
                ))}
              </ul>
            </Alert>
          )
        ) : null}
        <div className="flex flex-col gap-2 sm:flex-row">
          <Button
            variant="outline"
            disabled={!file}
            loading={busy && !report}
            onClick={() => void send("/admin/question-bank/import/preview")}
          >
            Check the file
          </Button>
          <Button
            disabled={!file || !report?.ok}
            loading={busy && Boolean(report)}
            onClick={() => void send("/admin/question-bank/import")}
          >
            Import questions
          </Button>
        </div>
      </div>
    </Card>
  );
}

function ChallengeDialog({ skills, c }: { skills: AdminSkill[]; c?: CodingChallenge }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState(c?.title ?? "");
  const [statement, setStatement] = useState(c?.statement_md ?? "");
  const [skill, setSkill] = useState(c?.skill_id ?? skills[0]?.id ?? "");
  const [language, setLanguage] = useState(String(c?.language_id ?? 71));
  const [timeMs, setTimeMs] = useState(String(c?.time_limit_ms ?? 2000));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = () => {
    setBusy(true);
    setError(null);
    const body = {
      title: title.trim(),
      statement_md: statement,
      language_id: Number(language),
      time_limit_ms: Number(timeMs),
    };
    const call = c
      ? api(`/admin/coding-challenges/${c.id}`, { method: "PATCH", body })
      : api("/admin/coding-challenges", { method: "POST", body: { ...body, skill_id: skill } });
    call
      .then(async () => {
        await qc.invalidateQueries({ queryKey: ["admin-challenges"] });
        toast({ tone: "success", title: c ? "Challenge saved" : "Challenge added" });
        setOpen(false);
      })
      .catch((e: unknown) => {
        setError(message(e));
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) setError(null);
      }}
      trigger={
        c ? (
          <Button variant="ghost" size="sm" className="min-h-11 lg:min-h-9">
            Edit
          </Button>
        ) : (
          <Button>Add challenge</Button>
        )
      }
      title={c ? `Edit “${c.title}”` : "Add a coding challenge"}
      description="Metadata only: running challenges arrives in Phase 13, so it stays inactive."
      footer={
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Cancel
          </Button>
          <Button
            loading={busy}
            disabled={title.trim().length < 3 || statement.length < 20}
            onClick={save}
          >
            {c ? "Save challenge" : "Add challenge"}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        {error ? (
          <Alert tone="danger" title="Not saved">
            {error}
          </Alert>
        ) : null}
        {c ? null : (
          <FormField label="Skill">
            {(a11y) => (
              <Select
                {...a11y}
                value={skill}
                onChange={setSkill}
                options={skills.map((s) => ({ value: s.id, label: s.name }))}
              />
            )}
          </FormField>
        )}
        <Field
          label="Title"
          maxLength={200}
          value={title}
          onChange={(e) => {
            setTitle(e.target.value);
          }}
        />
        <FormField label="Statement" hint="Markdown, 20 to 20,000 characters.">
          {(a11y) => (
            <Textarea
              {...a11y}
              rows={6}
              maxLength={20000}
              value={statement}
              onChange={(e) => {
                setStatement(e.target.value);
              }}
            />
          )}
        </FormField>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="Language id (Judge0)"
            inputMode="numeric"
            value={language}
            onChange={(e) => {
              setLanguage(e.target.value);
            }}
          />
          <Field
            label="Time limit (ms)"
            inputMode="numeric"
            value={timeMs}
            onChange={(e) => {
              setTimeMs(e.target.value);
            }}
          />
        </div>
      </div>
    </Dialog>
  );
}

function Challenges() {
  const skills = useSkills();
  const q = useQuery({
    queryKey: ["admin-challenges"],
    queryFn: () => api<CodingChallenge[]>("/admin/coding-challenges"),
  });
  return (
    <Card className="mt-4">
      <CardHeader
        title="Coding challenges"
        description="Running challenges arrives in Phase 13; until then they are prepared here and stay inactive."
        action={skills.data?.length ? <ChallengeDialog skills={skills.data} /> : null}
      />
      {q.isPending ? (
        <Skeleton className="m-5 h-24" />
      ) : q.isError ? (
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      ) : q.data.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">No challenges yet.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {q.data.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="text-body-sm text-text">
                {c.title} <span className="text-text-muted">({c.skill})</span>
              </span>
              <span className="flex items-center gap-2">
                <Badge tone="neutral">Inactive</Badge>
                {skills.data ? <ChallengeDialog skills={skills.data} c={c} /> : null}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function AdminContent() {
  const [tab, setTab] = useState("skills");
  return (
    <>
      <PageHeader title="Content" description="Skills, the question bank and coding challenges." />
      <Tabs
        label="Content"
        value={tab}
        onValueChange={setTab}
        items={[
          { value: "skills", label: "Skills", content: <Skills /> },
          { value: "questions", label: "Question bank", content: <QuestionImport /> },
          { value: "challenges", label: "Coding challenges", content: <Challenges /> },
        ]}
      />
    </>
  );
}
