/** Client analytics (spec §10.2 `GET /me/client-analytics`, screen 28). */
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { ClientAnalyticsView } from "@/api/types";

export function useClientAnalytics() {
  return useQuery({
    queryKey: ["client-analytics"],
    queryFn: () => api<ClientAnalyticsView>("/me/client-analytics"),
  });
}
