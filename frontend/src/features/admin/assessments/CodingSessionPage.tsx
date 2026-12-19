/** One scored coding session for an admin (D331): what the browser and the server noticed, every
 * test's verdict, the saved versions played back, and the solutions it resembles side by side. All
 * code is shown as plain text. Voiding needs a fresh authenticator code. */
import { useMutation } from "@tanstack/react-query";
import { CircleCheck, CircleX } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError } from "@/api/client";
import type { AdminCodingSession } from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { Badge, Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { Slider } from "@/components/ui/Slider";
import { toast } from "@/components/ui/toast-store";
import { messageFor } from "@/features/auth/errors";
import { languageName, VERDICT } from "@/features/challenges/labels";
import { Pre } from "@/features/challenges/TaskPane";
import { formatDateTime, formatScore } from "@/lib/format";
import { FLAG_STATUS_LABELS, FLAG_STATUS_TONE } from "../labels";
import {
  reviewCoding,
  useCodingSession,
  useRefreshCoding,
  useSnapshot,
  voidCoding,
} from "./codingApi";
import { codingOutcome, codingScore } from "./codingOutcome";

function Signals({ s }: { s: AdminCodingSession }) {
  const o = codingOutcome(s);
  const facts: [string, string][] = [
    ["Language", languageName(s.language_id)],
    ["Started", formatDateTime(s.started_at)],
    ["Ended", s.submitted_at ? formatDateTime(s.submitted_at) : "Not yet"],
    ["Left the page", String(s.focus_leaves)],
    ["Time offline", `${String(s.offline_seconds)} s in ${String(s.connection_gaps)} gaps`],
    ["Pastes blocked", String(s.paste_blocked)],
    ["Large insertions", String(s.large_inserts)],
    ["Extra time", `${String(Math.round(s.extra_time_seconds / 60))} min`],
  ];
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between gap-3">
        <Badge tone={o.tone}>{o.label}</Badge>
        <span className="text-h3 font-semibold tabular" aria-label="Score">
          {codingScore(s)}
        </span>
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-2 text-body-sm">
        {facts.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-text-muted">{label}</dt>
            <dd className="tabular text-text">{value}</dd>
          </div>
        ))}
      </dl>
      {s.void_reason ? (
        <p className="mt-3 text-body-sm text-text-muted [overflow-wrap:anywhere]">
          Voided: {s.void_reason}
        </p>
      ) : null}
    </Card>
  );
}

function Tests({ s }: { s: AdminCodingSession }) {
  return (
    <Card>
      <CardHeader
        title="Tests"
        {...(s.total === null
          ? {}
          : { description: `${String(s.passed ?? 0)} of ${String(s.total)} passed.` })}
      />
      <div className="px-5 pb-5 pt-3">
        {s.compile_output ? <Pre label="Compiler output" text={s.compile_output} /> : null}
        {s.tests.length ? (
          <ul className="flex flex-col gap-2 text-body-sm">
            {s.tests.map((t) => {
              const Icon = t.verdict === "PASSED" ? CircleCheck : CircleX;
              return (
                <li key={t.ordinal} className="flex flex-wrap items-center gap-2">
                  <Icon
                    className={`size-4 shrink-0 ${t.verdict === "PASSED" ? "text-success" : "text-danger"}`}
                    aria-hidden="true"
                  />
                  <span className="text-text">
                    Test {t.ordinal}: {VERDICT[t.verdict]}
                  </span>
                  <span className="text-text-muted">{t.hidden ? "hidden" : "sample"}</span>
                  {t.time_ms !== null ? (
                    <span className="ml-auto tabular text-text-muted">{t.time_ms} ms</span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : s.compile_output ? null : (
          <p className="text-body-sm text-text-muted">No test ran.</p>
        )}
      </div>
    </Card>
  );
}

function Replay({ s }: { s: AdminCodingSession }) {
  const last = s.snapshots.length - 1;
  const [at, setAt] = useState(last);
  const chosen = s.snapshots[at];
  const q = useSnapshot(s.attempt_id, chosen?.seq);
  return (
    <Card>
      <CardHeader
        title="How the code was written"
        description="Saved every 30 seconds when it changed, and on every run."
      />
      <div className="flex flex-col gap-4 px-5 pb-5 pt-3">
        {chosen ? (
          <>
            {last > 0 ? (
              <Slider
                label="Saved version"
                value={at}
                onChange={setAt}
                min={0}
                max={last}
                format={(v) => `${String(v + 1)} of ${String(last + 1)}`}
              />
            ) : null}
            {q.isError ? (
              <Alert tone="danger">{messageFor(q.error)}</Alert>
            ) : q.data ? (
              <Pre label={`Saved ${formatDateTime(chosen.at)}`} text={q.data.source} />
            ) : (
              <Skeleton className="h-40" />
            )}
          </>
        ) : (
          <Pre label="Submitted code" text={s.source} />
        )}
      </div>
    </Card>
  );
}

function Matches({ s }: { s: AdminCodingSession }) {
  return s.matches.map((m) => (
    <Card key={m.flag_id}>
      <CardHeader
        title={
          m.reference
            ? "Resembles the reference solution"
            : `Resembles ${m.other_name ?? "a deleted developer"}’s solution`
        }
        description={`${formatScore(Number(m.similarity))}% alike after names, texts, numbers and comments are ignored.`}
        action={<Badge tone={FLAG_STATUS_TONE[m.status]}>{FLAG_STATUS_LABELS[m.status]}</Badge>}
      />
      <div className="grid gap-4 px-5 pb-5 pt-3 lg:grid-cols-2">
        <Pre label={`${s.candidate_name}, submitted code`} text={s.source} />
        {m.other_source === null ? (
          <p className="text-body-sm text-text-muted">The other session no longer exists.</p>
        ) : (
          <Pre
            label={
              m.reference
                ? "Reference solution"
                : `${m.other_name ?? "Deleted developer"}, ${m.other_submitted_at ? formatDateTime(m.other_submitted_at) : "not submitted"}`
            }
            text={m.other_source}
          />
        )}
      </div>
      <div className="px-5 pb-5">
        <Button asChild variant="outline">
          <Link to={`/admin/flags/${m.flag_id}`}>
            {m.status === "OPEN" ? "Decide this flag" : "Open the flag"}
          </Link>
        </Button>
      </div>
    </Card>
  ));
}

export function CodingSessionPage() {
  const { attemptId = "" } = useParams();
  const q = useCodingSession(attemptId);
  const refresh = useRefreshCoding();
  const review = useMutation({
    mutationFn: () => reviewCoding(attemptId),
    onSuccess: async () => {
      toast({ tone: "success", title: "Marked reviewed" });
      await refresh();
    },
    onError: (e) => {
      toast({ tone: "danger", title: "Not marked", description: messageFor(e) });
    },
  });
  if (q.isPending) return <Skeleton className="h-64 w-full rounded-lg" />;
  if (q.isError)
    return (
      <Card>
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  const s = q.data;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Coding sessions", to: "/admin/assessments?kind=coding" },
              { label: s.candidate_name },
            ]}
          />
        }
        title={s.candidate_name}
        description={`${s.skill}: ${s.challenge}`}
      >
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            loading={review.isPending}
            disabled={Boolean(s.reviewed_at) || s.status === "IN_PROGRESS"}
            onClick={() => {
              review.mutate();
            }}
          >
            {s.reviewed_at ? "Reviewed" : "Mark reviewed"}
          </Button>
          {s.can_void ? (
            <ReasonDialog
              trigger={<Button variant="destructive">Void session</Button>}
              title="Void this session"
              description="The score stops counting, the developer is told and can start a new session at once."
              label="Reason"
              actionLabel="Void session"
              destructive
              stepUp
              onSubmit={async (reason) => {
                await voidCoding(attemptId, reason);
                toast({ tone: "success", title: "Session voided" });
                await refresh();
              }}
            />
          ) : null}
        </div>
      </PageHeader>
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <Matches s={s} />
          <Replay s={s} />
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          <Signals s={s} />
          <Tests s={s} />
          <Card>
            <CardHeader title="Focus events" />
            {s.focus_events.length ? (
              <ol className="divide-y divide-border">
                {s.focus_events.map((e) => (
                  <li key={String(e.seq)} className="px-5 py-3 text-body-sm">
                    <span className="font-medium text-text">
                      {String(e.type).replaceAll("_", " ").toLowerCase()}
                    </span>
                    <span className="block text-caption text-text-muted">
                      {formatDateTime(String(e.server_at))}
                    </span>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="px-5 pb-5 text-body-sm text-text-muted">No leaves recorded.</p>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
