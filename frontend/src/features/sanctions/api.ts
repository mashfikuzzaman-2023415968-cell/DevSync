/** Sanctions for the person (§25.10 `/me/sanctions`) and for admins. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  AdminUserSanctions,
  DirectSanctionBody,
  MySanctions,
  SanctionAppealBody,
  SanctionAppealDecisionBody,
  SanctionAppealQueue,
} from "@/api/types";

export const sanctionKeys = {
  mine: ["me", "sanctions"] as const,
  of: (userId: string) => ["admin-users", "sanctions", userId] as const,
  appeals: ["admin-users", "sanction-appeals"] as const,
};

export function useMySanctions() {
  return useQuery({
    queryKey: sanctionKeys.mine,
    queryFn: () => api<MySanctions>("/me/sanctions"),
  });
}

export function useSanctionAppeal(sanctionId: string) {
  const qc = useQueryClient();
  const done = (next: MySanctions) => {
    qc.setQueryData(sanctionKeys.mine, next);
  };
  const file = useMutation({
    meta: { inlineErrors: true },
    mutationFn: (body: SanctionAppealBody) =>
      api<MySanctions>(`/me/sanctions/${sanctionId}/appeal`, { method: "POST", body }),
    onSuccess: done,
  });
  const withdraw = useMutation({
    meta: { inlineErrors: true },
    mutationFn: () =>
      api<MySanctions>(`/me/sanctions/${sanctionId}/appeal/withdraw`, { method: "POST" }),
    onSuccess: done,
  });
  return { file, withdraw };
}

export function useUserSanctions(userId: string) {
  return useQuery({
    queryKey: sanctionKeys.of(userId),
    queryFn: () => api<AdminUserSanctions>(`/admin/users/${userId}/sanctions`),
  });
}

export function useSanctionAppeals() {
  return useQuery({
    queryKey: sanctionKeys.appeals,
    queryFn: () => api<SanctionAppealQueue>("/admin/sanction-appeals"),
  });
}

const post = (path: string, body: unknown) =>
  api<AdminUserSanctions>(path, { method: "POST", body });

export const issueSanction = (userId: string, body: DirectSanctionBody) =>
  post(`/admin/users/${userId}/sanctions`, body);
export const liftSanction = (id: string, reason: string) =>
  post(`/admin/sanctions/${id}/lift`, { reason });
export const changeSenior = (userId: string, senior: boolean, reason: string) =>
  post(`/admin/users/${userId}/senior`, { senior, reason });
export const claimSanctionAppeal = (id: string) =>
  post(`/admin/sanction-appeals/${id}/claim`, { no_conflict: true });
export const decideSanctionAppeal = (id: string, body: SanctionAppealDecisionBody) =>
  post(`/admin/sanction-appeals/${id}/decision`, body);
