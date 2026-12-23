/** Coding challenges on `/dev/challenges` (§13.5 screen 14; D312, D331): the practice ones, open to
 * every developer as often as they like, and one scored session per skill every 30 days. */
import { Code2 } from "lucide-react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import type { CodingOverview, PracticeItem, SkillCoding } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Card, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState } from "@/components/ui/Feedback";
import { useMediaQuery } from "@/design/preferences";
import { formatDate, formatScore } from "@/lib/format";
import { useCodingOverview } from "./api";
import { CodingConsent } from "./CodingConsent";
import { languageName, NO_POOL } from "./labels";
import { WIDE } from "./wide";

function Practice({ items }: { items: PracticeItem[] }) {
  return (
    <Card>
      {items.length ? (
        <ul className="divide-y divide-border px-5">
          {items.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 py-4">
              <div className="min-w-0">
                <h3 className="text-body font-medium text-text">{c.title}</h3>
                <p className="text-body-sm text-text-muted">
                  {c.skill}, {languageName(c.language_id)}
                </p>
              </div>
              <Button asChild variant="outline">
                <Link to={`/dev/challenges/code/${c.id}`} aria-label={`Practise ${c.title}`}>
                  Practise
                </Link>
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState
          icon={<Code2 />}
          title="No coding challenges yet"
          description="Practice challenges appear here once an admin adds them."
        />
      )}
    </Card>
  );
}

function Skill({ s, wide, busy }: { s: SkillCoding; wide: boolean; busy: boolean }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-4">
      <div className="min-w-0">
        <h3 className="text-body font-medium text-text">{s.skill}</h3>
        <p className="text-body-sm text-text-muted">
          {!s.available
            ? NO_POOL
            : s.next_allowed_at
              ? `Available again ${formatDate(s.next_allowed_at)}.`
              : "One task, scored once."}
          {s.last_score !== null && s.last_at
            ? ` Last score ${formatScore(Number(s.last_score))} on ${formatDate(s.last_at)}.`
            : ""}
        </p>
      </div>
      {wide && !busy && s.available && !s.next_allowed_at ? (
        <CodingConsent skillId={s.skill_id} skill={s.skill} />
      ) : null}
    </li>
  );
}

function Scored({ data }: { data: CodingOverview }) {
  const wide = useMediaQuery(WIDE);
  const open = data.open_session;
  const skills = [...data.skills].sort((a, b) => Number(b.available) - Number(a.available));
  return (
    <section aria-labelledby="scored-title" className="mt-10">
      <h2 id="scored-title" className="text-h3 font-semibold text-text">
        Scored coding assessments
      </h2>
      <p className="mb-4 mt-1 max-w-prose text-body-sm text-text-muted">
        A timed session with one task the server picks. Your score goes on your profile. One per
        skill every 30 days.
      </p>
      {open ? (
        <Alert tone="info" title={`Your ${open.skill} session is open`} className="mb-4">
          <p>The timer is running.</p>
          <Button asChild variant="link" className="min-h-11 px-0">
            <Link to={`/dev/challenges/code/attempt/${open.attempt_id}`}>Continue session</Link>
          </Button>
        </Alert>
      ) : null}
      {wide ? null : (
        <Alert tone="info" className="mb-4">
          Scored coding assessments need a computer with a keyboard. You can practise on this
          device.
        </Alert>
      )}
      <Card>
        <ul className="divide-y divide-border px-5">
          {skills.map((s) => (
            <Skill key={s.skill_id} s={s} wide={wide} busy={open !== null} />
          ))}
        </ul>
      </Card>
    </section>
  );
}

export function CodingSection() {
  const q = useCodingOverview();
  return (
    <section aria-labelledby="coding-title" className="mt-10">
      <h2 id="coding-title" className="text-h3 font-semibold text-text">
        Coding practice
      </h2>
      <p className="mb-4 mt-1 max-w-prose text-body-sm text-text-muted">
        Write code in the browser and run it against sample tests. Practice runs are never scored.
      </p>
      {q.isPending ? (
        <Skeleton className="h-40 rounded-lg" />
      ) : q.isError ? (
        <Card>
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      ) : (
        <>
          <Practice items={q.data.practice} />
          <Scored data={q.data} />
        </>
      )}
    </section>
  );
}
