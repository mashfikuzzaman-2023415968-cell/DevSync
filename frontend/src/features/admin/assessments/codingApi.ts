/** Reviewing scored coding sessions (§10.2 Admin; D331). */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { AdminCodingItem, AdminCodingSession, AdminCodingSnapshot } from "@/api/types";

const ROOT = ["admin-coding"] as const;
const BASE = "/admin/coding-attempts";

export const useCodingQueue = (flaggedOnly: boolean) =>
  useQuery({
    queryKey: [...ROOT, "list", flaggedOnly],
    queryFn: () => api<AdminCodingItem[]>(flaggedOnly ? `${BASE}?flagged=true` : BASE),
  });

export const useCodingSession = (id: string) =>
  useQuery({
    queryKey: [...ROOT, "one", id],
    queryFn: () => api<AdminCodingSession>(`${BASE}/${id}`),
  });

/** A saved version never changes. */
export const useSnapshot = (id: string, seq: number | undefined) =>
  useQuery({
    queryKey: [...ROOT, "snapshot", id, seq],
    queryFn: () => api<AdminCodingSnapshot>(`${BASE}/${id}/snapshots/${String(seq)}`),
    enabled: seq !== undefined,
    staleTime: Infinity,
    placeholderData: (previous) => previous,
  });

export const reviewCoding = (id: string) =>
  api<AdminCodingSession>(`${BASE}/${id}/review`, { method: "POST" });

export const voidCoding = (id: string, reason: string) =>
  api<AdminCodingSession>(`${BASE}/${id}/void`, { method: "POST", body: { reason } });

export function useRefreshCoding() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ROOT });
}
