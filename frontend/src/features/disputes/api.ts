/** Disputes for parties and admins (D266–D269, D291–D295): TanStack Query hooks only. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  AdminDisputeDetail,
  AdminDisputeList,
  DisputeEvidence,
  DisputeIn,
  DisputeList,
  DisputeOpened,
  DisputePreview,
  DisputeResolveIn,
  DisputeStatement,
  DisputeView,
  EvidenceKind,
} from "@/api/types";

export const disputeKeys = {
  all: ["disputes"] as const,
  mine: (cursor: string | null) => ["disputes", "mine", cursor] as const,
  project: (projectId: string) => ["disputes", "project", projectId] as const,
  one: (id: string) => ["disputes", "one", id] as const,
  evidence: (id: string, kind: string, admin: boolean) =>
    ["disputes", "evidence", id, kind, admin] as const,
  queue: (query: string) => ["admin-disputes", query] as const,
  case: (id: string) => ["admin-disputes", "case", id] as const,
};

const withCursor = (path: string, cursor: string | null) =>
  cursor ? `${path}${path.includes("?") ? "&" : "?"}cursor=${encodeURIComponent(cursor)}` : path;

export function useMyDisputes(cursor: string | null) {
  return useQuery({
    queryKey: disputeKeys.mine(cursor),
    queryFn: () => api<DisputeList>(withCursor("/me/disputes", cursor)),
  });
}

export function useProjectDisputes(projectId: string, enabled = true) {
  return useQuery({
    queryKey: disputeKeys.project(projectId),
    queryFn: () => api<DisputeList>(`/projects/${projectId}/disputes`),
    enabled: enabled && Boolean(projectId),
  });
}

export function useDispute(id: string) {
  return useQuery({
    queryKey: disputeKeys.one(id),
    queryFn: () => api<DisputeView>(`/disputes/${id}`),
  });
}

export function useEvidence(id: string, kind: EvidenceKind | null, admin = false) {
  return useQuery({
    queryKey: disputeKeys.evidence(id, kind ?? "", admin),
    queryFn: () =>
      api<DisputeEvidence>(`${admin ? "/admin" : ""}/disputes/${id}/evidence/${kind ?? ""}`),
    enabled: kind !== null,
  });
}

function useRefresh() {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: disputeKeys.all }),
      qc.invalidateQueries({ queryKey: ["admin-disputes"] }),
      qc.invalidateQueries({ queryKey: ["projects"] }),
      qc.invalidateQueries({ queryKey: ["wallet"] }),
    ]);
}

export function useOpenDispute() {
  const refresh = useRefresh();
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: (body: DisputeIn) => api<DisputeOpened>("/disputes", { method: "POST", body }),
    onSuccess: () => refresh(),
  });
}

export function useAddStatement(id: string) {
  const refresh = useRefresh();
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: (body: { body: string; file_ids: string[] }) =>
      api<DisputeStatement>(`/disputes/${id}/statements`, { method: "POST", body }),
    onSuccess: () => refresh(),
  });
}

export function useWithdraw(id: string) {
  const refresh = useRefresh();
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: (key: string) =>
      api<DisputeOpened>(`/disputes/${id}/withdraw`, {
        method: "POST",
        headers: { "Idempotency-Key": key },
      }),
    onSuccess: () => refresh(),
  });
}

// --------------------------------------------------------------------------- admins

export function useDisputeQueue(query: string, cursor: string | null) {
  return useQuery({
    queryKey: disputeKeys.queue(`${query}|${cursor ?? ""}`),
    queryFn: () => api<AdminDisputeList>(withCursor(`/admin/disputes${query}`, cursor)),
  });
}

export function useDisputeCase(id: string) {
  return useQuery({
    queryKey: disputeKeys.case(id),
    queryFn: () => api<AdminDisputeDetail>(`/admin/disputes/${id}`),
  });
}

export function previewDecision(id: string, body: DisputeResolveIn): Promise<DisputePreview> {
  return api<DisputePreview>(`/admin/disputes/${id}/preview`, { method: "POST", body });
}

export function resolveDispute(
  id: string,
  body: DisputeResolveIn,
  key: string,
): Promise<AdminDisputeDetail> {
  return api<AdminDisputeDetail>(`/admin/disputes/${id}/resolve`, {
    method: "POST",
    body,
    headers: { "Idempotency-Key": key },
  });
}

export function useRefreshDisputes() {
  return useRefresh();
}
