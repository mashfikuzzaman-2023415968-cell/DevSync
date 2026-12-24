/**
 * Platform settings (§6.2, §13.5 screen 54; D277). The form is built from the JSON Schema the
 * server validates with (`fields_schema`): a group list (a select on phones), one group's fields
 * at a time with their limits and descriptions, a marker on groups with changes or errors.
 * Decimals stay text (the stored document keeps them as strings), integers are numbers, switches
 * for yes/no, a select for a fixed list, JSON for lists (rate-limit rules, triples). "Save
 * changes" asks for a reason and an authenticator code and sends the version that was edited
 * (If-Match): if another admin saved first, the page says so and offers to reload. History lists
 * versions; each can be compared with the one before it.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api, ApiError } from "@/api/client";
import type { SettingsDiff, SettingsHistory, SettingsView } from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { Switch } from "@/components/ui/Choice";
import { Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Tabs } from "@/components/ui/Disclosure";
import { Alert, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FormField, Input, Textarea } from "@/components/ui/Field";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";

type Json = null | boolean | number | string | Json[] | { [k: string]: Json };
type Doc = Record<string, Record<string, Json>>;
interface Prop {
  type?: string;
  title?: string;
  description?: string;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  enum?: string[];
  anyOf?: Prop[];
  $ref?: string;
}
interface Schema {
  properties: Record<string, Prop>;
  $defs: Record<string, { description?: string; properties: Record<string, Prop> }>;
}

const keys = {
  current: ["admin-settings"] as const,
  history: ["admin-settings", "history"] as const,
  diff: (a: number, b: number) => ["admin-settings", "diff", a, b] as const,
};

/** The groups in words; a group not listed shows its key. */
export const GROUP_LABELS: Record<string, string> = {
  rep: "Reputation",
  newcomer: "Newcomers",
  filter: "Eligibility filter",
  pso: "Team search",
  exact: "Exact solver",
  fairness: "Fairness",
  fitness: "Team fitness",
  pay: "Payments",
  invite: "Invitations",
  split: "Payment splits",
  review: "Reviews",
  trust: "Reviewer trust",
  consistency: "Review consistency",
  alerts: "Alerts",
  bidding: "Bidding",
  algorithm: "Algorithm mode",
  captcha: "CAPTCHA",
  assessment: "Skill tests",
  ratelimit: "Rate limits",
  agreement: "Project agreements",
  client: "Client trust",
  dispute: "Disputes",
  sanction: "Sanctions",
  policy: "Policies",
  retention: "Record keeping",
  calendar: "Public holidays",
};
/** Groups whose changes act at the next reputation recalculation, not on the next request. */
const AT_RECALC = new Set(["rep", "trust", "consistency", "review"]);

type Kind = "integer" | "decimal" | "boolean" | "enum" | "text" | "json";

function kindOf(p: Prop): Kind {
  if (p.enum) return "enum";
  if (p.type === "integer") return "integer";
  if (p.type === "boolean") return "boolean";
  if (p.type === "number" || p.anyOf?.some((x) => x.type === "number")) return "decimal";
  if (p.type === "string") return "text";
  return "json";
}

function limits(p: Prop): string | null {
  const n = p.anyOf?.find((x) => x.type === "number") ?? p;
  const lo = n.minimum ?? n.exclusiveMinimum;
  const parts: string[] = [];
  if (lo !== undefined)
    parts.push(`${n.exclusiveMinimum !== undefined ? "above" : "from"} ${String(lo)}`);
  if (n.maximum !== undefined) parts.push(`up to ${String(n.maximum)}`);
  return parts.length ? parts.join(", ") : null;
}

function label(key: string, p: Prop): string {
  const t = p.title ?? key;
  return t.charAt(0).toUpperCase() + t.slice(1).toLowerCase();
}

/** The form keeps text for every input; this turns it back into the stored type. */
function toValue(kind: Kind, text: string, original: Json): Json {
  if (kind === "boolean") return text === "true";
  if (kind === "integer") return text.trim() === "" ? text : Number(text);
  if (kind === "json") return JSON.parse(text) as Json;
  if (kind === "decimal" && typeof original === "number") return Number(text);
  return text;
}

function toText(kind: Kind, v: Json): string {
  if (kind === "json") return JSON.stringify(v);
  if (v === null) return "";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function useSettings() {
  return useQuery({ queryKey: keys.current, queryFn: () => api<SettingsView>("/admin/settings") });
}

export default function AdminSettings() {
  const q = useSettings();
  const [tab, setTab] = useState("edit");
  return (
    <>
      <PageHeader
        title="Platform settings"
        description="Every change is a new version with a reason. Changes apply within a minute; reputation settings act at the next recalculation."
      />
      {q.isPending ? (
        <div className="grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
          <Skeleton className="h-96" />
          <Skeleton className="h-96" />
        </div>
      ) : q.isError ? (
        <Card>
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      ) : (
        <Tabs
          label="Settings"
          value={tab}
          onValueChange={setTab}
          items={[
            {
              value: "edit",
              label: `Version ${String(q.data.version)}`,
              content: (
                <div className="mt-4">
                  <Editor key={q.data.version} s={q.data} />
                </div>
              ),
            },
            { value: "history", label: "History", content: <History current={q.data.version} /> },
          ]}
        />
      )}
    </>
  );
}

function Editor({ s }: { s: SettingsView }) {
  const qc = useQueryClient();
  const schema = s.fields_schema as unknown as Schema;
  const doc = s.values as unknown as Doc;
  const groups = Object.keys(schema.properties).filter((g) => g in doc);
  const defsFor = (g: string) => {
    const ref = schema.properties[g]?.$ref ?? "";
    return schema.$defs[ref.split("/").pop() ?? ""] ?? { properties: {} };
  };
  const initial = useMemo(() => {
    const out: Record<string, string> = {};
    for (const g of groups) {
      for (const [f, p] of Object.entries(defsFor(g).properties)) {
        out[`${g}.${f}`] = toText(kindOf(p), doc[g]?.[f] ?? null);
      }
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one form per loaded version
  }, [s.version]);
  const [draft, setDraft] = useState(initial);
  const [group, setGroup] = useState(groups[0] ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [stale, setStale] = useState(false);
  const changed = Object.keys(draft).filter((k) => draft[k] !== initial[k]);
  const inGroup = (g: string, list: string[]) => list.filter((k) => k.startsWith(`${g}.`)).length;

  const build = (): Doc => {
    const out: Doc = JSON.parse(JSON.stringify(doc)) as Doc;
    const bad: Record<string, string> = {};
    for (const k of changed) {
      const [g = "", f = ""] = k.split(".");
      const p = defsFor(g).properties[f];
      if (!p) continue;
      try {
        (out[g] ??= {})[f] = toValue(kindOf(p), draft[k] ?? "", doc[g]?.[f] ?? null);
      } catch {
        bad[k] = "This isn’t valid JSON.";
      }
    }
    if (Object.keys(bad).length) {
      setErrors(bad);
      throw new Error("Fix the highlighted fields first.");
    }
    return out;
  };

  const save = async (reason: string) => {
    setErrors({});
    try {
      await api<SettingsView>("/admin/settings", {
        method: "PUT",
        body: { values: build(), reason },
        headers: { "If-Match": `"${String(s.version)}"` },
      });
    } catch (e) {
      if (e instanceof ApiError && e.code === "INVALID_SETTINGS") {
        setErrors(e.fields);
        const first = Object.keys(e.fields)[0]?.split(".")[0];
        if (first && groups.includes(first)) setGroup(first);
      }
      if (e instanceof ApiError && e.code === "VERSION_CONFLICT") setStale(true);
      throw e;
    }
    await qc.invalidateQueries({ queryKey: keys.current });
    toast({ tone: "success", title: "Settings saved", description: "They apply within a minute." });
  };

  const def = defsFor(group);
  return (
    <div className="flex flex-col gap-4">
      {stale ? (
        <Alert tone="warning" title="Another admin saved first">
          <span className="flex flex-wrap items-center gap-3">
            Your changes weren’t saved. Reload to see their version, then make your changes again.
            <Button
              size="sm"
              variant="outline"
              onClick={() => void qc.invalidateQueries({ queryKey: keys.current })}
            >
              Reload settings
            </Button>
          </span>
        </Alert>
      ) : null}
      <div className="grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
        <div className="lg:hidden">
          <Select
            aria-label="Group"
            value={group}
            onChange={setGroup}
            options={groups.map((g) => ({ value: g, label: GROUP_LABELS[g] ?? g }))}
          />
        </div>
        <nav aria-label="Setting groups" className="hidden lg:block">
          <ul className="flex flex-col gap-0.5">
            {groups.map((g) => {
              const nChanged = inGroup(g, changed);
              const nErrors = inGroup(g, Object.keys(errors));
              return (
                <li key={g}>
                  <button
                    type="button"
                    aria-current={g === group ? "true" : undefined}
                    onClick={() => {
                      setGroup(g);
                    }}
                    className={cn(
                      "flex min-h-9 w-full items-center justify-between gap-2 rounded-md px-3 text-left text-body-sm",
                      g === group
                        ? "bg-primary-soft font-medium text-text"
                        : "text-text-muted hover:bg-surface-2",
                    )}
                  >
                    {GROUP_LABELS[g] ?? g}
                    {nErrors ? (
                      <span className="text-caption font-semibold text-danger">
                        {nErrors} to fix
                      </span>
                    ) : nChanged ? (
                      <span className="text-caption tabular text-text-muted">
                        {nChanged} changed
                      </span>
                    ) : null}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>
        <Card>
          <CardHeader
            title={GROUP_LABELS[group] ?? group}
            description={
              <>
                {def.description}
                {AT_RECALC.has(group)
                  ? " Changes here act at the next reputation recalculation."
                  : ""}
              </>
            }
          />
          <div className="grid gap-4 px-5 pb-5 md:grid-cols-2">
            {Object.entries(def.properties).map(([f, p]) => {
              const k = `${group}.${f}`;
              const kind = kindOf(p);
              const value = draft[k] ?? "";
              const set = (v: string) => {
                setDraft((d) => ({ ...d, [k]: v }));
              };
              const hint = [p.description, limits(p)].filter(Boolean).join(". ");
              if (kind === "boolean") {
                return (
                  <div key={k} className="md:col-span-2">
                    <Switch
                      label={label(f, p)}
                      description={hint || undefined}
                      checked={value === "true"}
                      onCheckedChange={(c) => {
                        set(String(c));
                      }}
                    />
                    {errors[k] ? (
                      <p className="mt-1 text-body-sm text-danger">{errors[k]}</p>
                    ) : null}
                  </div>
                );
              }
              return (
                <div key={k} className={kind === "json" ? "md:col-span-2" : undefined}>
                  <FormField label={label(f, p)} hint={hint || undefined} error={errors[k]}>
                    {(a11y) =>
                      kind === "enum" ? (
                        <Select
                          {...a11y}
                          value={value}
                          onChange={set}
                          options={(p.enum ?? []).map((v) => ({ value: v, label: v }))}
                        />
                      ) : kind === "json" ? (
                        <Textarea
                          {...a11y}
                          value={value}
                          rows={2}
                          className="font-mono text-body-sm"
                          onChange={(e) => {
                            set(e.target.value);
                          }}
                        />
                      ) : (
                        <Input
                          {...a11y}
                          value={value}
                          inputMode={
                            kind === "integer" ? "numeric" : kind === "decimal" ? "decimal" : "text"
                          }
                          className="tabular"
                          onChange={(e) => {
                            set(e.target.value);
                          }}
                        />
                      )
                    }
                  </FormField>
                </div>
              );
            })}
          </div>
        </Card>
      </div>
      <div className="sticky bottom-[calc(env(safe-area-inset-bottom)+4.5rem)] z-10 flex flex-col gap-3 rounded-xl border border-border bg-surface p-4 shadow-md sm:flex-row sm:items-center sm:justify-between lg:bottom-4">
        <p className="text-body-sm text-text-muted">
          {changed.length
            ? `${String(changed.length)} ${changed.length === 1 ? "setting" : "settings"} changed from version ${String(s.version)}.`
            : `No changes. Version ${String(s.version)}, saved ${formatDateTime(s.changed_at)}${s.changed_by ? ` by ${s.changed_by}` : ""}.`}
        </p>
        <div className="flex gap-2">
          <Button
            variant="outline"
            disabled={!changed.length}
            onClick={() => {
              setDraft(initial);
              setErrors({});
            }}
          >
            Discard
          </Button>
          <ReasonDialog
            trigger={<Button disabled={!changed.length}>Save changes</Button>}
            title="Save new settings"
            description={`Version ${String(s.version + 1)} is created with your reason. You’ll be asked for an authenticator code.`}
            label="Reason"
            actionLabel="Save changes"
            max={2000}
            stepUp
            onSubmit={save}
          />
        </div>
      </div>
    </div>
  );
}

function History({ current }: { current: number }) {
  const q = useQuery({
    queryKey: keys.history,
    queryFn: () => api<SettingsHistory>("/admin/settings/history"),
  });
  const [open, setOpen] = useState<number | null>(null);
  if (q.isPending) return <Skeleton className="mt-4 h-64" />;
  if (q.isError) {
    return (
      <Card className="mt-4">
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  }
  return (
    <Card className="mt-4">
      <ul className="flex flex-col divide-y divide-border px-5">
        {q.data.items.map((v) => (
          <li key={v.version} className="py-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-body-sm font-medium text-text">
                Version {v.version}
                {v.version === current ? " (active)" : ""}
              </p>
              <span className="text-caption text-text-muted" data-volatile>
                {formatDateTime(v.changed_at)}
                {v.changed_by ? `, ${v.changed_by}` : ""}
              </span>
            </div>
            <p className="mt-1 text-body-sm text-text-muted [overflow-wrap:anywhere]">{v.reason}</p>
            {v.version > 1 ? (
              <Button
                variant="ghost"
                size="sm"
                className="mt-1 min-h-11 px-0 lg:min-h-9"
                aria-expanded={open === v.version}
                onClick={() => {
                  setOpen(open === v.version ? null : v.version);
                }}
              >
                {open === v.version
                  ? "Hide changes"
                  : `Compare with version ${String(v.version - 1)}`}
              </Button>
            ) : null}
            {open === v.version ? <Diff a={v.version - 1} b={v.version} /> : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Diff({ a, b }: { a: number; b: number }) {
  const q = useQuery({
    queryKey: keys.diff(a, b),
    queryFn: () => api<SettingsDiff>(`/admin/settings/diff?a=${String(a)}&b=${String(b)}`),
  });
  if (q.isPending) return <Skeleton className="mt-2 h-16" />;
  if (q.isError)
    return <p className="mt-2 text-body-sm text-danger">The comparison didn’t load.</p>;
  if (q.data.changes.length === 0) {
    return <p className="mt-2 text-body-sm text-text-muted">No value changed in this version.</p>;
  }
  return (
    <div className="mt-2 overflow-x-auto">
      <table className="w-full text-body-sm">
        <caption className="sr-only">
          Changes from version {a} to version {b}
        </caption>
        <thead>
          <tr className="border-b border-border text-left text-text-muted">
            <th scope="col" className="py-1.5 font-medium">
              Setting
            </th>
            <th scope="col" className="py-1.5 font-medium">
              Before
            </th>
            <th scope="col" className="py-1.5 font-medium">
              After
            </th>
          </tr>
        </thead>
        <tbody>
          {q.data.changes.map((c) => (
            <tr key={c.key} className="border-b border-border last:border-0">
              <td className="py-1.5 font-mono text-caption text-text">{c.key}</td>
              <td className="py-1.5 tabular text-text-muted">{JSON.stringify(c.before)}</td>
              <td className="py-1.5 tabular text-text">{JSON.stringify(c.after)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
