/**
 * Policies for admins (screen 57; §25.4.1, D369). Every version of each document with its dates,
 * legal review and how many people accepted it. A draft is copied from the latest version, edited
 * section by section, previewed as people will see it, and published with an authenticator code;
 * a published version is read-only, and its legal review is recorded once.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";
import { ReasonDialog } from "@/components/ReasonDialog";
import { StepUpField, useStepUp } from "@/components/StepUp";
import { Button, IconButton } from "@/components/ui/Button";
import { RadioGroup } from "@/components/ui/Choice";
import { Badge, Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Tabs } from "@/components/ui/Disclosure";
import { Alert, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { Field, FormField, Input, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { POLICIES, POLICY_KINDS, type PolicyBlock, type PolicyKind } from "@/features/policies/api";
import { PolicyDocument, sectionTitle } from "@/features/policies/PolicyDocument";
import { formatCount, formatDate, formatDateTime } from "@/lib/format";
import { BLOCK_LABELS, fromDraft, sectionProblem, toDraft, type DraftSection } from "./blocks";

type Row = components["schemas"]["AdminPolicyRow"];
type Full = components["schemas"]["AdminPolicyOut"];
type Listing = components["schemas"]["AdminPolicyList"];

const keys = {
  all: ["admin-policies"] as const,
  one: (id: string) => ["admin-policies", id] as const,
};
const useListing = () =>
  useQuery({ queryKey: keys.all, queryFn: () => api<Listing>("/admin/policies") });

function StatusBadge({ row }: { row: Row }) {
  if (row.status === "DRAFT") return <Badge tone="warning">Draft</Badge>;
  if (row.current) return <Badge tone="success">Current</Badge>;
  if (row.effective_at && new Date(row.effective_at) > new Date())
    return <Badge tone="info">Scheduled</Badge>;
  return <Badge>Replaced</Badge>;
}

export function PolicyList() {
  const q = useListing();
  return (
    <>
      <PageHeader
        title="Policies"
        description="The documents everyone accepts. A published version never changes; a change is a new version."
      />
      {q.isPending ? (
        <div className="space-y-6" role="status" aria-label="Loading policies">
          <Skeleton className="h-44" />
          <Skeleton className="h-44" />
        </div>
      ) : q.isError ? (
        <Card>
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      ) : (
        <div className="space-y-6">
          {POLICY_KINDS.map((kind) => (
            <KindCard key={kind} kind={kind} rows={q.data.items.filter((r) => r.kind === kind)} />
          ))}
        </div>
      )}
    </>
  );
}

function KindCard({ kind, rows }: { kind: PolicyKind; rows: Row[] }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const draft = rows.find((r) => r.status === "DRAFT");
  const start = useMutation({
    mutationFn: () => api<Full>("/admin/policies", { method: "POST", body: { kind } }),
    onSuccess: (doc) => {
      qc.setQueryData(keys.one(doc.id), doc);
      void qc.invalidateQueries({ queryKey: keys.all, exact: true });
      void navigate(`/admin/policies/${doc.id}`);
    },
    meta: { inlineErrors: true },
  });
  return (
    <Card>
      <CardHeader
        title={POLICIES[kind].name}
        action={
          draft ? null : (
            <Button
              variant="outline"
              size="sm"
              loading={start.isPending}
              onClick={() => {
                start.mutate();
              }}
            >
              Start a draft
            </Button>
          )
        }
      />
      {start.isError ? (
        <div className="px-5 pt-3">
          <Alert tone="danger">{start.error.message}</Alert>
        </div>
      ) : null}
      <ul className="mt-3 divide-y divide-border border-t border-border">
        {rows.map((r) => (
          <li key={r.id} className="px-5 py-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <Link
                to={`/admin/policies/${r.id}`}
                className="inline-flex min-h-11 items-center text-body-sm font-medium text-primary"
                aria-label={`${POLICIES[kind].name}, version ${String(r.version)}`}
              >
                Version {r.version}
              </Link>
              <StatusBadge row={r} />
              {r.status === "PUBLISHED" && r.legal_review === "PENDING" ? (
                <Badge tone="warning">Legal review pending</Badge>
              ) : null}
              <span className="text-body-sm text-text-muted" data-volatile="">
                {r.effective_at
                  ? `In effect from ${formatDate(r.effective_at)}`
                  : `Saved ${formatDateTime(r.updated_at)}`}
              </span>
              {r.status === "PUBLISHED" ? (
                <span className="text-body-sm tabular text-text-muted" data-volatile="">
                  Accepted by {formatCount(r.accepted_count)}
                </span>
              ) : null}
            </div>
            {r.summary_of_changes ? (
              <p className="text-body-sm text-text-muted">{r.summary_of_changes}</p>
            ) : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function PolicyVersionPage() {
  const { documentId = "" } = useParams();
  const q = useQuery({
    queryKey: keys.one(documentId),
    queryFn: () => api<Full>(`/admin/policies/${encodeURIComponent(documentId)}`),
    // An open draft keeps the text being typed: only a save or a reload replaces it.
    refetchOnWindowFocus: false,
  });
  if (q.isPending)
    return (
      <div role="status" aria-label="Loading the version" className="space-y-4">
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-96" />
      </div>
    );
  if (q.isError)
    return (
      <Card>
        <ErrorState
          {...(q.error instanceof ApiError && q.error.status === 404
            ? { title: "This version doesn’t exist", description: "Go back to the policies." }
            : {})}
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  return q.data.status === "DRAFT" ? (
    <DraftEditor key={q.data.updated_at} doc={q.data} />
  ) : (
    <Published doc={q.data} />
  );
}

function crumbs(doc: Full) {
  return (
    <Breadcrumbs
      items={[
        { label: "Policies", to: "/admin/policies" },
        { label: `Version ${String(doc.version)}` },
      ]}
    />
  );
}

function Published({ doc }: { doc: Full }) {
  const qc = useQueryClient();
  return (
    <>
      <PageHeader
        breadcrumbs={crumbs(doc)}
        title={`${POLICIES[doc.kind].name}, version ${String(doc.version)}`}
        description={
          doc.effective_at ? `In effect from ${formatDateTime(doc.effective_at)}` : undefined
        }
        action={
          doc.legal_review === "PENDING" ? (
            <ReasonDialog
              trigger={<Button variant="outline">Record the legal review</Button>}
              title="Record the legal review"
              description="Name the lawyer who reviewed this version and the date. It is recorded once and can’t be changed. The banner on the public page goes away."
              label="Who reviewed it, and when"
              actionLabel="Record the review"
              max={1000}
              stepUp
              onSubmit={async (note) => {
                const saved = await api<Full>(`/admin/policies/${doc.id}/legal-review`, {
                  method: "POST",
                  body: { note },
                });
                qc.setQueryData(keys.one(doc.id), saved);
                await qc.invalidateQueries({ queryKey: keys.all, exact: true });
                toast({ tone: "success", title: "Legal review recorded" });
              }}
            />
          ) : null
        }
      />
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <StatusBadge row={doc} />
          <Badge tone={doc.legal_review === "REVIEWED" ? "success" : "warning"}>
            {doc.legal_review === "REVIEWED" ? "Legal review recorded" : "Legal review pending"}
          </Badge>
          <span className="text-body-sm text-text-muted">
            {doc.material ? "People have to accept it" : "Minor change, no new acceptance"}
          </span>
        </div>
        {doc.legal_review_note ? (
          <p className="text-body-sm text-text-muted">{doc.legal_review_note}</p>
        ) : null}
        <Card className="p-5 sm:p-8">
          <PolicyDocument sections={doc.sections} />
        </Card>
      </div>
    </>
  );
}

function DraftEditor({ doc }: { doc: Full }) {
  const qc = useQueryClient();
  const [title, setTitle] = useState(doc.title);
  const [summary, setSummary] = useState(doc.summary_of_changes);
  const [sections, setSections] = useState(() => toDraft(doc.sections));
  const [at, setAt] = useState(0);
  const [tab, setTab] = useState("edit");
  const [stale, setStale] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const problems = sections.map((s) => sectionProblem(s, sections));
  const firstProblem = problems.findIndex(Boolean);
  const dirty =
    title !== doc.title ||
    summary !== doc.summary_of_changes ||
    JSON.stringify(sections) !== JSON.stringify(toDraft(doc.sections));

  const save = useMutation({
    meta: { inlineErrors: true },
    mutationFn: () =>
      api<Full>(`/admin/policies/${doc.id}`, {
        method: "PATCH",
        body: {
          title: title.trim(),
          summary_of_changes: summary.trim(),
          sections: fromDraft(sections),
          updated_at: doc.updated_at,
        },
      }),
    onSuccess: (saved) => {
      qc.setQueryData(keys.one(doc.id), saved);
      void qc.invalidateQueries({ queryKey: keys.all, exact: true });
      toast({ tone: "success", title: "Draft saved" });
    },
    onError: (e) => {
      if (e instanceof ApiError && e.code === "VERSION_CONFLICT") setStale(true);
      else setError(e.message);
    },
  });
  const change = (index: number, next: Partial<DraftSection>) => {
    setSections((list) => list.map((s, i) => (i === index ? { ...s, ...next } : s)));
  };
  const section = sections[at];

  return (
    <>
      <PageHeader
        breadcrumbs={crumbs(doc)}
        title={`${POLICIES[doc.kind].name}, version ${String(doc.version)} (draft)`}
        description="Only admins see a draft. Save it, check the preview, then publish."
        action={<PublishDialog doc={doc} disabled={dirty || !doc.summary_of_changes} />}
      />
      <div className="space-y-4">
        {stale ? (
          <Alert tone="warning" title="Another admin saved this draft first">
            <span className="flex flex-wrap items-center gap-3">
              Your changes weren’t saved. Copy what you need, then load their version.
              <Button
                size="sm"
                variant="outline"
                onClick={() => void qc.invalidateQueries({ queryKey: keys.one(doc.id) })}
              >
                Load their version
              </Button>
            </span>
          </Alert>
        ) : null}
        {error ? <Alert tone="danger">{error}</Alert> : null}
        <Card className="space-y-4 p-5">
          <Field
            label="Title"
            maxLength={200}
            value={title}
            onChange={(e) => {
              setTitle(e.target.value);
            }}
          />
          <FormField
            label="What changed"
            hint="People read this in the notice and before they accept. Needed to publish."
          >
            <Textarea
              rows={2}
              maxLength={1000}
              value={summary}
              onChange={(e) => {
                setSummary(e.target.value);
              }}
            />
          </FormField>
        </Card>
        <Tabs
          label="Draft"
          value={tab}
          onValueChange={setTab}
          items={[
            {
              value: "edit",
              label: "Edit",
              content: (
                <Card className="mt-4 space-y-5 p-5">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
                    <FormField label="Section" className="min-w-0 flex-1">
                      <Select
                        value={String(at)}
                        onChange={(v) => {
                          setAt(Number(v));
                        }}
                        options={sections.map((s, i) => ({
                          value: String(i),
                          label: `${sectionTitle(s) || "New section"}${problems[i] ? " (to fix)" : ""}`,
                        }))}
                      />
                    </FormField>
                    <Button
                      variant="outline"
                      disabled={sections.length >= 200}
                      onClick={() => {
                        const added = { id: "", heading: "", blocks: [{ type: "p", text: "" }] };
                        setSections((list) => [
                          ...list.slice(0, at + 1),
                          added as DraftSection,
                          ...list.slice(at + 1),
                        ]);
                        setAt(at + 1);
                      }}
                    >
                      <Plus className="size-4" aria-hidden="true" />
                      Add a section after this
                    </Button>
                  </div>
                  {section ? (
                    <SectionEditor
                      key={at}
                      section={section}
                      problem={problems[at] ?? null}
                      onChange={(next) => {
                        change(at, next);
                      }}
                      onRemove={
                        sections.length > 1
                          ? () => {
                              setSections((list) => list.filter((_, i) => i !== at));
                              setAt(Math.max(0, at - 1));
                            }
                          : null
                      }
                    />
                  ) : null}
                </Card>
              ),
            },
            {
              value: "preview",
              label: "Preview",
              content: (
                <Card className="mt-4 p-5 sm:p-8">
                  {firstProblem >= 0 ? (
                    <Alert tone="warning">Fix the marked sections to see the preview.</Alert>
                  ) : (
                    <PolicyDocument sections={fromDraft(sections)} />
                  )}
                </Card>
              ),
            },
          ]}
        />
        <div className="sticky bottom-0 flex flex-wrap items-center gap-3 border-t border-border bg-bg py-3">
          <Button
            variant={dirty ? "primary" : "outline"}
            loading={save.isPending}
            disabled={!dirty}
            onClick={() => {
              setError(null);
              if (firstProblem >= 0) {
                setTab("edit");
                setAt(firstProblem);
                setError(problems[firstProblem] ?? null);
              } else save.mutate();
            }}
          >
            Save draft
          </Button>
          <span className="text-body-sm text-text-muted" role="status">
            {dirty ? "You have unsaved changes." : "Saved."}
          </span>
        </div>
      </div>
    </>
  );
}

function SectionEditor({
  section,
  problem,
  onChange,
  onRemove,
}: {
  section: DraftSection;
  problem: string | null;
  onChange: (next: Partial<DraftSection>) => void;
  onRemove: (() => void) | null;
}) {
  const setBlock = (index: number, next: Partial<DraftSection["blocks"][number]>) => {
    onChange({ blocks: section.blocks.map((b, i) => (i === index ? { ...b, ...next } : b)) });
  };
  return (
    <div className="space-y-5">
      {problem ? <Alert tone="warning">{problem}</Alert> : null}
      <div className="grid gap-4 sm:grid-cols-[7rem_minmax(0,1fr)]">
        <Field
          label="Number"
          hint="5 or 5.3"
          maxLength={20}
          value={section.id}
          onChange={(e) => {
            onChange({ id: e.target.value });
          }}
        />
        <Field
          label="Heading"
          maxLength={200}
          value={section.heading}
          onChange={(e) => {
            onChange({ heading: e.target.value });
          }}
        />
      </div>
      <ol className="space-y-4" aria-label="Blocks">
        {section.blocks.map((block, i) => (
          <li key={i} className="space-y-3 rounded-md border border-border p-4">
            <div className="flex items-end gap-3">
              <FormField label={`Block ${String(i + 1)}`} className="min-w-0 flex-1 sm:max-w-56">
                <Select
                  value={block.type}
                  onChange={(v) => {
                    setBlock(i, { type: v as PolicyBlock["type"] });
                  }}
                  options={Object.entries(BLOCK_LABELS).map(([value, label]) => ({ value, label }))}
                />
              </FormField>
              <IconButton
                aria-label={`Remove block ${String(i + 1)}`}
                onClick={() => {
                  onChange({ blocks: section.blocks.filter((_, k) => k !== i) });
                }}
              >
                <Trash2 className="size-5" aria-hidden="true" />
              </IconButton>
            </div>
            <FormField
              label="Text"
              hint={
                block.type === "table"
                  ? "One row per line, cells split by |. The first line holds the headings."
                  : block.type === "ul" || block.type === "ol"
                    ? "One item per line."
                    : undefined
              }
            >
              <Textarea
                rows={block.type === "p" || block.type === "note" ? 4 : 6}
                value={block.text}
                onChange={(e) => {
                  setBlock(i, { text: e.target.value });
                }}
              />
            </FormField>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-3">
        <Button
          variant="outline"
          disabled={section.blocks.length >= 50}
          onClick={() => {
            onChange({ blocks: [...section.blocks, { type: "p", text: "" }] });
          }}
        >
          <Plus className="size-4" aria-hidden="true" />
          Add a block
        </Button>
        {onRemove ? (
          <Button variant="ghost" onClick={onRemove}>
            Remove this section
          </Button>
        ) : null}
      </div>
    </div>
  );
}

/** Midnight in Dhaka of a `YYYY-MM-DD` value. */
export const dhakaMidnight = (day: string) => `${day}T00:00:00+06:00`;
const dayFrom = (days: number) =>
  new Date(Date.now() + days * 86_400_000).toLocaleDateString("en-CA", { timeZone: "Asia/Dhaka" });

function PublishDialog({ doc, disabled }: { doc: Full; disabled: boolean }) {
  const qc = useQueryClient();
  const listing = useListing();
  const notice = listing.data?.min_notice_days ?? 14;
  const [open, setOpen] = useState(false);
  const [material, setMaterial] = useState("yes");
  // One more day than the notice, because the day starts at midnight.
  const earliest = dayFrom(material === "yes" ? notice + 1 : 1);
  const [day, setDay] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const step = useStepUp();
  const chosen = day || earliest;
  const publish = async () => {
    const saved = await api<Full>(`/admin/policies/${doc.id}/publish`, {
      method: "POST",
      body: { material: material === "yes", effective_at: dhakaMidnight(chosen) },
    });
    qc.setQueryData(keys.one(doc.id), saved);
    await qc.invalidateQueries({ queryKey: keys.all, exact: true });
    await qc.invalidateQueries({ queryKey: ["policies"] });
    toast({ tone: "success", title: "Published", description: "Everyone is being told now." });
  };
  const go = () => {
    setBusy(true);
    setError(null);
    (step.needed ? step.confirm() : step.run(publish))
      .then((went) => {
        if (went) setOpen(false);
      })
      .catch((e: unknown) => {
        if (step.needed && e instanceof ApiError && e.status === 401) return;
        setError(
          e instanceof ApiError
            ? (Object.values(e.fields)[0] ?? e.message)
            : "That didn’t work. Try again.",
        );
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
        if (!o) {
          setError(null);
          step.reset();
        }
      }}
      trigger={
        <Button
          disabled={disabled}
          title={disabled ? "Save the draft with a summary first" : undefined}
        >
          Publish
        </Button>
      }
      title={`Publish version ${String(doc.version)}`}
      description="A published version can’t be changed or taken back. Everyone active gets a notification."
      footer={
        <>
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
            disabled={chosen < earliest || (step.needed && !/^\d{6}$/.test(step.code))}
            onClick={go}
          >
            {step.needed ? "Confirm and publish" : "Publish"}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        {error ? (
          <Alert tone="danger" title="Not published">
            {error}
          </Alert>
        ) : null}
        <RadioGroup
          legend="How big is the change?"
          value={material}
          onValueChange={(v) => {
            setMaterial(v);
            setDay("");
          }}
          options={[
            {
              value: "yes",
              label: "Rights or duties change",
              description: `At least ${String(notice)} days’ notice, by email too. People accept it again before they go on working.`,
            },
            {
              value: "no",
              label: "Minor change",
              description: "A notification only. Earlier acceptances still count.",
            },
          ]}
        />
        <FormField
          label="In effect from"
          hint={`The day starts at midnight in Dhaka. Earliest: ${formatDate(dhakaMidnight(earliest))}.`}
          error={chosen < earliest ? "Choose a later day." : undefined}
        >
          <Input
            type="date"
            min={earliest}
            value={chosen}
            onChange={(e) => {
              setDay(e.target.value);
            }}
          />
        </FormField>
        <StepUpField stepUp={step} />
      </div>
    </Dialog>
  );
}
