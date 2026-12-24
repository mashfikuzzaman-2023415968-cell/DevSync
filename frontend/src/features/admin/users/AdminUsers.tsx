/**
 * Users (§13.5 screen 44; D136, D270, D275, D294).
 *
 * The list: search by name, email or phone, role and status filters in the URL, newest first,
 * a table that becomes cards on phones; "Invite an admin" (email and name, authenticator code).
 * A user: their account, reputation summary, projects, live sessions and audit trail, then
 * Suspend (length, reason, rules and factors, type their name, authenticator code; signs them out
 * everywhere, D386) or Restore. Sanctions and their appeals are in `Sanctions.tsx`.
 * You can't suspend yourself or the last active admin; the card says why. Verifications is the
 * second tab: certificates and external reviews to verify or reject with a reason.
 */
import { BadgeCheck, Users as UsersIcon } from "lucide-react";
import { useState } from "react";
import { Link, NavLink, useParams, useSearchParams } from "react-router";
import { ApiError, fileUrl } from "@/api/client";
import type { AdminUserDetail, AdminUserItem, VerificationItem } from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { StepUpField, useStepUp } from "@/components/StepUp";
import { Button } from "@/components/ui/Button";
import { DataTable } from "@/components/ui/DataTable";
import { Badge, Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { Field } from "@/components/ui/Field";
import { FilterBar, filterQuery } from "@/components/ui/FilterBar";
import { Dialog } from "@/components/ui/Overlay";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { toast } from "@/components/ui/toast-store";
import { projectStatusWords } from "@/features/projects/status";
import { useUserSanctions } from "@/features/sanctions/api";
import { SanctionDialog } from "@/features/sanctions/SanctionDialog";
import { MAX_DAYS } from "@/features/sanctions/SanctionFields";
import { cn } from "@/lib/cn";
import { formatDate, formatDateTime, formatRelative, formatScore } from "@/lib/format";
import {
  USER_ROLE_LABELS,
  USER_STATUS_LABELS,
  USER_STATUS_TONE,
  VERIFICATION_STATUS_LABELS,
} from "../labels";
import {
  decideVerification,
  inviteAdmin,
  restoreAccount,
  suspendAccount,
  useRefreshUsers,
  useUser,
  useUserList,
  useVerifications,
} from "./api";
import { SanctionAppealList, SanctionsCard, SeniorCard } from "./Sanctions";

const ROLE_OPTIONS = (["CLIENT", "DEVELOPER", "ADMIN"] as const).map((r) => ({
  value: r,
  label: USER_ROLE_LABELS[r],
}));
const STATUS_OPTIONS = (["ACTIVE", "PENDING", "SUSPENDED", "DELETED"] as const).map((s) => ({
  value: s,
  label: USER_STATUS_LABELS[s],
}));

function UsersTabs({ pending }: { pending?: number | undefined }) {
  const tab = ({ isActive }: { isActive: boolean }) =>
    cn(
      "inline-flex min-h-11 min-w-11 items-center border-b-2 px-3 text-body-sm",
      isActive
        ? "border-primary font-medium text-text"
        : "border-transparent text-text-muted hover:text-text",
    );
  return (
    <nav aria-label="Users" className="mb-6 border-b border-border">
      <ul className="flex gap-1">
        <li>
          <NavLink to="/admin/users" end className={tab}>
            People
          </NavLink>
        </li>
        <li>
          <NavLink to="/admin/users/verifications" className={tab}>
            Verifications
            {pending ? (
              <span className="ml-1.5 rounded-full bg-warning-bg px-1.5 text-caption font-semibold tabular text-warning">
                {pending}
                <span className="sr-only"> waiting</span>
              </span>
            ) : null}
          </NavLink>
        </li>
        <li>
          <NavLink to="/admin/users/appeals" className={tab}>
            Appeals
          </NavLink>
        </li>
      </ul>
    </nav>
  );
}

function StatusBadge({ status }: { status: AdminUserItem["status"] }) {
  return <Badge tone={USER_STATUS_TONE[status]}>{USER_STATUS_LABELS[status]}</Badge>;
}

function QueueSkeleton() {
  return (
    <div className="flex flex-col gap-3 p-5">
      {[0, 1, 2, 3].map((i) => (
        <Skeleton key={i} className="h-11" />
      ))}
    </div>
  );
}

function Failed({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <ErrorState requestId={error instanceof ApiError ? error.requestId : null} onRetry={retry} />
  );
}

// --------------------------------------------------------------------------- invite an admin

function InviteAdmin() {
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const step = useStepUp();
  const reset = () => {
    setEmail("");
    setName("");
    setError(null);
    step.reset();
  };
  const ok =
    /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()) &&
    name.trim().length > 0 &&
    (!step.needed || /^\d{6}$/.test(step.code));
  const submit = () => {
    setBusy(true);
    setError(null);
    const send = () => inviteAdmin(email.trim(), name.trim());
    (step.needed ? step.confirm() : step.run(send))
      .then((went) => {
        if (!went) return;
        setOpen(false);
        reset();
        toast({
          tone: "success",
          title: "Invitation sent",
          description: "If the address can receive mail, a set-up link is on its way.",
        });
      })
      .catch((e: unknown) => {
        if (step.needed && e instanceof ApiError && e.status === 401) return;
        setError(e instanceof ApiError ? e.message : "That didn’t work. Try again.");
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) reset();
      }}
      trigger={<Button>Invite an admin</Button>}
      title="Invite an admin"
      description="They get a link to set a password, then set up two-step sign-in when they first sign in. You’ll be asked for an authenticator code."
      footer={
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Cancel
          </Button>
          <Button disabled={!ok} loading={busy} onClick={submit}>
            {step.needed ? "Confirm and send" : "Send invitation"}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        <Field
          label="Email"
          type="email"
          inputMode="email"
          autoComplete="off"
          maxLength={254}
          value={email}
          onChange={(e) => {
            setEmail(e.target.value);
          }}
        />
        <Field
          label="Name"
          autoComplete="off"
          maxLength={80}
          value={name}
          onChange={(e) => {
            setName(e.target.value);
          }}
        />
        {error ? (
          <Alert tone="danger" title="Not sent">
            {error}
          </Alert>
        ) : null}
        <StepUpField stepUp={step} />
      </div>
    </Dialog>
  );
}

// --------------------------------------------------------------------------- the list

export function UserList() {
  const [params] = useSearchParams();
  const query = filterQuery(params, ["q", "role", "status"]);
  const pager = usePager(query);
  const q = useUserList(query, pager.cursor);
  const pending = useVerifications(null).data?.pending;
  return (
    <>
      <PageHeader
        title="Users"
        description="Everyone on DevSync, newest first. Open a person to see their projects, sessions and history."
        action={<InviteAdmin />}
      />
      <UsersTabs pending={pending} />
      <FilterBar
        search={{ label: "Search by name, email or phone" }}
        filters={[
          { param: "role", label: "Role", options: ROLE_OPTIONS },
          { param: "status", label: "Status", options: STATUS_OPTIONS },
        ]}
      />
      <Card>
        {q.isPending ? (
          <QueueSkeleton />
        ) : q.isError ? (
          <Failed error={q.error} retry={() => void q.refetch()} />
        ) : q.data.items.length === 0 ? (
          <EmptyState
            icon={<UsersIcon className="size-6" aria-hidden="true" />}
            title="No one matches"
            description="Try part of a name, the whole email address, or clear the filters."
          />
        ) : (
          <>
            <DataTable<AdminUserItem>
              caption="Users, newest first"
              rows={q.data.items}
              rowKey={(u) => u.id}
              rowHref={(u) => `/admin/users/${u.id}`}
              rowLabel={(u) => `Open ${u.display_name}`}
              columns={[
                {
                  key: "name",
                  header: "Name",
                  cell: (u) => (
                    <span className="flex max-w-48 flex-col lg:max-w-xs" title={u.email}>
                      <span className="truncate font-medium text-text">{u.display_name}</span>
                      <span className="truncate text-caption text-text-muted">{u.email}</span>
                    </span>
                  ),
                },
                { key: "role", header: "Role", cell: (u) => USER_ROLE_LABELS[u.role] },
                { key: "status", header: "Status", cell: (u) => <StatusBadge status={u.status} /> },
                {
                  key: "seen",
                  header: "Last seen",
                  cell: (u) =>
                    u.last_seen_at ? (
                      <span data-volatile title={formatDateTime(u.last_seen_at)}>
                        {formatRelative(u.last_seen_at)}
                      </span>
                    ) : (
                      "No live session"
                    ),
                },
              ]}
              card={(u) => ({
                title: u.display_name,
                badge: <StatusBadge status={u.status} />,
                facts: [
                  USER_ROLE_LABELS[u.role],
                  <span key="joined" data-volatile>
                    Joined {formatDate(u.created_at)}
                  </span>,
                ],
              })}
            />
            <Pagination
              pager={pager}
              nextCursor={q.data.next_cursor}
              total={q.data.total}
              noun="user"
              backLabel="Newer"
              nextLabel="Older"
            />
          </>
        )}
      </Card>
    </>
  );
}

// --------------------------------------------------------------------------- one user

function AccountCard({ u }: { u: AdminUserDetail }) {
  const r = u.reputation;
  const score = (v: string | null) => (v === null ? "None yet" : formatScore(Number(v)));
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <StatusBadge status={u.user.status} />
        <span className="text-body-sm text-text-muted" data-volatile>
          Joined {formatDate(u.user.created_at)}
        </span>
      </div>
      <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-body-sm">
        <dt className="text-text-muted">Email</dt>
        <dd className="text-text [overflow-wrap:anywhere]">{u.user.email}</dd>
        <dt className="text-text-muted">Phone</dt>
        <dd className="tabular text-text">{u.user.phone ?? "Not given"}</dd>
        <dt className="text-text-muted">Role</dt>
        <dd className="text-text">{USER_ROLE_LABELS[u.user.role]}</dd>
        {r ? (
          <>
            <dt className="text-text-muted">Reputation</dt>
            <dd className="tabular text-text">
              Performance {score(r.performance)}, competency {score(r.competency)}, teamwork{" "}
              {score(r.teamwork)}
              {r.is_newcomer ? " (newcomer)" : ""}
            </dd>
          </>
        ) : null}
      </dl>
    </Card>
  );
}

function ProjectsCard({ u }: { u: AdminUserDetail }) {
  return (
    <Card>
      <CardHeader title="Projects" />
      {u.projects.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">No projects yet.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {u.projects.map((p) => (
            <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <Link
                to={`/admin/projects/${p.id}`}
                className="inline-flex min-h-11 min-w-11 items-center text-body-sm font-medium text-primary hover:underline lg:min-h-0 lg:min-w-0"
              >
                {p.title}
              </Link>
              <span className="text-caption text-text-muted">
                {p.as_role === "CLIENT" ? "Client" : "Team member"}: {projectStatusWords(p.status)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function SessionsCard({ u }: { u: AdminUserDetail }) {
  return (
    <Card>
      <CardHeader
        title="Signed in on"
        description="Live sessions. Suspending ends all of them at once."
      />
      {u.sessions.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">No live sessions.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {u.sessions.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="text-body-sm text-text">
                {s.device}
                {s.ip ? <span className="text-text-muted">, {s.ip}</span> : null}
              </span>
              <span className="text-caption text-text-muted" data-volatile>
                {s.last_seen_at ? `Last seen ${formatRelative(s.last_seen_at)}` : "Not used yet"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function AuditCard({ u }: { u: AdminUserDetail }) {
  return (
    <Card>
      <CardHeader title="History" description="The latest 50 audit entries by or about them." />
      {u.audit.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">Nothing recorded yet.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {u.audit.map((a) => (
            <li key={a.seq} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="text-body-sm text-text">
                <code className="font-mono text-caption">{a.action}</code>
                <span className="text-text-muted">
                  {a.by_this_user
                    ? " by them"
                    : a.actor_role
                      ? ` by ${a.actor_role.toLowerCase()}`
                      : ""}
                </span>
              </span>
              <span className="text-caption text-text-muted" data-volatile>
                {formatDateTime(a.at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function AccountActions({ u }: { u: AdminUserDetail }) {
  const refresh = useRefreshUsers();
  const sanctions = useUserSanctions(u.user.id).data;
  const name = u.user.display_name;
  return (
    <Card className="flex flex-col gap-4 p-5">
      <h2 className="text-h4 font-semibold text-text">Account</h2>
      {u.cannot_reason ? <Alert tone="info">{u.cannot_reason}</Alert> : null}
      {u.can_suspend ? (
        <>
          <p className="text-body-sm text-text-muted">
            Suspending signs {name} out everywhere. They can sign in only to read why, appeal,
            answer an open dispute and get their data. Their projects carry on; leads are told.
          </p>
          <SanctionDialog
            trigger={<Button variant="destructive">Suspend account</Button>}
            title={`Suspend ${name}`}
            description="They’re signed out everywhere at once and emailed your reason. You’ll be asked for an authenticator code."
            actionLabel="Suspend account"
            kinds={["SUSPENSION"]}
            sections={sanctions?.policy_sections ?? []}
            maxDays={sanctions?.max_days ?? MAX_DAYS}
            confirmText={name}
            onSubmit={async (body) => {
              await suspendAccount(u.user.id, body);
              await refresh();
              toast({ tone: "success", title: "Account suspended" });
            }}
          />
        </>
      ) : null}
      {u.can_restore ? (
        <>
          <p className="text-body-sm text-text-muted">
            Restoring lifts every suspension, so {name} can use DevSync again. A ban is lifted under
            Sanctions.
          </p>
          <ReasonDialog
            trigger={<Button>Restore account</Button>}
            title={`Restore ${name}`}
            description="Their suspension ends now and they’re emailed your reason. You’ll be asked for an authenticator code."
            label="Reason"
            actionLabel="Restore account"
            stepUp
            onSubmit={async (reason) => {
              await restoreAccount(u.user.id, reason);
              await refresh();
              toast({ tone: "success", title: "Account restored" });
            }}
          />
        </>
      ) : null}
      {!u.can_suspend && !u.can_restore && !u.cannot_reason ? (
        <p className="text-body-sm text-text-muted">
          {u.user.status === "DELETED"
            ? "This account was deleted."
            : "Nothing to do: the account isn’t active yet."}
        </p>
      ) : null}
    </Card>
  );
}

export function UserPage() {
  const { userId = "" } = useParams();
  const q = useUser(userId);
  if (q.isPending) {
    return (
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <Skeleton className="h-96" />
        <Skeleton className="h-48" />
      </div>
    );
  }
  if (q.isError) {
    return (
      <Card>
        <Failed error={q.error} retry={() => void q.refetch()} />
      </Card>
    );
  }
  const u = q.data;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[{ label: "Users", to: "/admin/users" }, { label: u.user.display_name }]}
          />
        }
        title={u.user.display_name}
        description={`${USER_ROLE_LABELS[u.user.role]} account.`}
        action={
          <div className="flex flex-col gap-2 sm:flex-row">
            <Button asChild variant="outline">
              <Link to={`/admin/users/${u.user.id}/wallet`}>Wallet</Link>
            </Button>
            {u.user.role === "DEVELOPER" ? (
              <Button asChild variant="outline">
                <Link to={`/admin/reputation/${u.user.id}`}>Reputation</Link>
              </Button>
            ) : null}
          </div>
        }
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <AccountCard u={u} />
          <SanctionsCard userId={u.user.id} />
          <ProjectsCard u={u} />
          <SessionsCard u={u} />
          <AuditCard u={u} />
        </div>
        <div className="xl:sticky xl:top-20 xl:self-start">
          <AccountActions key={`${u.user.id}-${u.user.status}`} u={u} />
          <SeniorCard userId={u.user.id} />
        </div>
      </div>
    </>
  );
}

// --------------------------------------------------------------------------- verifications

function VerificationRow({ v }: { v: VerificationItem }) {
  const refresh = useRefreshUsers();
  const what = v.kind === "CERTIFICATE" ? "certificate" : "external review";
  const decide = (verify: boolean) => async (reason: string) => {
    await decideVerification(v, verify, reason || null);
    await refresh();
    toast({ tone: "success", title: verify ? "Verified" : "Not accepted" });
  };
  return (
    <li className="flex flex-col gap-3 py-4 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0">
        <p className="text-body-sm font-medium text-text [overflow-wrap:anywhere]">{v.title}</p>
        <p className="text-caption text-text-muted">
          {v.detail}, from{" "}
          <Link
            to={`/admin/users/${v.developer_id}`}
            className="text-primary underline underline-offset-2"
          >
            {v.developer_name}
          </Link>
          , <span data-volatile>{formatDate(v.created_at)}</span>
        </p>
        <a
          href={fileUrl(v.file_id)}
          className="mt-1 inline-flex min-h-11 min-w-11 items-center text-body-sm text-primary hover:underline lg:min-h-0 lg:min-w-0"
        >
          Open the {what} file
        </a>
        {v.reason ? (
          <p className="mt-1 text-body-sm text-text-muted [overflow-wrap:anywhere]">{v.reason}</p>
        ) : null}
      </div>
      {v.status === "PENDING" ? (
        <div className="flex shrink-0 gap-2">
          <ReasonDialog
            trigger={
              <Button size="sm" className="min-h-11 lg:min-h-9">
                Verify
              </Button>
            }
            title={`Verify this ${what}`}
            description={`${v.developer_name} is told in-app. It then counts as evidence.`}
            label="Note (optional)"
            actionLabel="Verify"
            optional
            onSubmit={decide(true)}
          />
          <ReasonDialog
            trigger={
              <Button size="sm" variant="outline" className="min-h-11 lg:min-h-9">
                Reject
              </Button>
            }
            title={`Reject this ${what}`}
            description={`${v.developer_name} reads your reason in-app.`}
            label="Reason"
            actionLabel="Reject"
            onSubmit={decide(false)}
          />
        </div>
      ) : (
        <Badge tone={v.status === "VERIFIED" ? "success" : "neutral"}>
          {VERIFICATION_STATUS_LABELS[v.status]}
        </Badge>
      )}
    </li>
  );
}

export function SanctionAppeals() {
  const pending = useVerifications(null).data?.pending;
  return (
    <>
      <PageHeader
        title="Users"
        description="Appeals of sanctions, the oldest first. A senior admin who didn’t issue one reviews it."
      />
      <UsersTabs pending={pending} />
      <SanctionAppealList />
    </>
  );
}

export function Verifications() {
  const [kind, setKind] = useState<"ALL" | "CERTIFICATE" | "EXTERNAL_REVIEW">("ALL");
  const q = useVerifications(kind === "ALL" ? null : kind);
  return (
    <>
      <PageHeader
        title="Users"
        description="Certificates and external reviews developers sent as evidence. Waiting ones first."
        action={<InviteAdmin />}
      />
      <UsersTabs pending={q.data?.pending} />
      <div className="mb-4">
        <SegmentedControl
          label="Kind"
          size="sm"
          value={kind}
          onChange={setKind}
          segments={[
            { value: "ALL", label: "All" },
            { value: "CERTIFICATE", label: "Certificates" },
            { value: "EXTERNAL_REVIEW", label: "External reviews" },
          ]}
        />
      </div>
      <Card>
        {q.isPending ? (
          <QueueSkeleton />
        ) : q.isError ? (
          <Failed error={q.error} retry={() => void q.refetch()} />
        ) : q.data.items.length === 0 ? (
          <EmptyState
            icon={<BadgeCheck className="size-6" aria-hidden="true" />}
            title="Nothing to verify"
            description="Certificates and external reviews appear here when a developer adds one."
          />
        ) : (
          <ul className="flex flex-col divide-y divide-border px-5">
            {q.data.items.map((v) => (
              <VerificationRow key={v.id} v={v} />
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
