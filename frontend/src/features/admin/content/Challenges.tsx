/** Coding challenges for admins (§13.5 screen 53; D313, D327, D345): the list with what each one
 * still needs, its description, its tests and reference solution, and going live. */
import { useQueryClient } from "@tanstack/react-query";
import { Code2 } from "lucide-react";
import { useState } from "react";
import { api, ApiError } from "@/api/client";
import type { AdminSkill, CodingChallenge } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState } from "@/components/ui/Feedback";
import { toast } from "@/components/ui/toast-store";
import { languageName, PURPOSE } from "@/features/challenges/labels";
import { ChallengeDialog } from "./ChallengeDialog";
import { keys, message, useChallenges, useSkills } from "./shared";
import { TestsDialog } from "./TestsDialog";

function state(c: CodingChallenge) {
  if (c.active) return { tone: "success" as const, label: "Active" };
  if (c.verified) return { tone: "info" as const, label: "Verified" };
  return { tone: "neutral" as const, label: "Draft" };
}

/** What stands between a draft and going live, or nothing. */
function missing(c: CodingChallenge): string | null {
  if (c.active || c.verified) return null;
  if (!c.hidden) return "Needs its tests.";
  if (!c.has_solution) return "Needs a reference solution.";
  return "Its solution isn’t verified against the current tests.";
}

function Row({ c, skills }: { c: CodingChallenge; skills: AdminSkill[] }) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const s = state(c);
  const needs = missing(c);
  const flip = () => {
    setBusy(true);
    api(`/admin/coding-challenges/${c.id}/${c.active ? "deactivate" : "activate"}`, {
      method: "POST",
    })
      .then(async () => {
        await qc.invalidateQueries({ queryKey: keys.challenges });
        toast({
          tone: "success",
          title: c.active ? "Challenge deactivated" : "Challenge activated",
        });
      })
      .catch((e: unknown) => {
        toast({
          tone: "danger",
          title: c.active ? "Not deactivated" : "Not activated",
          description: message(e),
        });
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return (
    <li className="flex flex-col gap-3 py-4 lg:flex-row lg:items-center lg:justify-between">
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-2 text-body font-medium text-text">
          <span className="min-w-0 [overflow-wrap:anywhere]">{c.title}</span>
          <Badge tone={s.tone}>{s.label}</Badge>
        </p>
        <p className="mt-1 text-body-sm text-text-muted">
          {PURPOSE[c.purpose]} for {c.skill}, {languageName(c.language_id)}
          {c.purpose === "ASSESSMENT" ? `, ${String(c.duration_minutes)} minutes` : ""}, {c.samples}{" "}
          sample and {c.hidden} hidden tests
        </p>
        {needs ? <p className="mt-1 text-body-sm text-text-muted">{needs}</p> : null}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <ChallengeDialog skills={skills} c={c} />
        <TestsDialog c={c} />
        {c.active || c.verified ? (
          <Button
            variant="outline"
            size="sm"
            className="min-h-11 lg:min-h-9"
            loading={busy}
            onClick={flip}
            aria-label={`${c.active ? "Deactivate" : "Activate"} ${c.title}`}
          >
            {c.active ? "Deactivate" : "Activate"}
          </Button>
        ) : null}
      </div>
    </li>
  );
}

export function Challenges() {
  const skills = useSkills();
  const q = useChallenges();
  const usable = skills.data?.filter((s) => s.active) ?? [];
  return (
    <Card className="mt-4">
      <CardHeader
        title="Coding challenges"
        description="A challenge goes live once its reference solution passes every test. A skill needs two active scored challenges before developers can be assessed on it."
        action={usable.length ? <ChallengeDialog skills={usable} /> : null}
      />
      {q.isPending ? (
        <Skeleton className="m-5 h-24" />
      ) : q.isError ? (
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      ) : q.data.length === 0 ? (
        <EmptyState
          icon={<Code2 className="size-6" aria-hidden="true" />}
          title="No challenges yet"
          description="Add one, give it tests and a solution, then verify and activate it."
        />
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {q.data.map((c) => (
            <Row key={c.id} c={c} skills={usable} />
          ))}
        </ul>
      )}
    </Card>
  );
}
