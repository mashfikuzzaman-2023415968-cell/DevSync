/**
 * Money hooks (spec §10.2 Money, Milestones, Splits, Disputes; D183–D199, D215–D217).
 *
 * - Reads: the wallet and its entries, a project's payments overview (role-shaped, with the
 *   caller's flags), a milestone's rounds and split, a developer's earnings and a client's
 *   reviews waiting.
 * - Writes never update the cache optimistically: money changes only when the server says so.
 *   Every success refreshes everything the project shows (`["projects", id]`: plan, payments,
 *   dashboard, risks, activity) and the wallet.
 * - Money writes that move funds (deposit, fund, start, approve) send one `Idempotency-Key` per
 *   intent: `useIntentKey` keeps the same key across retries of one dialog and makes a new one
 *   after a success or when the dialog closes (§10.1, D182).
 */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef } from "react";
import { api } from "@/api/client";
import { disputeKeys } from "@/features/disputes/api";
import type {
  ApprovalResult,
  ApproveBody,
  AwaitingApproval,
  ChangesBody,
  Dispute,
  DisputeBody,
  Earnings,
  EscrowResult,
  Payments,
  SplitView,
  Submission,
  SubmitBody,
  Wallet,
  WalletPage,
} from "@/api/types";

export const moneyKeys = {
  wallet: ["wallet"] as const,
  walletLines: ["wallet", "lines"] as const,
  payments: (projectId: string) => ["projects", projectId, "payments"] as const,
  submissions: (projectId: string, milestoneId: string) =>
    ["projects", projectId, "submissions", milestoneId] as const,
  split: (projectId: string, milestoneId: string) =>
    ["projects", projectId, "split", milestoneId] as const,
  earnings: (filters: EarningsFilters) => ["earnings", filters] as const,
  awaiting: ["awaiting-approval"] as const,
};

/** One Idempotency-Key per intent: the same across retries, a fresh one after `reset()`. */
export function useIntentKey(): { key: () => string; reset: () => void } {
  const current = useRef<string | null>(null);
  const key = useCallback(() => {
    current.current ??= crypto.randomUUID();
    return current.current;
  }, []);
  const reset = useCallback(() => {
    current.current = null;
  }, []);
  return { key, reset };
}

/** Refetch everything a money action changes. It starts the refetch and does not wait for it:
 * the fresh data often removes the control that started the action (a funded milestone loses
 * its "Fund escrow" button), and TanStack Query drops the callbacks passed to `mutate()` once
 * that component unmounts. Settling first lets the caller's toast and dialog close run while it
 * is still on screen (Phase 10 gate, D222). */
function useRefresh(projectId?: string) {
  const qc = useQueryClient();
  return () => {
    void Promise.all([
      projectId ? qc.invalidateQueries({ queryKey: ["projects", projectId] }) : null,
      qc.invalidateQueries({ queryKey: moneyKeys.wallet }),
      qc.invalidateQueries({ queryKey: moneyKeys.awaiting }),
      qc.invalidateQueries({ queryKey: ["earnings"] }),
      qc.invalidateQueries({ queryKey: ["projects", "mine"] }),
      // A split objection opens a dispute: the Disputes tab, its count and client Disputes.
      qc.invalidateQueries({ queryKey: disputeKeys.all }),
    ]);
  };
}

// --------------------------------------------------------------------------- wallet

export function useWallet(enabled = true) {
  return useQuery({
    queryKey: moneyKeys.wallet,
    queryFn: () => api<Wallet>("/wallet"),
    enabled,
  });
}

export function useWalletLines() {
  return useInfiniteQuery({
    queryKey: moneyKeys.walletLines,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      api<WalletPage>(
        `/wallet/transactions${pageParam ? `?cursor=${encodeURIComponent(pageParam)}` : ""}`,
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
}

export function useDeposit() {
  const refresh = useRefresh();
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({ amount, key }: { amount: number; key: string }) =>
      api<Wallet>("/wallet/deposit", {
        method: "POST",
        body: { amount_paisa: amount },
        headers: { "Idempotency-Key": key },
      }),
    onSuccess: refresh,
  });
}

// --------------------------------------------------------------------------- a project's money

export function usePayments(projectId: string, enabled = true) {
  return useQuery({
    queryKey: moneyKeys.payments(projectId),
    queryFn: () => api<Payments>(`/projects/${projectId}/payments`),
    enabled,
  });
}

export function useFund(projectId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({
      milestoneId,
      gross,
      key,
    }: {
      milestoneId: string;
      gross: number;
      key: string;
    }) =>
      api<EscrowResult>(`/milestones/${milestoneId}/escrow/fund`, {
        method: "POST",
        body: { expected_gross_paisa: gross },
        headers: { "Idempotency-Key": key },
      }),
    onSuccess: refresh,
  });
}

// --------------------------------------------------------------------------- review

export function useSubmissions(projectId: string, milestoneId: string, enabled = true) {
  return useQuery({
    queryKey: moneyKeys.submissions(projectId, milestoneId),
    queryFn: () => api<Submission[]>(`/milestones/${milestoneId}/submissions`),
    enabled,
  });
}

export function useSubmitMilestone(projectId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({ milestoneId, body }: { milestoneId: string; body: SubmitBody }) =>
      api<Submission>(`/milestones/${milestoneId}/submissions`, { method: "POST", body }),
    onSuccess: refresh,
  });
}

export function useApprove(projectId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({
      submissionId,
      body,
      key,
    }: {
      submissionId: string;
      body: ApproveBody;
      key: string;
    }) =>
      api<ApprovalResult>(`/submissions/${submissionId}/approve`, {
        method: "POST",
        body,
        headers: { "Idempotency-Key": key },
      }),
    onSuccess: refresh,
  });
}

export function useRequestChanges(projectId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({ submissionId, body }: { submissionId: string; body: ChangesBody }) =>
      api<Submission>(`/submissions/${submissionId}/request-changes`, { method: "POST", body }),
    onSuccess: refresh,
  });
}

export function useOpenDispute(projectId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: (body: DisputeBody) => api<Dispute>("/disputes", { method: "POST", body }),
    onSuccess: refresh,
  });
}

// --------------------------------------------------------------------------- splits

export function useSplit(projectId: string, milestoneId: string, enabled = true) {
  return useQuery({
    queryKey: moneyKeys.split(projectId, milestoneId),
    queryFn: () => api<SplitView>(`/milestones/${milestoneId}/split`),
    enabled,
  });
}

/** `version` is the split's current version when re-proposing (If-Match), null the first time. */
export function useProposeSplit(projectId: string, milestoneId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({ shares, version }: { shares: Record<string, number>; version: number | null }) =>
      api<SplitView>(`/milestones/${milestoneId}/split`, {
        method: "POST",
        body: {
          shares: Object.entries(shares).map(([member_id, share_bp]) => ({ member_id, share_bp })),
        },
        ...(version !== null ? { headers: { "If-Match": String(version) } } : {}),
      }),
    onSuccess: refresh,
  });
}

export function useAgreeSplit(projectId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({ splitId, version }: { splitId: string; version: number }) =>
      api<SplitView>(`/splits/${splitId}/agree`, {
        method: "POST",
        body: {},
        headers: { "If-Match": String(version) },
      }),
    onSuccess: refresh,
  });
}

export function useObjectSplit(projectId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({
      splitId,
      version,
      reason,
    }: {
      splitId: string;
      version: number;
      reason: string;
    }) =>
      api<SplitView>(`/splits/${splitId}/object`, {
        method: "POST",
        body: { reason },
        headers: { "If-Match": String(version) },
      }),
    onSuccess: refresh,
  });
}

// --------------------------------------------------------------------------- earnings, reviews

export interface EarningsFilters {
  project_id?: string;
  from?: string;
  to?: string;
}

export function earningsQuery(filters: EarningsFilters, cursor?: string | null): string {
  const params = new URLSearchParams();
  const entries: [string, string | undefined][] = [
    ["project_id", filters.project_id],
    ["from", filters.from],
    ["to", filters.to],
  ];
  for (const [k, v] of entries) if (v) params.set(k, v);
  if (cursor) params.set("cursor", cursor);
  const q = params.toString();
  return q ? `?${q}` : "";
}

export function useEarnings(filters: EarningsFilters = {}, enabled = true) {
  return useInfiniteQuery({
    queryKey: moneyKeys.earnings(filters),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => api<Earnings>(`/me/earnings${earningsQuery(filters, pageParam)}`),
    getNextPageParam: (last) => last.next_cursor ?? null,
    enabled,
  });
}

export function useAwaitingApproval(enabled = true) {
  return useQuery({
    queryKey: moneyKeys.awaiting,
    queryFn: () => api<AwaitingApproval>("/me/awaiting-approval"),
    enabled,
  });
}
