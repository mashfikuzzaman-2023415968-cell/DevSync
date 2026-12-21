/** A client's public record, their responses and the developer's saved filters (§25.3). */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  ClientRecord,
  ClientReviewPage,
  ClientTrustHistory,
  ProjectPaymentsPage,
  ReviewResponse,
  SearchPreferences,
  SearchPreferencesInput,
} from "@/api/types";

const PREFERENCES = ["me", "search-preferences"] as const;

export function useClientProfile(id: string) {
  return useQuery({
    queryKey: ["clients", id, "profile"],
    queryFn: () => api<ClientRecord>(`/clients/${id}/profile`),
  });
}

export function useClientHistory(id: string) {
  return useQuery({
    queryKey: ["clients", id, "history"],
    queryFn: () => api<ClientTrustHistory>(`/clients/${id}/reputation/history`),
  });
}

const page = (path: string, cursor: string | null) =>
  cursor ? `${path}?cursor=${encodeURIComponent(cursor)}` : path;

export function useClientReviews(id: string) {
  return useInfiniteQuery({
    queryKey: ["clients", id, "reviews"],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => api<ClientReviewPage>(page(`/clients/${id}/reviews`, pageParam)),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function usePaymentRecords(id: string) {
  return useInfiniteQuery({
    queryKey: ["clients", id, "payment-records"],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      api<ProjectPaymentsPage>(page(`/clients/${id}/payment-records`, pageParam)),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useRespond(clientId: string) {
  const qc = useQueryClient();
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({ reviewId, body }: { reviewId: string; body: string }) =>
      api<ReviewResponse>(`/reviews/${reviewId}/response`, { method: "POST", body: { body } }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["clients", clientId, "reviews"] }),
  });
}

export function useSearchPreferences() {
  return useQuery({
    queryKey: PREFERENCES,
    queryFn: () => api<SearchPreferences>("/me/search-preferences"),
  });
}

export function useSavePreferences() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SearchPreferencesInput) =>
      api<SearchPreferences>("/me/search-preferences", { method: "PUT", body }),
    onSuccess: (saved) => {
      qc.setQueryData(PREFERENCES, saved);
    },
  });
}
