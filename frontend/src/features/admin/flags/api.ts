/** Integrity flags and review contests for admins (§10.2 Admin, screen 47; D270, D272). */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  ContestDetail,
  ContestList,
  ContestStatus,
  FlagDecision,
  FlagDetail,
  FlagList,
  SuspensionBody,
} from "@/api/types";

export const flagKeys = {
  all: ["admin-integrity"] as const,
  flags: (query: string) => ["admin-integrity", "flags", query] as const,
  flag: (id: string) => ["admin-integrity", "flag", id] as const,
  contests: (query: string) => ["admin-integrity", "contests", query] as const,
  contest: (id: string) => ["admin-integrity", "contest", id] as const,
};

const withCursor = (path: string, cursor: string | null) =>
  cursor ? `${path}${path.includes("?") ? "&" : "?"}cursor=${encodeURIComponent(cursor)}` : path;

export function useFlagQueue(query: string, cursor: string | null) {
  return useQuery({
    queryKey: flagKeys.flags(`${query}|${cursor ?? ""}`),
    queryFn: () => api<FlagList>(withCursor(`/admin/flags${query}`, cursor)),
  });
}

export function useFlag(id: string) {
  return useQuery({
    queryKey: flagKeys.flag(id),
    queryFn: () => api<FlagDetail>(`/admin/flags/${id}`),
  });
}

export function useContestQueue(query: string, cursor: string | null) {
  return useQuery({
    queryKey: flagKeys.contests(`${query}|${cursor ?? ""}`),
    queryFn: () => api<ContestList>(withCursor(`/admin/contests${query}`, cursor)),
  });
}

export function useContest(id: string) {
  return useQuery({
    queryKey: flagKeys.contest(id),
    queryFn: () => api<ContestDetail>(`/admin/contests/${id}`),
  });
}

export function confirmFlag(id: string, reason: string, suspension: SuspensionBody | null) {
  return api<FlagDecision>(`/admin/flags/${id}/confirm`, {
    method: "POST",
    body: { reason, suspension },
  });
}

export function dismissFlag(id: string, reason: string) {
  return api<FlagDecision>(`/admin/flags/${id}/dismiss`, { method: "POST", body: { reason } });
}

export function decideContest(id: string, outcome: Exclude<ContestStatus, "OPEN">, reason: string) {
  return api<ContestDetail>(`/admin/contests/${id}/decide`, {
    method: "POST",
    body: { outcome, reason },
  });
}

/** After a decision: every queue and detail in the area, and the disputes a contest closes. */
export function useRefreshIntegrity() {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: flagKeys.all }),
      qc.invalidateQueries({ queryKey: ["admin-disputes"] }),
    ]);
}
