/** What the Content panels share. */
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import type { AdminSkill, CodingChallenge } from "@/api/types";

export const message = (e: unknown) =>
  e instanceof ApiError ? e.message : "That didn’t work. Try again.";

export const keys = {
  skills: ["admin-skills"] as const,
  /** Every query about challenges starts with this, so one invalidation refreshes them all. */
  challenges: ["admin-challenges"] as const,
  tests: (id: string) => ["admin-challenges", id, "tests"] as const,
  solution: (id: string) => ["admin-challenges", id, "solution"] as const,
};

export function useSkills() {
  return useQuery({ queryKey: keys.skills, queryFn: () => api<AdminSkill[]>("/admin/skills") });
}

export function useChallenges() {
  return useQuery({
    queryKey: keys.challenges,
    queryFn: () => api<CodingChallenge[]>("/admin/coding-challenges"),
  });
}
