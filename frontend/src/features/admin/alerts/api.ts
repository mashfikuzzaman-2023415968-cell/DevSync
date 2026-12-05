/** Platform alerts for admins (§10.2 Admin, screen 48; D274). */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { AlertDetail, AlertList } from "@/api/types";

export const alertKeys = {
  all: ["admin-alerts"] as const,
  list: (query: string) => ["admin-alerts", "list", query] as const,
  one: (id: string) => ["admin-alerts", "one", id] as const,
};

const withCursor = (path: string, cursor: string | null) =>
  cursor ? `${path}${path.includes("?") ? "&" : "?"}cursor=${encodeURIComponent(cursor)}` : path;

export function useAlertList(query: string, cursor: string | null) {
  return useQuery({
    queryKey: alertKeys.list(`${query}|${cursor ?? ""}`),
    queryFn: () => api<AlertList>(withCursor(`/admin/alerts${query}`, cursor)),
  });
}

export function useAlert(id: string) {
  return useQuery({
    queryKey: alertKeys.one(id),
    queryFn: () => api<AlertDetail>(`/admin/alerts/${id}`),
  });
}

export function resolveAlert(id: string, reason: string) {
  return api<AlertDetail>(`/admin/alerts/${id}/resolve`, { method: "POST", body: { reason } });
}

/** After a resolution: the alert area and the dashboard's count and list. */
export function useRefreshAlerts() {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: alertKeys.all }),
      qc.invalidateQueries({ queryKey: ["admin-dashboard"] }),
    ]);
}
