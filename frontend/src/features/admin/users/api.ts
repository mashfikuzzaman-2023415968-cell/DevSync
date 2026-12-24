/** Users for admins (§10.2 Admin, screen 44; D270, D275, D294). */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  AccountAction,
  AdminUserDetail,
  AdminUserList,
  CreateAdminResult,
  SanctionBody,
  SuspensionBody,
  VerificationItem,
  VerificationList,
} from "@/api/types";

export const userKeys = {
  all: ["admin-users"] as const,
  list: (query: string) => ["admin-users", "list", query] as const,
  one: (id: string) => ["admin-users", "one", id] as const,
  verifications: (kind: string) => ["admin-users", "verifications", kind] as const,
};

const withCursor = (path: string, cursor: string | null) =>
  cursor ? `${path}${path.includes("?") ? "&" : "?"}cursor=${encodeURIComponent(cursor)}` : path;

export function useUserList(query: string, cursor: string | null) {
  return useQuery({
    queryKey: userKeys.list(`${query}|${cursor ?? ""}`),
    queryFn: () => api<AdminUserList>(withCursor(`/admin/users${query}`, cursor)),
  });
}

export function useUser(id: string) {
  return useQuery({
    queryKey: userKeys.one(id),
    queryFn: () => api<AdminUserDetail>(`/admin/users/${id}`),
  });
}

export function useVerifications(kind: "CERTIFICATE" | "EXTERNAL_REVIEW" | null) {
  return useQuery({
    queryKey: userKeys.verifications(kind ?? "ALL"),
    queryFn: () => api<VerificationList>(`/admin/verifications${kind ? `?kind=${kind}` : ""}`),
  });
}

export function suspendAccount(id: string, sanction: SanctionBody) {
  const { days, reason, policy_sections, factors } = sanction;
  const body = { days: days ?? 0, reason, policy_sections, factors } satisfies SuspensionBody;
  return api<AccountAction>(`/admin/users/${id}/suspend`, { method: "POST", body });
}

export function restoreAccount(id: string, reason: string) {
  return api<AccountAction>(`/admin/users/${id}/restore`, { method: "POST", body: { reason } });
}

export function inviteAdmin(email: string, displayName: string) {
  return api<CreateAdminResult>("/admin/admins", {
    method: "POST",
    body: { email, display_name: displayName },
  });
}

export function decideVerification(
  item: Pick<VerificationItem, "id" | "kind">,
  verify: boolean,
  reason: string | null,
) {
  const area = item.kind === "CERTIFICATE" ? "certificates" : "external-reviews";
  return api<VerificationItem>(`/admin/${area}/${item.id}/${verify ? "verify" : "reject"}`, {
    method: "POST",
    body: { reason },
  });
}

export function useRefreshUsers() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: userKeys.all });
}
