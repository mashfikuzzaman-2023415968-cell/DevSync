/** How a scored session ended (D326): the score, the sample verdicts, how many hidden tests passed,
 * and when the next one is allowed. Never which hidden test failed, or why. */
import { Link } from "react-router";
import type { CodingAttempt } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Display";
import { Alert, RingProgress } from "@/components/ui/Feedback";
import { formatDate, formatScore } from "@/lib/format";
import { VerdictLine } from "./Console";
import { SESSION, statusText } from "./labels";
import { Pre } from "./TaskPane";

const ENDED = {
  SUBMITTED: null,
  EXPIRED: SESSION.EXPIRED,
  FOCUS_LIMIT: SESSION.ENDED_BY_LEAVES,
} as const;

export function SessionResult({ attempt }: { attempt: CodingAttempt }) {
  const s = attempt.session;
  if (!s) return null;
  const score = s.score === null ? null : Number(s.score);
  const ended = ENDED[s.ended_by];
  return (
    <Card className="p-6">
      <div className="flex flex-col gap-6">
        {ended ? <Alert tone="warning">{ended}</Alert> : null}
        {s.voided ? (
          <Alert tone="warning" title="Voided by an admin">
            This session no longer counts. You can take a new one now.
          </Alert>
        ) : null}
        <div className="flex flex-col items-center gap-4 text-center sm:flex-row sm:text-left">
          {score === null ? null : (
            <RingProgress value={score * 100} size={112} label="Your score">
              <span className="text-h3 font-semibold tabular">{formatScore(score)}</span>
            </RingProgress>
          )}
          <div>
            <h2 className="text-h3 font-semibold text-text">
              {attempt.message ?? statusText(attempt.status, attempt.passed, attempt.total)}
            </h2>
            {score === null ? null : (
              <p className="mt-1 text-body text-text-muted">
                Passed {attempt.passed} of {attempt.total} tests.
                {s.voided ? "" : " Added to your profile."}
              </p>
            )}
            <p className="mt-1 text-body-sm text-text-muted">
              {s.next_allowed_at
                ? `You can take the next ${attempt.skill} assessment from ${formatDate(s.next_allowed_at)}.`
                : `You can take another ${attempt.skill} assessment now.`}
            </p>
          </div>
        </div>
        {attempt.compile_output ? (
          <Pre label="Compiler output" text={attempt.compile_output} />
        ) : null}
        {attempt.results.length ? (
          <div>
            <h3 className="mb-2 text-body font-semibold text-text">Tests</h3>
            <ul className="flex flex-col gap-1">
              {attempt.results.map((r, i) => (
                <li key={r.ordinal}>
                  <VerdictLine result={r} name={`Sample ${String(i + 1)}`} />
                </li>
              ))}
            </ul>
            {s.hidden_total ? (
              <p className="mt-2 text-body-sm font-medium text-text">
                Hidden tests: {s.hidden_passed} of {s.hidden_total} passed
              </p>
            ) : null}
          </div>
        ) : null}
        <div className="flex flex-wrap gap-3">
          <Button asChild>
            <Link to="/dev/challenges">Back to challenges</Link>
          </Button>
          <Button asChild variant="outline">
            <Link to="/dev/profile">See your profile</Link>
          </Button>
        </div>
      </div>
    </Card>
  );
}
