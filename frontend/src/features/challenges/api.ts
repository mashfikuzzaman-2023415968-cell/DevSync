/** Coding challenges (§10.2; D312): the list, a practice challenge, and runs, which a job judges:
 * the result is polled until it is final. */
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/api/client";
import type { CodingAttempt, CodingOverview, PracticeChallenge } from "@/api/types";
import { messageFor } from "@/features/auth/errors";

export const codingKeys = {
  overview: ["coding"] as const,
  challenge: (id: string) => ["coding", "challenge", id] as const,
  attempt: (id: string) => ["coding", "attempt", id] as const,
};
export const RUN_POLL_MS = 1000;
const WAITING = new Set(["QUEUED", "RUNNING"]);
export const isWaiting = (a: CodingAttempt) => WAITING.has(a.status);

export function useCodingOverview() {
  return useQuery({
    queryKey: codingKeys.overview,
    queryFn: () => api<CodingOverview>("/coding-challenges"),
  });
}

export function usePracticeChallenge(id: string) {
  return useQuery({
    queryKey: codingKeys.challenge(id),
    enabled: Boolean(id),
    queryFn: () => api<PracticeChallenge>(`/coding-challenges/${id}`),
  });
}

export const readAttempt = (id: string) => api<CodingAttempt>(`/coding-attempts/${id}`);

export interface RunRequest {
  source: string;
  stdin: string | null;
}
export type StartRun = (body: RunRequest) => Promise<{ attempt_id: string }>;

export interface RunState {
  running: boolean;
  /** The last finished run. */
  result: CodingAttempt | null;
  error: string | null;
  run: (body: RunRequest) => Promise<void>;
}

/** One run at a time: send the code, then wait for the job's result. */
export function useCodeRun(start: StartRun): RunState {
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<CodingAttempt | null>(null);
  const [error, setError] = useState<string | null>(null);
  const live = useRef(true);
  const starter = useRef(start);
  starter.current = start;
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  const run = useCallback(async (body: RunRequest) => {
    setRunning(true);
    setError(null);
    try {
      const { attempt_id: id } = await starter.current(body);
      for (;;) {
        await new Promise((r) => setTimeout(r, RUN_POLL_MS));
        if (!live.current) return;
        let attempt: CodingAttempt;
        try {
          attempt = await readAttempt(id);
        } catch (e) {
          if (e instanceof ApiError && (e.status === 0 || e.status >= 500)) continue; // reconnecting
          throw e;
        }
        if (!isWaiting(attempt)) {
          setResult(attempt);
          break;
        }
      }
    } catch (e) {
      setError(messageFor(e));
    }
    setRunning(false);
  }, []);
  return { running, result, error, run };
}
