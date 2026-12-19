/**
 * The Evidence tab's GitHub section (spec §13.5 #38; D316–D320): the linked public repository, how
 * the last sync went, what each member did there since the project started, and the logins that
 * belong to nobody in the team. The client and the team lead link a repository; everyone here may
 * sync, once every ten minutes. Work counts for a member only through their own GitHub username.
 */
import { ExternalLink, GitPullRequest, RefreshCw } from "lucide-react";
import { useEffect, useState, type SyntheticEvent } from "react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import type { GithubEvidence, GithubMember } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState } from "@/components/ui/Feedback";
import { Field } from "@/components/ui/Field";
import { ConfirmDialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { messageFor } from "@/features/auth/errors";
import { formatDateTime } from "@/lib/format";
import { useWorkspace } from "./context";
import { useGithub, useLinkRepo, useSyncNow } from "./githubApi";
import { EVIDENCE_NOTE, SYNC_TONE, syncText } from "./githubLabels";

type Stats = NonNullable<GithubMember["stats"]>;
const COLUMNS: [keyof Stats, string][] = [
  ["merged_prs", "Merged PRs"],
  ["opened_prs", "Opened PRs"],
  ["reviews_given", "Reviews given"],
  ["active_days", "Active days"],
  ["commits", "Commits"],
];

export function GithubCard({ projectId }: { projectId: string }) {
  const q = useGithub(projectId);
  return (
    <Card>
      <CardHeader title="GitHub" description={EVIDENCE_NOTE} />
      <div className="px-5 pb-5 pt-3">
        {q.isPending ? (
          <div aria-busy="true" aria-label="Loading GitHub evidence">
            <Skeleton className="h-32 w-full" />
          </div>
        ) : q.isError ? (
          <ErrorState
            title="The GitHub evidence didn’t load"
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        ) : (
          <Repository projectId={projectId} data={q.data} />
        )}
      </div>
    </Card>
  );
}

function Repository({ projectId, data }: { projectId: string; data: GithubEvidence }) {
  const [changing, setChanging] = useState(false);
  if (data.repo_url === null)
    return data.can_link ? (
      <RepoForm projectId={projectId} current={null} />
    ) : (
      <EmptyState
        icon={<GitPullRequest />}
        title="No repository linked"
        description="The client or the team lead can link the project’s public GitHub repository."
      />
    );
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <a
            href={data.repo_url}
            target="_blank" // forbidden-ok: rel="noreferrer noopener" is set below
            rel="noreferrer noopener"
            className="inline-flex min-h-11 items-center gap-1.5 font-medium text-primary underline-offset-2 [overflow-wrap:anywhere] hover:underline sm:min-h-0"
          >
            {data.repo_url.replace("https://github.com/", "")}
            <ExternalLink className="size-4 shrink-0" aria-hidden="true" />
            <span className="sr-only">(opens GitHub)</span>
          </a>
          <p className="mt-1" role="status" data-volatile>
            <Badge tone={SYNC_TONE[data.sync.status]}>{syncText(data.sync)}</Badge>
          </p>
          <LastGoodSync sync={data.sync} />
        </div>
        {data.can_sync ? <SyncButton projectId={projectId} sync={data.sync} /> : null}
      </div>
      <MissingUsername members={data.members} />
      {changing ? (
        <RepoForm
          projectId={projectId}
          current={data.repo_url}
          onClose={() => {
            setChanging(false);
          }}
        />
      ) : null}
      <Members members={data.members} />
      <Unlinked rows={data.unlinked} />
      {data.can_link && !changing ? (
        <div className="flex flex-wrap gap-2 border-t border-border pt-4">
          <Button
            variant="outline"
            onClick={() => {
              setChanging(true);
            }}
          >
            Change repository
          </Button>
          <RemoveRepo projectId={projectId} />
        </div>
      ) : null}
    </div>
  );
}

/** After a failure, or when only part was read: how old the numbers below are. */
function LastGoodSync({ sync }: { sync: GithubEvidence["sync"] }) {
  if (!sync.last_synced_at || sync.status === "OK") return null;
  return (
    <p className="mt-1 text-caption text-text-muted" data-volatile>
      The numbers are from {formatDateTime(sync.last_synced_at)}.
    </p>
  );
}

/** Re-renders when `at` passes, so the button opens by itself. */
function useIsPast(at: string | null): boolean {
  const [, tick] = useState(0);
  const left = at ? new Date(at).getTime() - Date.now() : 0;
  useEffect(() => {
    if (left <= 0) return;
    const timer = window.setTimeout(() => {
      tick((n) => n + 1);
    }, left + 500);
    return () => {
      window.clearTimeout(timer);
    };
  }, [left]);
  return left <= 0;
}

function SyncButton({ projectId, sync }: { projectId: string; sync: GithubEvidence["sync"] }) {
  const { start, syncing } = useSyncNow(projectId);
  const until =
    [sync.manual_allowed_at, sync.next_try_at]
      .filter((at) => at !== null)
      .sort((a, b) => new Date(a).getTime() - new Date(b).getTime())
      .at(-1) ?? null;
  const open = useIsPast(until);
  const busy = syncing || sync.status === "RUNNING";
  return (
    <div className="shrink-0 sm:text-right">
      <Button
        variant="outline"
        loading={busy}
        disabled={!open}
        onClick={() => {
          start.mutate(undefined, {
            onError: (e) => {
              toast({ tone: "danger", title: "Not synced", description: messageFor(e) });
            },
          });
        }}
      >
        <RefreshCw className="size-4" aria-hidden="true" />
        Sync now
      </Button>
      <p className="mt-1 text-caption text-text-muted" data-volatile>
        {!open && until
          ? `You can sync again at ${formatDateTime(until)}.`
          : "It also syncs by itself every 6 hours."}
      </p>
    </div>
  );
}

function RepoForm({
  projectId,
  current,
  onClose,
}: {
  projectId: string;
  current: string | null;
  onClose?: () => void;
}) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState<string>();
  const link = useLinkRepo(projectId);
  const submit = (e: SyntheticEvent) => {
    e.preventDefault();
    setError(undefined);
    link.mutate(url.trim(), {
      onSuccess: () => {
        toast({ tone: "success", title: "Repository linked", description: "Sync it now." });
        onClose?.();
      },
      onError: (err) => {
        // The server decides what a repository address is (D316); its message names the form.
        setError((err instanceof ApiError && err.fields.repo_url) || messageFor(err));
      },
    });
  };
  return (
    <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
      <Field
        label="GitHub repository"
        placeholder="https://github.com/owner/repo"
        hint={
          current
            ? "Changing it removes what was synced from the old repository."
            : "It must be public. DevSync reads who did what and when, never the code."
        }
        inputMode="url"
        autoComplete="off"
        spellCheck={false}
        maxLength={300}
        value={url}
        error={error}
        onChange={(e) => {
          setUrl(e.target.value);
        }}
      />
      <div className="flex flex-wrap gap-2">
        <Button type="submit" loading={link.isPending}>
          {current ? "Save repository" : "Link repository"}
        </Button>
        {onClose ? (
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancel
          </Button>
        ) : null}
      </div>
    </form>
  );
}

function RemoveRepo({ projectId }: { projectId: string }) {
  const link = useLinkRepo(projectId);
  return (
    <ConfirmDialog
      trigger={<Button variant="ghost">Remove repository</Button>}
      title="Remove this repository?"
      description="Everything synced from it is deleted from this project. Disputes keep the copy they already have."
      confirmLabel="Remove repository"
      destructive
      onConfirm={() => {
        link.mutate(null, {
          onSuccess: () => {
            toast({ tone: "success", title: "Repository removed" });
          },
          onError: (e) => {
            toast({ tone: "danger", title: "Not removed", description: messageFor(e) });
          },
        });
      }}
    />
  );
}

function MissingUsername({ members }: { members: GithubMember[] }) {
  const { myUserId } = useWorkspace();
  const me = members.find((m) => m.member.id === myUserId);
  if (!me || (me.github_username && !me.username_shared)) return null;
  return (
    <Alert tone="warning">
      {me.username_shared
        ? "Another member gave the same GitHub username, so this work counts for neither of you. Check it in "
        : "Add your GitHub username in "}
      <Link to="/dev/profile" className="font-medium underline underline-offset-2">
        your profile
      </Link>
      {me.username_shared ? "." : " so your work is counted."}
    </Alert>
  );
}

function username(m: GithubMember): string {
  if (!m.github_username) return "No GitHub username";
  return m.username_shared
    ? `@${m.github_username}, given by two members`
    : `@${m.github_username}`;
}

function Members({ members }: { members: GithubMember[] }) {
  return (
    <>
      <table className="hidden w-full text-body-sm md:table">
        <caption className="sr-only">GitHub activity per member since the project started</caption>
        <thead>
          <tr className="border-b border-border text-left text-text-muted">
            <th scope="col" className="py-2 pr-3 font-medium">
              Member
            </th>
            {COLUMNS.map(([key, label]) => (
              <th key={key} scope="col" className="px-2 py-2 text-right font-medium last:pr-0">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {members.map((m) => (
            <tr key={m.member.id} className="border-b border-border last:border-0">
              <th scope="row" className="py-3 pr-3 text-left font-medium text-text">
                {m.member.name}
                <span className="block text-caption font-normal text-text-muted [overflow-wrap:anywhere]">
                  {username(m)}
                </span>
              </th>
              {COLUMNS.map(([key]) => (
                <td key={key} className="tabular px-2 py-3 text-right text-text last:pr-0">
                  {m.stats ? m.stats[key] : <NoNumber />}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <ul
        className="flex flex-col gap-3 md:hidden"
        aria-label="GitHub activity per member since the project started"
      >
        {members.map((m) => (
          <li key={m.member.id} className="rounded-lg border border-border p-4">
            <span className="font-medium text-text">{m.member.name}</span>
            <span className="block text-caption text-text-muted [overflow-wrap:anywhere]">
              {username(m)}
            </span>
            {m.stats ? (
              <dl className="mt-2 grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1 text-body-sm">
                {COLUMNS.map(([key, label]) => (
                  <div key={key} className="contents">
                    <dt className="text-text-muted">{label}</dt>
                    <dd className="tabular text-right text-text">{m.stats?.[key]}</dd>
                  </div>
                ))}
              </dl>
            ) : (
              <p className="mt-2 text-body-sm text-text-muted">Nothing found yet.</p>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

const NoNumber = () => (
  <>
    <span aria-hidden="true">–</span>
    <span className="sr-only">nothing found</span>
  </>
);

function Unlinked({ rows }: { rows: GithubEvidence["unlinked"] }) {
  if (!rows.length) return null;
  const plural = (n: number, one: string, many: string) =>
    n ? `${String(n)} ${n === 1 ? one : many}` : null;
  return (
    <section aria-labelledby="unlinked-title">
      <h3 id="unlinked-title" className="text-body-sm font-semibold text-text">
        Not linked to a team member
      </h3>
      <ul className="mt-2 flex flex-col gap-1 text-body-sm text-text-muted">
        {rows.map((r) => (
          <li key={r.login ?? ""} className="[overflow-wrap:anywhere]">
            <span className="text-text">
              {r.login === null ? "People without a GitHub account" : `@${r.login}`}
            </span>
            {": "}
            {[
              plural(r.pull_requests, "pull request", "pull requests"),
              plural(r.reviews, "review", "reviews"),
              plural(r.commits, "commit", "commits"),
            ]
              .filter(Boolean)
              .join(", ")}
          </li>
        ))}
      </ul>
    </section>
  );
}
