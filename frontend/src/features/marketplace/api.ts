/** Marketplace search, recommendations and the public project detail (spec §10, §9.16). */
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { ProjectCardPage, ProjectDetail, RecommendedProject } from "@/api/types";

export interface SearchFilters {
  q?: string;
  skills?: string[];
  budget_min?: number | undefined;
  budget_max?: number | undefined;
  deadline_max?: number | undefined;
  team_size?: number | undefined;
  /** A slot skill name: projects with a slot needing it. */
  role?: string | undefined;
  /** Hours a week I can commit: projects whose period fits them (server-side, §9.17). */
  hours?: number | undefined;
  /** The client filters (§25.3.7). */
  client_min_rating?: number | undefined;
  client_min_projects?: number | undefined;
  client_no_open_disputes?: boolean;
  include_new_clients?: boolean;
  sort?: string;
}

const keys = {
  search: (f: SearchFilters) => ["projects", "search", f] as const,
  recommended: ["projects", "recommended"] as const,
  publicProject: (id: string) => ["public-project", id] as const,
};

/** Build a `/projects/search` query string from the filters and an optional cursor. */
function searchPath(f: SearchFilters, cursor: string | null): string {
  const p = new URLSearchParams();
  if (f.q) p.set("q", f.q);
  for (const s of f.skills ?? []) p.append("skills", s);
  if (f.budget_min != null) p.set("budget_min", String(f.budget_min));
  if (f.budget_max != null) p.set("budget_max", String(f.budget_max));
  if (f.deadline_max != null) p.set("deadline_max", String(f.deadline_max));
  if (f.team_size != null) p.set("team_size", String(f.team_size));
  if (f.role) p.set("role", f.role);
  if (f.hours != null) p.set("hours", String(f.hours));
  if (f.client_min_rating != null) p.set("client_min_rating", String(f.client_min_rating));
  if (f.client_min_projects) p.set("client_min_projects", String(f.client_min_projects));
  if (f.client_no_open_disputes) p.set("client_no_open_disputes", "true");
  if (f.include_new_clients === false) p.set("include_new_clients", "false");
  if (f.sort) p.set("sort", f.sort);
  if (cursor) p.set("cursor", cursor);
  const qs = p.toString();
  return `/projects/search${qs ? `?${qs}` : ""}`;
}

export function useProjectSearch(filters: SearchFilters) {
  return useInfiniteQuery({
    queryKey: keys.search(filters),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => api<ProjectCardPage>(searchPath(filters, pageParam)),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useRecommended() {
  return useQuery({
    queryKey: keys.recommended,
    staleTime: 5 * 60_000,
    queryFn: () => api<RecommendedProject[]>("/projects/recommended"),
  });
}

/** The public list of projects open for bids (anyone; spec §13.5 #6). */
export function usePublicProjects(q: string) {
  return useInfiniteQuery({
    queryKey: ["public-projects", q] as const,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => {
      const p = new URLSearchParams();
      if (q) p.set("q", q);
      if (pageParam) p.set("cursor", pageParam);
      const qs = p.toString();
      return api<ProjectCardPage>(`/public/projects${qs ? `?${qs}` : ""}`);
    },
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

/** A single open project with its slots and published plan, for the bid sheet (works for guests
 * and developers; who the client is comes only for signed-in callers). */
export function usePublicProject(id: string) {
  return useQuery({
    queryKey: keys.publicProject(id),
    queryFn: () => api<ProjectDetail>(`/public/projects/${id}`),
  });
}
