/** Projects for admins (§10.2 Admin, screen 45; D276, D303). */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { AdminProjectDetail, AdminProjectList, ProjectCancelResult } from "@/api/types";

export const projectAdminKeys = {
  all: ["admin-projects"] as const,
  list: (query: string) => ["admin-projects", "list", query] as const,
  one: (id: string) => ["admin-projects", "one", id] as const,
};

const withCursor = (path: string, cursor: string | null) =>
  cursor ? `${path}${path.includes("?") ? "&" : "?"}cursor=${encodeURIComponent(cursor)}` : path;

export function useProjectList(query: string, cursor: string | null) {
  return useQuery({
    queryKey: projectAdminKeys.list(`${query}|${cursor ?? ""}`),
    queryFn: () => api<AdminProjectList>(withCursor(`/admin/projects${query}`, cursor)),
  });
}

export function useAdminProject(id: string) {
  return useQuery({
    queryKey: projectAdminKeys.one(id),
    queryFn: () => api<AdminProjectDetail>(`/admin/projects/${id}`),
  });
}

/** The key is the caller's, kept across the step-up retry: a repeat returns the first answer. */
export function cancelProject(id: string, reason: string, key: string) {
  return api<ProjectCancelResult>(`/admin/projects/${id}/cancel`, {
    method: "POST",
    body: { reason },
    headers: { "Idempotency-Key": key },
  });
}

/** After a cancellation: the project area, the dispute queue (cases may have opened). */
export function useRefreshProjects() {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: projectAdminKeys.all }),
      qc.invalidateQueries({ queryKey: ["admin-disputes"] }),
    ]);
}
