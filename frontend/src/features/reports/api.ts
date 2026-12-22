/** Reports (§25.10): yours, and the admin queue. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  AdminReport,
  AdminReportList,
  ContentRule,
  MyReport,
  MyReports,
  ReportActionBody,
  ReportBody,
} from "@/api/types";

export const reportKeys = {
  mine: ["me", "reports"] as const,
  queue: (show: string, cursor: string | null) => ["admin-reports", show, cursor] as const,
  one: (id: string) => ["admin-reports", "one", id] as const,
};

export function useMyReports() {
  return useQuery({ queryKey: reportKeys.mine, queryFn: () => api<MyReports>("/me/reports") });
}

export function useSendReport() {
  const qc = useQueryClient();
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: (body: ReportBody) => api<MyReport>("/reports", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: reportKeys.mine }),
  });
}

export function useReportQueue(show: "OPEN" | "HANDLED", cursor: string | null) {
  const params = new URLSearchParams({ show });
  if (cursor) params.set("cursor", cursor);
  return useQuery({
    queryKey: reportKeys.queue(show, cursor),
    queryFn: () => api<AdminReportList>(`/admin/reports?${params.toString()}`),
  });
}

export function useAdminReport(id: string) {
  return useQuery({
    queryKey: reportKeys.one(id),
    queryFn: () => api<AdminReport>(`/admin/reports/${id}`),
  });
}

export function useReportAction(id: string) {
  const qc = useQueryClient();
  const done = (next: AdminReport) => {
    qc.setQueryData(reportKeys.one(id), next);
    void qc.invalidateQueries({ queryKey: ["admin-reports"] });
  };
  const act = useMutation({
    meta: { inlineErrors: true },
    mutationFn: (body: ReportActionBody) =>
      api<AdminReport>(`/admin/reports/${id}/action`, { method: "POST", body }),
    onSuccess: done,
  });
  const hide = useMutation({
    meta: { inlineErrors: true },
    mutationFn: (args: { report: AdminReport; rule: ContentRule; reason: string }) => {
      const t = args.report.target;
      const path =
        t.type === "REVIEW"
          ? `/admin/reviews/${t.id}/hide-comment`
          : `/admin/review-responses/${t.id}/hide`;
      return api<AdminReport>(path, {
        method: "POST",
        body: { report_id: args.report.id, reason_category: args.rule, reason: args.reason },
      });
    },
    onSuccess: done,
  });
  return { act, hide };
}
