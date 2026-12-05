/**
 * Projects (§13.5 screen 45; D276, D303).
 *
 * The table: search by title, filter by status, newest first, with each project's open
 * disputes. A project, read-only: client, team, milestones with their escrow, disputes and the
 * money totals; then Cancel (reason, the title typed, an authenticator code). While the work is
 * on, the card says what happens to the money, or what to finish first when it can't be
 * cancelled yet. The `Idempotency-Key` is kept across the step-up retry, so a repeat returns the
 * first answer.
 */
import { FolderKanban } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import type {
  AdminProjectDetail,
  AdminProjectItem,
  DisputeCategory,
  DisputeStatus,
} from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { DataTable } from "@/components/ui/DataTable";
import { Badge, Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FilterBar, filterQuery } from "@/components/ui/FilterBar";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { toast } from "@/components/ui/toast-store";
import { DisputeStatusBadge } from "@/features/disputes/CaseParts";
import { disputeCategoryLabel } from "@/features/disputes/labels";
import {
  escrowLabel,
  milestoneLabel,
  paymentStageLabel,
  type EscrowStatus,
  type MilestoneStatus,
  type PaymentStage,
} from "@/features/payments/labels";
import { PROJECT_STATUS_TONE, projectStatusLabel } from "@/features/projects/status";
import { formatDate, formatDateTime, formatMoney, formatRelative } from "@/lib/format";
import { cancelProject, useAdminProject, useProjectList, useRefreshProjects } from "./api";

const STATUSES = [
  "DRAFT",
  "BIDDING",
  "FORMING",
  "TEAM_PENDING",
  "IN_PROGRESS",
  "ON_HOLD",
  "REVIEW_WINDOW",
  "COMPLETED",
  "CANCELLED",
] as const;
const BEFORE_WORK = new Set(["DRAFT", "BIDDING", "FORMING", "TEAM_PENDING"]);

function StatusBadge({ status }: { status: string }) {
  return (
    <Badge tone={PROJECT_STATUS_TONE[status] ?? "neutral"}>{projectStatusLabel(status)}</Badge>
  );
}

export function ProjectList() {
  const [params] = useSearchParams();
  const query = filterQuery(params, ["q", "status"]);
  const pager = usePager(query);
  const q = useProjectList(query, pager.cursor);
  return (
    <>
      <PageHeader
        title="Projects"
        description="Every project, newest first. Open one to see its team, milestones and money, or to cancel it."
      />
      <FilterBar
        search={{ label: "Search by title" }}
        filters={[
          {
            param: "status",
            label: "Status",
            options: STATUSES.map((s) => ({ value: s, label: projectStatusLabel(s) })),
          },
        ]}
      />
      <Card>
        {q.isPending ? (
          <div className="flex flex-col gap-3 p-5">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : q.isError ? (
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        ) : q.data.items.length === 0 ? (
          <EmptyState
            icon={<FolderKanban className="size-6" aria-hidden="true" />}
            title="No projects match"
            description="Try part of the title, or clear the filters."
          />
        ) : (
          <>
            <DataTable<AdminProjectItem>
              caption="Projects, newest first"
              rows={q.data.items}
              rowKey={(p) => p.id}
              rowHref={(p) => `/admin/projects/${p.id}`}
              rowLabel={(p) => `Open ${p.title}`}
              columns={[
                {
                  key: "title",
                  header: "Project",
                  cell: (p) => (
                    <span className="flex max-w-56 flex-col lg:max-w-xs">
                      <span className="truncate font-medium text-text">{p.title}</span>
                      <span className="truncate text-caption text-text-muted">{p.client}</span>
                    </span>
                  ),
                },
                {
                  key: "budget",
                  header: "Budget",
                  numeric: true,
                  cell: (p) => formatMoney(p.budget_paisa),
                },
                {
                  key: "disputes",
                  header: "Open disputes",
                  numeric: true,
                  cell: (p) => (p.open_disputes ? String(p.open_disputes) : "None"),
                },
                { key: "status", header: "Status", cell: (p) => <StatusBadge status={p.status} /> },
              ]}
              card={(p) => ({
                title: p.title,
                badge: <StatusBadge status={p.status} />,
                facts: [
                  p.client,
                  formatMoney(p.budget_paisa),
                  <span key="created" data-volatile>
                    {formatDate(p.created_at)}
                  </span>,
                ],
              })}
            />
            <Pagination
              pager={pager}
              nextCursor={q.data.next_cursor}
              total={q.data.total}
              noun="project"
              backLabel="Newer"
              nextLabel="Older"
            />
          </>
        )}
      </Card>
    </>
  );
}

function Facts({ p }: { p: AdminProjectDetail }) {
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <StatusBadge status={p.project.status} />
        <span className="text-body-sm text-text-muted" data-volatile>
          Created {formatDate(p.project.created_at)}
        </span>
      </div>
      <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-body-sm">
        <dt className="text-text-muted">Client</dt>
        <dd>
          <Link
            to={`/admin/users/${p.client_id}`}
            className="inline-flex min-h-11 min-w-11 items-center text-primary hover:underline lg:min-h-0 lg:min-w-0"
          >
            {p.project.client}
          </Link>
        </dd>
        <dt className="text-text-muted">Budget</dt>
        <dd className="tabular text-text">{formatMoney(p.project.budget_paisa)}</dd>
        <dt className="text-text-muted">Deadline</dt>
        <dd className="tabular text-text">
          {p.deadline_days} days{p.start_date ? ` from ${formatDate(p.start_date)}` : ""}
        </dd>
        <dt className="text-text-muted">Paid to members</dt>
        <dd className="tabular text-text">{formatMoney(p.released_paisa)}</dd>
        <dt className="text-text-muted">In escrow</dt>
        <dd className="tabular text-text">{formatMoney(p.committed_paisa)}</dd>
        {p.bonus_remaining_paisa ? (
          <>
            <dt className="text-text-muted">Bonus pool left</dt>
            <dd className="tabular text-text">{formatMoney(p.bonus_remaining_paisa)}</dd>
          </>
        ) : null}
        {p.on_hold_since ? (
          <>
            <dt className="text-text-muted">On hold since</dt>
            <dd className="text-text" data-volatile>
              {formatDateTime(p.on_hold_since)}
            </dd>
          </>
        ) : null}
      </dl>
      {p.cancel_reason ? (
        <div className="mt-4 rounded-lg border border-border bg-surface-2 p-4">
          <p className="text-body-sm font-medium text-text">
            Cancelled
            {p.cancelled_at ? <span data-volatile> {formatDateTime(p.cancelled_at)}</span> : null}
          </p>
          <p className="mt-1 whitespace-pre-line text-body-sm text-text-muted [overflow-wrap:anywhere]">
            {p.cancel_reason}
          </p>
        </div>
      ) : null}
    </Card>
  );
}

function Team({ p }: { p: AdminProjectDetail }) {
  return (
    <Card>
      <CardHeader title="Team" />
      {p.team.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">No team yet.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {p.team.map((m) => (
            <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <Link
                to={`/admin/users/${m.user_id}`}
                className="inline-flex min-h-11 min-w-11 items-center text-body-sm font-medium text-primary hover:underline lg:min-h-0 lg:min-w-0"
              >
                {m.name}
              </Link>
              <span className="text-caption text-text-muted">
                {[m.is_lead ? "Lead" : null, m.skill, m.status.toLowerCase()]
                  .filter(Boolean)
                  .join(", ")}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Milestones({ p }: { p: AdminProjectDetail }) {
  return (
    <Card>
      <CardHeader title="Milestones" description="Amounts are what members share, after the fee." />
      {p.milestones.length === 0 ? (
        <p className="px-5 pb-5 text-body-sm text-text-muted">No milestones yet.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {p.milestones.map((m) => (
            <li
              key={m.id}
              className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between"
            >
              <span className="text-body-sm font-medium text-text">{m.name}</span>
              <span className="text-caption text-text-muted">
                {milestoneLabel(m.status as MilestoneStatus)}
                {", "}
                {m.escrow_status
                  ? escrowLabel(m.escrow_status as EscrowStatus)
                  : paymentStageLabel(m.payment_stage as PaymentStage)}
                {m.amount_paisa ? (
                  <span className="tabular">, {formatMoney(m.amount_paisa)}</span>
                ) : null}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Disputes({ p }: { p: AdminProjectDetail }) {
  if (p.disputes.length === 0) return null;
  return (
    <Card>
      <CardHeader title="Disputes" />
      <ul className="flex flex-col divide-y divide-border px-5 pb-2">
        {p.disputes.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <Link
              to={`/admin/disputes/${d.id}`}
              className="inline-flex min-h-11 min-w-11 items-center text-body-sm font-medium text-primary hover:underline lg:min-h-0 lg:min-w-0"
            >
              {disputeCategoryLabel(d.category as DisputeCategory)}
              {d.origin === "CANCELLATION" ? " (from the cancellation)" : ""}
            </Link>
            <span className="flex items-center gap-2">
              <span className="text-caption text-text-muted" data-volatile>
                {formatRelative(d.created_at)}
              </span>
              <DisputeStatusBadge status={d.status as DisputeStatus} />
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function CancelCard({ p }: { p: AdminProjectDetail }) {
  const refresh = useRefreshProjects();
  const [key, setKey] = useState(() => crypto.randomUUID());
  const status = p.project.status;
  if (status === "CANCELLED" || status === "COMPLETED" || status === "REVIEW_WINDOW") return null;
  const working = !BEFORE_WORK.has(status);
  return (
    <Card className="flex flex-col gap-4 p-5">
      <h2 className="text-h4 font-semibold text-text">Cancel</h2>
      {p.can_cancel ? (
        <>
          <p className="text-body-sm text-text-muted">
            {working
              ? "Funded milestones that haven’t started go back to the client (the fee stays). Each milestone being worked on is frozen and becomes a dispute for an admin to decide. The bonus pool goes back; the team is released once those cases are decided."
              : "Before the work starts, cancelling is free: bidders or the invited team are told."}
          </p>
          <ReasonDialog
            trigger={<Button variant="destructive">Cancel project</Button>}
            title={`Cancel “${p.project.title}”`}
            description="Everyone on the project reads your reason. You’ll be asked for an authenticator code."
            label="Reason"
            actionLabel="Cancel project"
            destructive
            stepUp
            confirmText={p.project.title}
            onSubmit={async (reason) => {
              const out = await cancelProject(p.project.id, reason, key);
              setKey(crypto.randomUUID());
              await refresh();
              const cases = out.disputes.length;
              toast({
                tone: "success",
                title: "Project cancelled",
                ...(working
                  ? {
                      description: `${formatMoney(out.refunded_paisa)} refunded${cases ? `; ${String(cases)} ${cases === 1 ? "case" : "cases"} opened for the work in progress` : ""}.`,
                    }
                  : {}),
              });
            }}
          />
        </>
      ) : (
        <Alert tone="info" title="Can’t be cancelled yet">
          {p.cannot_cancel_reason}
        </Alert>
      )}
    </Card>
  );
}

export function ProjectPage() {
  const { projectId = "" } = useParams();
  const q = useAdminProject(projectId);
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
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  }
  const p = q.data;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[{ label: "Projects", to: "/admin/projects" }, { label: p.project.title }]}
          />
        }
        title={p.project.title}
        description={`A ${String(p.project.team_size)}-person project for ${p.project.client}.`}
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <Facts p={p} />
          <Disputes p={p} />
          <Milestones p={p} />
          <Team p={p} />
        </div>
        <div className="xl:sticky xl:top-20 xl:self-start">
          <CancelCard key={`${p.project.id}-${p.project.status}`} p={p} />
        </div>
      </div>
    </>
  );
}
