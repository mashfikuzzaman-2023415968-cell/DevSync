/**
 * Reputation tools (§9.1, §13.5 screen 50; D92, D279, D305). Find a developer by name or email;
 * their breakdown uses the paper's terms and equations (admins only, §13.10) next to the plain
 * names, with the latest changes and the reason for each. "Recalculate" (one developer) and
 * "Recalculate everyone" ask for an authenticator code and queue a job the jobs list shows.
 */
import { useQuery } from "@tanstack/react-query";
import { Medal } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router";
import { api, ApiError } from "@/api/client";
import type { AdminJobQueued, AdminReputation as Rep, AdminUserList } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FilterBar } from "@/components/ui/FilterBar";
import { toast } from "@/components/ui/toast-store";
import { formatDate, formatScore } from "@/lib/format";
import { StepUpAction } from "../StepUpAction";

function recalculate(userId: string | null) {
  return api<AdminJobQueued>("/admin/reputation/recalculate", {
    method: "POST",
    body: userId ? { user_id: userId } : {},
  });
}

function RecalculateEveryone() {
  return (
    <StepUpAction
      trigger={<Button variant="outline">Recalculate everyone</Button>}
      title="Recalculate everyone’s reputation"
      description="Every developer with a history is recalculated from the active settings. It runs in the background (up to 30 minutes); you’ll be asked for an authenticator code."
      actionLabel="Start recalculation"
      onConfirm={async () => {
        await recalculate(null);
        toast({
          tone: "success",
          title: "Recalculation queued",
          description: "It runs in the background.",
        });
      }}
    />
  );
}

export function ReputationSearch() {
  const [params] = useSearchParams();
  const q = params.get("q") ?? "";
  const found = useQuery({
    queryKey: ["admin-reputation-search", q],
    enabled: q.length > 0,
    queryFn: () => api<AdminUserList>(`/admin/users?role=DEVELOPER&q=${encodeURIComponent(q)}`),
  });
  return (
    <>
      <PageHeader
        title="Reputation"
        description="Look up a developer’s reputation, see why it changed, and recalculate it from the active settings."
        action={<RecalculateEveryone />}
      />
      <FilterBar search={{ param: "q", label: "Find a developer by name or email" }} />
      <Card>
        {!q ? (
          <EmptyState
            icon={<Medal className="size-6" aria-hidden="true" />}
            title="Find a developer"
            description="Search above to open their reputation breakdown."
          />
        ) : found.isPending ? (
          <div className="flex flex-col gap-3 p-5">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : found.isError ? (
          <ErrorState
            requestId={found.error instanceof ApiError ? found.error.requestId : null}
            onRetry={() => void found.refetch()}
          />
        ) : found.data.items.length === 0 ? (
          <EmptyState
            icon={<Medal className="size-6" aria-hidden="true" />}
            title="No developer matches"
            description="Try part of the name or the whole email address."
          />
        ) : (
          <ul className="flex flex-col divide-y divide-border px-5">
            {found.data.items.map((u) => (
              <li key={u.id}>
                <Link
                  to={`/admin/reputation/${u.id}`}
                  className="flex min-h-14 flex-col justify-center py-2 hover:text-primary"
                >
                  <span className="text-body-sm font-medium text-text">{u.display_name}</span>
                  <span className="text-caption text-text-muted">{u.email}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

const score = (v: string | null | undefined) =>
  v === null || v === undefined ? "None yet" : formatScore(Number(v));

export function ReputationPage() {
  const { userId = "" } = useParams();
  const q = useQuery({
    queryKey: ["admin-reputation", userId],
    queryFn: () => api<Rep>(`/admin/reputation/${userId}`),
  });
  if (q.isPending) return <Skeleton className="h-96" />;
  if (q.isError) {
    return (
      <Card>
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  }
  const r = q.data;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[{ label: "Reputation", to: "/admin/reputation" }, { label: r.name }]}
          />
        }
        title={r.name}
        description={
          r.reputation
            ? `${String(r.reputation.completed_projects)} completed projects for ${String(r.reputation.distinct_clients)} clients${r.reputation.is_newcomer ? "; still a newcomer" : ""}.`
            : "No public profile, so only the change log is shown."
        }
        action={
          <StepUpAction
            trigger={<Button>Recalculate</Button>}
            title={`Recalculate ${r.name}’s reputation`}
            description="Their reputation is recalculated from their history and the active settings, in the background. You’ll be asked for an authenticator code."
            actionLabel="Recalculate"
            onConfirm={async () => {
              await recalculate(r.developer_id);
              toast({ tone: "success", title: "Recalculation queued" });
            }}
          />
        }
      />
      <div className="flex flex-col gap-6">
        <Card>
          <CardHeader
            title="Breakdown"
            description="Scores out of 100, with the [PCS] equation each comes from."
          />
          <div className="overflow-x-auto px-5 pb-5">
            <table className="w-full text-body-sm">
              <caption className="sr-only">Reputation parameters</caption>
              <thead>
                <tr className="border-b border-border text-left text-text-muted">
                  <th scope="col" className="py-1.5 font-medium">
                    Parameter
                  </th>
                  <th scope="col" className="py-1.5 font-medium">
                    Term
                  </th>
                  <th scope="col" className="py-1.5 font-medium">
                    From
                  </th>
                  <th scope="col" className="py-1.5 text-right font-medium">
                    Score
                  </th>
                </tr>
              </thead>
              <tbody>
                {r.terms.map((t) => (
                  <tr key={t.parameter} className="border-b border-border last:border-0">
                    <td className="py-1.5 text-text">{t.name}</td>
                    <td className="py-1.5 font-mono text-caption text-text">{t.symbol}</td>
                    <td className="py-1.5 text-text-muted">{t.equations}</td>
                    <td className="py-1.5 text-right tabular text-text">{score(t.value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        <Card>
          <CardHeader
            title="Changes"
            description="The latest 50, newest first, with the reason the developer reads."
          />
          {r.log.length === 0 ? (
            <p className="px-5 pb-5 text-body-sm text-text-muted">
              No changes yet: no completed project.
            </p>
          ) : (
            <ul className="flex flex-col divide-y divide-border px-5 pb-2">
              {r.log.map((l, i) => (
                <li key={i} className="py-3">
                  <p className="text-body-sm text-text">
                    <span className="font-mono text-caption">{l.change.parameter}</span>{" "}
                    <span className="tabular">
                      {score(l.change.old)} → {score(l.change.new)}
                    </span>
                    {l.change.capped ? <span className="text-text-muted"> (limited)</span> : null}
                  </p>
                  <p className="text-caption text-text-muted">
                    {l.project_label}, <span data-volatile>{formatDate(l.at)}</span>
                  </p>
                  <p className="mt-1 text-body-sm text-text-muted">{l.change.reason}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
