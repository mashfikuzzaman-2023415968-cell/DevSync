/** Where the assessment lives that a refused start (409 ATTEMPT_OPEN) names: only one of any kind
 * can be open (D312). */
import { ApiError } from "@/api/client";

const PATHS: Record<string, string> = {
  CODING: "/dev/challenges/code/attempt/",
  ROLE: "/dev/assessments/",
};

export function openAttemptPath(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  const { attempt_id: id, kind } = error.details;
  if (typeof id !== "string") return null;
  return `${PATHS[String(kind)] ?? "/dev/challenges/test/"}${id}`;
}
