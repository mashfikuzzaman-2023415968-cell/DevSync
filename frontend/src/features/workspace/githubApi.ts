/** A project's GitHub repository (spec §10.2, §13.5 #38; D316, D319). A sync is a job: the page
 * follows it, then reads the result once. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type { GithubEvidence, JobOut } from "@/api/types";

const POLL_MS = 1500;
export const githubKey = (projectId: string) => ["projects", projectId, "github"] as const;

export function useGithub(projectId: string) {
  return useQuery({
    queryKey: githubKey(projectId),
    queryFn: () => api<GithubEvidence>(`/projects/${projectId}/github`),
    staleTime: 30_000,
    // Somebody else's sync, or the scheduled one.
    refetchInterval: (q) => (q.state.data?.sync.status === "RUNNING" ? 5000 : false),
  });
}

export function useLinkRepo(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (repo_url: string | null) =>
      api<GithubEvidence>(`/projects/${projectId}/github`, { method: "PUT", body: { repo_url } }),
    onSuccess: (data) => {
      qc.setQueryData(githubKey(projectId), data);
    },
  });
}

export function useSyncNow(projectId: string) {
  const qc = useQueryClient();
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useQuery({
    queryKey: ["jobs", jobId],
    enabled: jobId !== null,
    queryFn: () => api<JobOut>(`/jobs/${jobId ?? ""}`),
    refetchInterval: POLL_MS,
  });
  const status = jobId ? job.data?.status : undefined;
  useEffect(() => {
    if (!status || status === "QUEUED" || status === "RUNNING") return;
    setJobId(null);
    void qc.invalidateQueries({ queryKey: githubKey(projectId) });
  }, [status, qc, projectId]);
  const start = useMutation({
    mutationFn: () =>
      api<{ job_id: string }>(`/projects/${projectId}/github/sync`, { method: "POST" }),
    onSuccess: (r) => {
      setJobId(r.job_id);
    },
    // Also after a 429: when Sync opens again comes from the server.
    onSettled: () => qc.invalidateQueries({ queryKey: githubKey(projectId) }),
  });
  return { start, syncing: start.isPending || jobId !== null };
}
