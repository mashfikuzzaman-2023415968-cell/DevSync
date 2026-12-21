/**
 * Review hooks (spec §10.2 Reviews; D224–D226, D240, D247). Writes never update the cache
 * optimistically: a review exists only when the server says so. A submit or a contest refreshes
 * everything the project shows (the last review completes the project).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  ClientReputationView,
  ContestBody,
  ContestView,
  PostMortem,
  ReviewBody,
  ReviewListView,
  ReviewStatusView,
  ReviewView,
} from "@/api/types";

export const reviewKeys = {
  status: (projectId: string) => ["projects", projectId, "reviews", "status"] as const,
  list: (projectId: string) => ["projects", projectId, "reviews", "list"] as const,
  postMortem: (projectId: string) => ["projects", projectId, "post-mortem"] as const,
  client: (clientId: string) => ["clients", clientId, "reputation"] as const,
};

export function useReviewStatus(projectId: string) {
  return useQuery({
    queryKey: reviewKeys.status(projectId),
    queryFn: () => api<ReviewStatusView>(`/projects/${projectId}/reviews/pending`),
  });
}

export function useReviews(projectId: string) {
  return useQuery({
    queryKey: reviewKeys.list(projectId),
    queryFn: () => api<ReviewListView>(`/projects/${projectId}/reviews`),
  });
}

/** Refetch without waiting: the dialog's toast and close run while it is still mounted (D222). */
function useRefresh(projectId: string) {
  const qc = useQueryClient();
  return () => {
    void Promise.all([
      qc.invalidateQueries({ queryKey: ["projects", projectId] }),
      qc.invalidateQueries({ queryKey: ["projects", "mine"] }),
      qc.invalidateQueries({ queryKey: ["clients"] }),
    ]);
  };
}

export function useSubmitReview(projectId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: (body: ReviewBody) =>
      api<ReviewView>(`/projects/${projectId}/reviews`, { method: "POST", body }),
    onSuccess: refresh,
  });
}

export function useContest(projectId: string) {
  const refresh = useRefresh(projectId);
  return useMutation({
    meta: { inlineErrors: true },
    mutationFn: ({ reviewId, body }: { reviewId: string; body: ContestBody }) =>
      api<ContestView>(`/reviews/${reviewId}/contest`, { method: "POST", body }),
    onSuccess: refresh,
  });
}

export function usePostMortem(projectId: string) {
  return useQuery({
    queryKey: reviewKeys.postMortem(projectId),
    queryFn: () => api<PostMortem>(`/projects/${projectId}/post-mortem`),
  });
}

export function useClientReputation(clientId: string | null | undefined) {
  return useQuery({
    queryKey: reviewKeys.client(clientId ?? ""),
    queryFn: () => api<ClientReputationView>(`/clients/${clientId ?? ""}/reputation`),
    enabled: Boolean(clientId),
  });
}
