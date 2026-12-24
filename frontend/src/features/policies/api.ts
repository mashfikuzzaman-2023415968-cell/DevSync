/** Policies (§25.4): the public documents, and what the signed-in person accepted. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, API_BASE } from "@/api/client";
import type { components } from "@/api/schema";
import { meKey } from "@/features/auth/api";

type Schemas = components["schemas"];
export type PolicyKind = Schemas["PolicyKind"];
export type PolicyList = Schemas["PolicyList"];
export type Policy = Schemas["PolicyDocumentOut"];
export type PolicySection = Schemas["Section"];
export type PolicyBlock = PolicySection["blocks"][number];
export type PolicyStatus = Schemas["PolicyStatusOut"];
export type PolicyVersions = Schemas["PolicyVersions"];

/** Short names and pages; the documents' full titles come from the server. */
export const POLICIES: Record<PolicyKind, { name: string; page: string }> = {
  RIGHTS_POLICY: { name: "Rights and dispute policy", page: "/policies/rights" },
  TERMS_OF_USE: { name: "Terms of use", page: "/terms" },
  PRIVACY_NOTICE: { name: "Privacy notice", page: "/privacy" },
};
export const POLICY_KINDS = Object.keys(POLICIES) as PolicyKind[];

export const policyKeys = {
  list: ["policies"] as const,
  one: (kind: PolicyKind, version: number | null) => ["policies", kind, version] as const,
  status: ["me", "policy-status"] as const,
};

export function usePolicies() {
  return useQuery({ queryKey: policyKeys.list, queryFn: () => api<PolicyList>("/policies") });
}

/** One version, or the current one. */
export function usePolicy(kind: PolicyKind, version: number | null = null, enabled = true) {
  return useQuery({
    enabled,
    queryKey: policyKeys.one(kind, version),
    queryFn: () =>
      api<Policy>(
        version === null ? `/policies/${kind}` : `/policies/${kind}/versions/${String(version)}`,
      ),
  });
}

export function usePolicyStatus(enabled = true) {
  return useQuery({
    queryKey: policyKeys.status,
    enabled,
    queryFn: () => api<PolicyStatus>("/me/policy-status"),
  });
}

export function useAcceptPolicies() {
  const qc = useQueryClient();
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: (versions: PolicyVersions) =>
      api<PolicyStatus>("/me/policy-acceptances", {
        method: "POST",
        body: { versions, accept_policy: true, accept_role: true },
      }),
    onSuccess: async (status) => {
      qc.setQueryData(policyKeys.status, status);
      await qc.invalidateQueries({ queryKey: meKey, exact: true, refetchType: "all" });
    },
    // The page showed an older version: read the current ones before the next try.
    onError: () => qc.invalidateQueries({ queryKey: policyKeys.list }),
  });
}

export function downloadUrl(kind: PolicyKind, version: number): string {
  return `${API_BASE}/policies/${kind}/versions/${String(version)}/download`;
}
