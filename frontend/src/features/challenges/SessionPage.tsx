/** `/dev/challenges/code/attempt/:attemptId`: a scored coding session (§13.5 screen 14; D331): the
 * runner while this window holds the session, a way back in after a reload, the wait while the code
 * is judged, and the result. Below 1024 px an open session only says to go on at a computer. */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { ApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { CountdownTimer } from "@/components/ui/CountdownTimer";
import { Card, Skeleton } from "@/components/ui/Display";
import { Alert, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { Spinner } from "@/components/ui/Spinner";
import { useMediaQuery } from "@/design/preferences";
import { enterFullscreen } from "@/features/assessment/AssessmentRunner";
import { messageFor } from "@/features/auth/errors";
import { codingKeys, isWaiting, readAttempt, RUN_POLL_MS } from "./api";
import { statusText } from "./labels";
import { hasToken, resumeSession } from "./sessionApi";
import { SessionResult } from "./SessionResult";
import { SessionRunner } from "./SessionRunner";
import { WIDE } from "./wide";

function ComeBack({
  deadline,
  serverNow,
  wide,
  onResumed,
  onExpire,
  onRefused,
  id,
}: {
  deadline: string;
  serverNow: string;
  wide: boolean;
  onResumed: () => void;
  onExpire: () => void;
  onRefused: () => void;
  id: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const at = useMemo(() => new Date(deadline), [deadline]);
  const offset = useMemo(() => Date.parse(serverNow) - Date.now(), [serverNow]);
  return (
    <Card className="flex flex-col items-start gap-4 p-6">
      <CountdownTimer
        deadline={at}
        offsetMs={offset}
        warnAt={300}
        dangerAt={60}
        onExpire={onExpire}
      />
      <p className="text-body text-text">
        {wide
          ? "Your session is still open. The timer didn’t stop while you were away."
          : "Continue on a computer: your timer is running."}
      </p>
      {error ? <Alert tone="danger">{error}</Alert> : null}
      {wide ? (
        <Button
          loading={busy}
          onClick={() => {
            void enterFullscreen(); // inside the click, as browsers require
            setBusy(true);
            setError(null);
            resumeSession(id)
              .then(onResumed)
              .catch((e: unknown) => {
                setError(messageFor(e));
                onRefused(); // it may have ended meanwhile
              })
              .finally(() => {
                setBusy(false);
              });
          }}
        >
          Continue session
        </Button>
      ) : null}
    </Card>
  );
}

export default function SessionPage() {
  const { attemptId: id = "" } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const wide = useMediaQuery(WIDE);
  const [mine, setMine] = useState(() => hasToken(id));
  const [ended, setEnded] = useState(false);
  const q = useQuery({
    queryKey: codingKeys.attempt(id),
    queryFn: () => readAttempt(id),
    retry: false,
    staleTime: Infinity,
    gcTime: 0, // coming back must show the saved code, not what this page first loaded
    // While it is judged, and after this window ended it, until the result is there.
    refetchInterval: (query) => {
      const a = query.state.data;
      return a && (isWaiting(a) || (ended && a.status === "IN_PROGRESS")) ? RUN_POLL_MS : false;
    },
  });
  const refetch = q.refetch;
  const onEnded = useCallback(() => {
    setEnded(true);
    setMine(false);
    void refetch();
    void qc.invalidateQueries({ queryKey: codingKeys.overview, exact: true });
  }, [qc, refetch]);

  const header = (
    <PageHeader
      title="Scored coding assessment"
      {...(q.data ? { description: q.data.skill } : {})}
    />
  );
  if (q.isPending)
    return (
      <>
        {header}
        <Skeleton className="h-64 rounded-lg" />
      </>
    );
  if (q.isError) {
    const gone = q.error instanceof ApiError && q.error.status === 404;
    return (
      <>
        {header}
        <Card>
          <ErrorState
            title={gone ? "We couldn’t find this assessment" : "The assessment didn’t open"}
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      </>
    );
  }
  const a = q.data;
  const content = a.content;
  if (a.status === "IN_PROGRESS" && content && !ended)
    return (
      <>
        {header}
        {mine ? (
          <SessionRunner
            id={id}
            content={content}
            onEnded={onEnded}
            onClose={() => void navigate("/dev/challenges")}
          />
        ) : (
          <ComeBack
            id={id}
            deadline={content.deadline_at}
            serverNow={content.server_now}
            wide={wide}
            onExpire={onEnded}
            onRefused={() => void refetch()}
            onResumed={() => {
              void refetch().then(() => {
                setMine(true);
              });
            }}
          />
        )}
      </>
    );
  if (isWaiting(a) || a.status === "IN_PROGRESS")
    return (
      <>
        {header}
        <Card className="flex flex-col items-center gap-3 p-10 text-center" role="status">
          <Spinner />
          <p className="text-lead font-semibold text-text">
            {a.status === "IN_PROGRESS"
              ? "Ending the session…"
              : statusText(a.status, a.passed, a.total)}
          </p>
          <p className="text-body-sm text-text-muted">
            Your code runs against every test. This takes a few seconds.
          </p>
        </Card>
      </>
    );
  return (
    <>
      {header}
      <SessionResult attempt={a} />
    </>
  );
}
