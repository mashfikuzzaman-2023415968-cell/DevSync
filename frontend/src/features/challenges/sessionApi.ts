/** Scored coding sessions (§10.2; D312, D331). The window token lives in memory only: a reload
 * resumes, which gives this window a new token and stops the old one. */
import { api } from "@/api/client";
import type { CodingQueued, CodingSessionPulse, CodingSessionStarted } from "@/api/types";
import type { LeaveReport } from "@/features/assessment/useFocusGuard";
import type { RunRequest } from "./api";

export const RULES_VERSION = 1;
const tokens = new Map<string, string>();
export const hasToken = (id: string) => tokens.has(id);
export const forgetToken = (id: string) => tokens.delete(id);
const withToken = (id: string) => ({ "X-Attempt-Token": tokens.get(id) ?? "" });

function remember(started: CodingSessionStarted): string {
  tokens.set(started.attempt_id, started.token);
  return started.attempt_id;
}

export const startSession = async (skillId: string) =>
  remember(
    await api<CodingSessionStarted>("/coding-assessments", {
      method: "POST",
      body: { skill_id: skillId, accept_rules: true, rules_version: RULES_VERSION },
    }),
  );

export const resumeSession = async (id: string) =>
  remember(await api<CodingSessionStarted>(`/coding-attempts/${id}/resume`, { method: "POST" }));

export const saveSession = (
  id: string,
  body: { source: string; paste_blocked: number; large_inserts: number },
  keepalive = false,
) =>
  api<{ saved_at: string }>(`/coding-attempts/${id}/autosave`, {
    method: "PUT",
    body,
    headers: withToken(id),
    keepalive,
  });

export const reportLeave = (id: string, leave: LeaveReport, keepalive: boolean) =>
  api<CodingSessionPulse>(`/coding-attempts/${id}/focus-events`, {
    method: "POST",
    body: leave,
    headers: withToken(id),
    keepalive,
  });

export const beat = (id: string) =>
  api<CodingSessionPulse>(`/coding-attempts/${id}/heartbeat`, {
    method: "POST",
    body: {
      visible: document.visibilityState === "visible",
      fullscreen: document.fullscreenElement !== null,
    },
    headers: withToken(id),
  });

export const runInSession = (id: string, challengeId: string, { source, stdin }: RunRequest) =>
  api<CodingQueued>(`/coding-challenges/${challengeId}/runs`, {
    method: "POST",
    body: { source, session_id: id, ...(stdin === null ? {} : { stdin }) },
    headers: withToken(id),
  });

export const submitSession = (id: string, challengeId: string, source: string) =>
  api<CodingQueued>(`/coding-challenges/${challengeId}/submissions`, {
    method: "POST",
    body: { attempt_id: id, source },
    headers: withToken(id),
  });
