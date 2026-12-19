/** Add or edit a coding challenge's description, limits and purpose (D281, D327). What decides a
 * score is read-only while the challenge is locked (D345); the title and duration never are. */
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import type { AdminSkill, CodingChallenge } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { RadioGroup } from "@/components/ui/Choice";
import { Alert } from "@/components/ui/Feedback";
import { Field, FormField, Textarea } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { LANGUAGE } from "@/features/challenges/labels";
import { keys, message } from "./shared";

const LANGUAGES = Object.entries(LANGUAGE).map(([value, label]) => ({ value, label }));

function start(c: CodingChallenge | undefined, skills: AdminSkill[]) {
  return {
    title: c?.title ?? "",
    statement: c?.statement_md ?? "",
    starter: c?.starter_code ?? "",
    skill: c?.skill_id ?? skills[0]?.id ?? "",
    language: String(c?.language_id ?? 71),
    timeMs: String(c?.time_limit_ms ?? 2000),
    memoryKb: String(c?.memory_limit_kb ?? 128000),
    purpose: c?.purpose ?? "PRACTICE",
    minutes: String(c?.duration_minutes ?? 45),
  };
}

export function ChallengeDialog({ skills, c }: { skills: AdminSkill[]; c?: CodingChallenge }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [v, setV] = useState(() => start(c, skills));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const locked = c?.locked ?? false;
  const put = (key: keyof typeof v) => (value: string) => {
    setV((old) => ({ ...old, [key]: value }));
  };
  const save = () => {
    setBusy(true);
    setError(null);
    const free = { title: v.title.trim(), duration_minutes: Number(v.minutes) };
    const body = locked
      ? free
      : {
          ...free,
          statement_md: v.statement,
          starter_code: v.starter,
          language_id: Number(v.language),
          time_limit_ms: Number(v.timeMs),
          memory_limit_kb: Number(v.memoryKb),
          purpose: v.purpose,
        };
    const call = c
      ? api(`/admin/coding-challenges/${c.id}`, { method: "PATCH", body })
      : api("/admin/coding-challenges", { method: "POST", body: { ...body, skill_id: v.skill } });
    call
      .then(async () => {
        await qc.invalidateQueries({ queryKey: keys.challenges });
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
        setError(null);
        if (o) setV(start(c, skills));
      }}
      trigger={
        c ? (
          <Button
            variant="ghost"
            size="sm"
            className="min-h-11 lg:min-h-9"
            aria-label={`Edit ${c.title}`}
          >
            Edit
          </Button>
        ) : (
          <Button>Add challenge</Button>
        )
      }
      title={c ? `Edit “${c.title}”` : "Add a coding challenge"}
      description="It stays a draft until its tests are added and its solution is verified."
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
            disabled={v.title.trim().length < 3 || v.statement.trim().length < 20}
            onClick={save}
          >
            {c ? "Save challenge" : "Add challenge"}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {error ? (
          <Alert tone="danger" title="Not saved">
            {error}
          </Alert>
        ) : null}
        {locked ? (
          <Alert tone="info" title="Only the title and duration can change now">
            {c?.active
              ? "Deactivate the challenge to change the rest. A score must always mean the same task."
              : "A developer’s session on it isn’t finished yet."}
          </Alert>
        ) : null}
        {c ? null : (
          <FormField label="Skill">
            {(a11y) => (
              <Select
                {...a11y}
                value={v.skill}
                onChange={put("skill")}
                options={skills.map((s) => ({ value: s.id, label: s.name }))}
              />
            )}
          </FormField>
        )}
        <Field
          label="Title"
          maxLength={200}
          value={v.title}
          onChange={(e) => {
            put("title")(e.target.value);
          }}
        />
        <Field
          label="Session length (minutes)"
          hint="For scored sessions, 15 to 90."
          inputMode="numeric"
          value={v.minutes}
          onChange={(e) => {
            put("minutes")(e.target.value);
          }}
        />
        <fieldset disabled={locked} className="flex min-w-0 flex-col gap-4">
          <legend className="sr-only">The task</legend>
          <RadioGroup
            legend="Purpose"
            value={v.purpose}
            onValueChange={put("purpose")}
            disabled={locked}
            options={[
              {
                value: "PRACTICE",
                label: "Practice",
                description: "Developers can open it and run code as often as they like.",
              },
              {
                value: "ASSESSMENT",
                label: "Scored",
                description: "Only ever shown inside a timed session, picked at random.",
              },
            ]}
          />
          <FormField
            label="Statement"
            hint="Plain text, 20 to 20,000 characters. Put code between lines of three backticks."
          >
            {(a11y) => (
              <Textarea
                {...a11y}
                rows={6}
                maxLength={20000}
                value={v.statement}
                onChange={(e) => {
                  put("statement")(e.target.value);
                }}
              />
            )}
          </FormField>
          <FormField label="Starter code">
            {(a11y) => (
              <Textarea
                {...a11y}
                rows={4}
                maxLength={20000}
                spellCheck={false}
                className="font-mono lg:text-body-sm"
                value={v.starter}
                onChange={(e) => {
                  put("starter")(e.target.value);
                }}
              />
            )}
          </FormField>
          <div className="grid gap-4 sm:grid-cols-3">
            <FormField label="Language">
              {(a11y) => (
                <Select
                  {...a11y}
                  disabled={locked}
                  value={v.language}
                  onChange={put("language")}
                  options={LANGUAGES}
                />
              )}
            </FormField>
            <Field
              label="Time limit (ms)"
              hint="2,000 at most to go live"
              inputMode="numeric"
              value={v.timeMs}
              onChange={(e) => {
                put("timeMs")(e.target.value);
              }}
            />
            <Field
              label="Memory limit (KB)"
              hint="131,072 at most to go live"
              inputMode="numeric"
              value={v.memoryKb}
              onChange={(e) => {
                put("memoryKb")(e.target.value);
              }}
            />
          </div>
        </fieldset>
      </div>
    </Dialog>
  );
}
