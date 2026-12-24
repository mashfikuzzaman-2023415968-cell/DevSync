/** Agreements, plan changes and the payment timeline (§25.5; D370–D373, D390, D423). Everything
 * sits under `["projects", id]`, so a money or team action refreshes it too. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  Agreement,
  AgreementEdit,
  AgreementVersions,
  PaymentTimeline,
  PlanChange,
  PlanChangeBody,
  PlanChanges,
} from "@/api/types";

export const agreementKeys = {
  one: (projectId: string, version: number | null) =>
    ["projects", projectId, "agreement", version ?? "current"] as const,
  versions: (projectId: string) => ["projects", projectId, "agreement-versions"] as const,
  changes: (projectId: string) => ["projects", projectId, "plan-changes"] as const,
  timeline: (projectId: string) => ["projects", projectId, "payment-timeline"] as const,
};

export function useAgreement(projectId: string, version: number | null = null, enabled = true) {
  return useQuery({
    queryKey: agreementKeys.one(projectId, version),
    queryFn: () =>
      api<Agreement>(
        `/projects/${projectId}/agreement${version === null ? "" : `/versions/${String(version)}`}`,
      ),
    enabled,
  });
}

export function useAgreementVersions(projectId: string) {
  return useQuery({
    queryKey: agreementKeys.versions(projectId),
    queryFn: () => api<AgreementVersions>(`/projects/${projectId}/agreement/versions`),
  });
}

function useProjectMutation<V, R>(projectId: string, fn: (vars: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: fn,
    onSettled: () => qc.invalidateQueries({ queryKey: ["projects", projectId] }),
  });
}

export function useAcceptAgreement(projectId: string) {
  return useProjectMutation(projectId, (version: number) =>
    api<Agreement>(`/projects/${projectId}/agreement/accept`, {
      method: "POST",
      body: { version },
    }),
  );
}

export function useEditAgreement(projectId: string) {
  return useProjectMutation(projectId, (body: AgreementEdit) =>
    api<Agreement>(`/projects/${projectId}/agreement`, { method: "PATCH", body }),
  );
}

export function usePlanChanges(projectId: string) {
  return useQuery({
    queryKey: agreementKeys.changes(projectId),
    queryFn: () => api<PlanChanges>(`/projects/${projectId}/plan-changes`),
  });
}

export function useProposeChange(projectId: string) {
  return useProjectMutation(projectId, (body: PlanChangeBody) =>
    api<PlanChange>(`/projects/${projectId}/plan-changes`, { method: "POST", body }),
  );
}

export type Verb = "approve" | "reject" | "withdraw";

export function useAnswerChange(projectId: string) {
  return useProjectMutation(
    projectId,
    ({ id, verb, note, key }: { id: string; verb: Verb; note?: string; key: string }) =>
      api<PlanChange>(`/plan-changes/${id}/${verb}`, {
        method: "POST",
        headers: { "Idempotency-Key": key },
        ...(verb === "withdraw" ? {} : { body: note ? { note } : {} }),
      }),
  );
}

export function usePaymentTimeline(projectId: string, enabled: boolean) {
  return useQuery({
    queryKey: agreementKeys.timeline(projectId),
    queryFn: () => api<PaymentTimeline>(`/projects/${projectId}/payments/timeline`),
    enabled,
  });
}
