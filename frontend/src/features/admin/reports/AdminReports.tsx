/**
 * Reports (screen 59, §25.8): the queue, with harassment and threats first, and one report with
 * its four actions. The reporter's name is shown to admins only; a report about the admin
 * themselves never reaches them (404). Hiding a text and issuing a sanction need a step-up.
 */
import { Flag } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import type { AdminReport, AdminReportItem, ContentRule } from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { DataTable } from "@/components/ui/DataTable";
import { Badge, Breadcrumbs, Card, CardHeader, Skeleton, type Tone } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { useReportAction, useAdminReport, useReportQueue } from "@/features/reports/api";
import {
  CONTENT_RULE_LABELS,
  REPORT_ACTION_LABELS,
  REPORT_CATEGORY_LABELS,
  REPORT_STATUS_LABELS,
  TARGET_LABELS,
} from "@/features/reports/labels";
import { useUserSanctions } from "@/features/sanctions/api";
import { SANCTION_KINDS } from "@/features/sanctions/labels";
import { SanctionDialog } from "@/features/sanctions/SanctionDialog";
import { formatDateTime, formatRelative } from "@/lib/format";
import { textLength } from "@/lib/text";

const TONE: Record<AdminReportItem["status"], Tone> = {
  RECEIVED: "warning",
  UNDER_REVIEW: "info",
  ACTIONED: "success",
  NO_ACTION: "neutral",
};
const RULES = Object.keys(CONTENT_RULE_LABELS) as ContentRule[];
const NOTE_HINT =
  "Between 20 and 1,000 characters. Kept for the record; the reported person never reads it.";

function StatusBadge({ r }: { r: AdminReportItem }) {
  return <Badge tone={TONE[r.status]}>{REPORT_STATUS_LABELS[r.status]}</Badge>;
}

// --------------------------------------------------------------------------- the queue

export function ReportQueue() {
  const [params, setParams] = useSearchParams();
  const show = params.get("show") === "HANDLED" ? "HANDLED" : "OPEN";
  const pager = usePager(show);
  const q = useReportQueue(show, pager.cursor);
  return (
    <>
      <PageHeader
        title="Reports"
        description="What people reported. Harassment and threats come first. The reported person never learns who reported."
      />
      <div className="mb-4">
        <SegmentedControl<"OPEN" | "HANDLED">
          label="Show"
          size="sm"
          value={show}
          onChange={(v) => {
            setParams(v === "OPEN" ? {} : { show: v });
          }}
          segments={[
            { value: "OPEN", label: "Waiting" },
            { value: "HANDLED", label: "Handled" },
          ]}
        />
      </div>
      <Card>
        {q.isPending ? (
          <div role="status" aria-label="Loading reports" className="space-y-3 p-5">
            <Skeleton className="h-10" />
            <Skeleton className="h-10" />
            <Skeleton className="h-10" />
          </div>
        ) : q.isError ? (
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        ) : q.data.items.length === 0 ? (
          <EmptyState
            icon={<Flag className="size-6" aria-hidden="true" />}
            title={show === "OPEN" ? "No reports waiting" : "No handled reports"}
            description={
              show === "OPEN"
                ? "New reports appear here, and a report of harassment or threats raises an alert."
                : "Reports you and other admins handle appear here."
            }
          />
        ) : (
          <>
            <DataTable<AdminReportItem>
              caption={
                show === "OPEN"
                  ? "Reports waiting, harassment and threats first, then oldest first"
                  : "Handled reports, newest first"
              }
              rows={q.data.items}
              rowKey={(r) => r.id}
              rowHref={(r) => `/admin/reports/${r.id}`}
              rowLabel={(r) => `Open the report about ${r.target_user_name}`}
              columns={[
                {
                  key: "category",
                  header: "Category",
                  cell: (r) => (
                    <span className="font-medium text-text">
                      {REPORT_CATEGORY_LABELS[r.category]}
                      {r.urgent ? <span className="sr-only"> (urgent)</span> : null}
                    </span>
                  ),
                },
                {
                  key: "about",
                  header: "About",
                  cell: (r) => `${TARGET_LABELS[r.target_type]}: ${r.target_user_name}`,
                },
                {
                  key: "sent",
                  header: "Sent",
                  cell: (r) => (
                    <span data-volatile title={formatDateTime(r.created_at)}>
                      {formatRelative(r.created_at)}
                    </span>
                  ),
                },
                { key: "status", header: "Status", cell: (r) => <StatusBadge r={r} /> },
              ]}
              card={(r) => ({
                title: REPORT_CATEGORY_LABELS[r.category],
                badge: <StatusBadge r={r} />,
                facts: [
                  `${TARGET_LABELS[r.target_type]}: ${r.target_user_name}`,
                  <span key="sent" data-volatile>
                    Sent {formatRelative(r.created_at)}
                  </span>,
                ],
              })}
            />
            <Pagination
              pager={pager}
              nextCursor={q.data.next_cursor}
              noun="report"
              backLabel="Earlier"
              nextLabel="More"
            />
          </>
        )}
      </Card>
    </>
  );
}

// --------------------------------------------------------------------------- one report

function HideDialog({ r }: { r: AdminReport }) {
  const { hide } = useReportAction(r.id);
  const [rule, setRule] = useState<ContentRule | undefined>();
  return (
    <ReasonDialog
      trigger={<Button variant="outline">Hide the text</Button>}
      title="Hide the text"
      description="The stars stay. Readers see “Hidden by an administrator” and the rule it broke, never the report. You’ll be asked for an authenticator code."
      label="Your reason"
      actionLabel="Hide the text"
      min={20}
      max={1000}
      stepUp
      ready={rule !== undefined}
      onSubmit={async (reason) => {
        if (rule === undefined) return;
        await hide.mutateAsync({ report: r, rule, reason });
        toast({ tone: "success", title: "Text hidden" });
      }}
    >
      <FormField label="Which rule does it break?" required>
        {(a11y) => (
          <Select
            {...a11y}
            value={rule}
            onChange={(v) => {
              setRule(v as ContentRule);
            }}
            placeholder="Choose a rule"
            options={RULES.map((k) => ({ value: k, label: CONTENT_RULE_LABELS[k] }))}
          />
        )}
      </FormField>
    </ReasonDialog>
  );
}

function CaseDialog({ r }: { r: AdminReport }) {
  const { act } = useReportAction(r.id);
  const [project, setProject] = useState<string | undefined>(r.target.project_id ?? undefined);
  const [about, setAbout] = useState("");
  const fixed = r.target.project_id !== null;
  const aboutOk = textLength(about.trim()) >= 50 && textLength(about.trim()) <= 2000;
  return (
    <ReasonDialog
      trigger={<Button variant="outline">Open a misconduct case</Button>}
      title="Open a misconduct case"
      description="You open it in your own name, so the reporter stays unnamed. The person is heard like anyone else, and another admin investigates."
      label="Note for the record"
      actionLabel="Open the case"
      min={20}
      max={1000}
      ready={aboutOk && project !== undefined}
      onSubmit={async (note) => {
        await act.mutateAsync({
          action: "MISCONDUCT_CASE",
          note,
          description: about.trim(),
          ...(fixed ? {} : { project_id: project ?? null }),
        });
        toast({ tone: "success", title: "Misconduct case opened" });
      }}
    >
      {fixed ? null : r.projects.length === 0 ? (
        <Alert tone="warning" title="No project to open it in">
          This person hasn’t taken part in a project. Issue a sanction or record no action instead.
        </Alert>
      ) : (
        <FormField
          label="Project"
          required
          hint="A case belongs to a project the person took part in."
        >
          {(a11y) => (
            <Select
              {...a11y}
              value={project}
              onChange={setProject}
              placeholder="Choose a project"
              options={r.projects.map((p) => ({ value: p.id ?? "", label: p.title ?? "" }))}
            />
          )}
        </FormField>
      )}
      <FormField
        label="What the person is asked to answer"
        required
        hint="Between 50 and 2,000 characters. The person reads this."
      >
        {(a11y) => (
          <Textarea
            {...a11y}
            rows={4}
            value={about}
            onChange={(e) => {
              setAbout(e.target.value);
            }}
          />
        )}
      </FormField>
    </ReasonDialog>
  );
}

function SanctionAction({ r }: { r: AdminReport }) {
  const { act } = useReportAction(r.id);
  const data = useUserSanctions(r.target.user_id).data;
  const [note, setNote] = useState("");
  const noteOk = textLength(note.trim()) >= 20 && textLength(note.trim()) <= 1000;
  if (!data) return null;
  const kinds = SANCTION_KINDS.filter((k) => k !== "BAN" || data.can_ban) as [
    (typeof SANCTION_KINDS)[number],
    ...(typeof SANCTION_KINDS)[number][],
  ];
  return (
    <div className="flex flex-col gap-2">
      <FormField label="Note for the record" hint={NOTE_HINT}>
        {(a11y) => (
          <Textarea
            {...a11y}
            rows={2}
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
            }}
          />
        )}
      </FormField>
      <SanctionDialog
        trigger={
          <Button variant="outline" disabled={!noteOk}>
            Issue a sanction
          </Button>
        }
        title={`Sanction ${r.target.user_name}`}
        description="They’re told what applies, why and how to appeal, never who reported. You’ll be asked for an authenticator code."
        actionLabel="Issue sanction"
        kinds={kinds}
        sections={data.policy_sections}
        maxDays={data.max_days}
        onSubmit={async (body) => {
          await act.mutateAsync({ action: "SANCTION", note: note.trim(), sanction: body });
          toast({ tone: "success", title: "Sanction issued" });
        }}
      />
    </div>
  );
}

function Actions({ r }: { r: AdminReport }) {
  const { act } = useReportAction(r.id);
  return (
    <Card>
      <CardHeader
        title="Act on it"
        description="One action ends the report. The reporter learns only whether action was taken."
      />
      <div className="flex flex-col gap-4 p-5">
        <div className="flex flex-wrap gap-2">
          {r.target.can_hide ? <HideDialog r={r} /> : null}
          <CaseDialog r={r} />
          <ReasonDialog
            trigger={<Button variant="ghost">Record no action</Button>}
            title="Record no action"
            description="The reporter is told no breach was found."
            label="Why no action"
            actionLabel="Record no action"
            min={20}
            max={1000}
            onSubmit={async (note) => {
              await act.mutateAsync({ action: "NONE", note });
              toast({ tone: "success", title: "Report closed" });
            }}
          />
        </div>
        <SanctionAction r={r} />
      </div>
    </Card>
  );
}

function Target({ r }: { r: AdminReport }) {
  const t = r.target;
  const where = t.dispute_id
    ? { to: `/admin/disputes/${t.dispute_id}`, label: "Open the case" }
    : t.project_id
      ? { to: `/admin/projects/${t.project_id}`, label: "Open the project" }
      : null;
  return (
    <Card>
      <CardHeader
        title={`${TARGET_LABELS[t.type]} by ${t.user_name}`}
        action={
          <Link
            to={`/admin/users/${t.user_id}`}
            className="inline-flex min-h-11 items-center text-body-sm font-medium text-primary hover:underline"
          >
            Open the account
          </Link>
        }
      />
      <div className="p-5 pt-3">
        {t.text === null ? (
          <p className="text-body-sm text-text-muted">
            {t.type === "USER" ? "The report is about the person." : "The item is gone."}
          </p>
        ) : (
          <blockquote className="max-w-prose whitespace-pre-wrap border-l-2 border-border pl-3 text-body text-text [overflow-wrap:anywhere]">
            {t.text}
          </blockquote>
        )}
        {t.hidden ? (
          <p className="mt-2 text-caption text-text-muted">Hidden from readers.</p>
        ) : null}
        {where ? (
          <Link
            to={where.to}
            className="mt-2 inline-flex min-h-11 items-center text-body-sm font-medium text-primary hover:underline"
          >
            {where.label}
          </Link>
        ) : null}
      </div>
    </Card>
  );
}

export function ReportPage() {
  const { reportId = "" } = useParams();
  const q = useAdminReport(reportId);
  const crumbs = (
    <Breadcrumbs items={[{ label: "Reports", to: "/admin/reports" }, { label: "Report" }]} />
  );
  if (q.isPending)
    return (
      <div role="status" aria-label="Loading the report" className="space-y-4">
        <Skeleton className="h-10 w-2/3" />
        <Skeleton className="h-48" />
      </div>
    );
  if (q.isError)
    return (
      <>
        <PageHeader breadcrumbs={crumbs} title="Report" />
        <Card>
          {q.error instanceof ApiError && q.error.status === 404 ? (
            <EmptyState
              icon={<Flag className="size-6" aria-hidden="true" />}
              title="Report not found"
              description="It doesn’t exist, or it’s about you and another admin handles it."
            />
          ) : (
            <ErrorState
              requestId={q.error instanceof ApiError ? q.error.requestId : null}
              onRetry={() => void q.refetch()}
            />
          )}
        </Card>
      </>
    );
  const r = q.data;
  return (
    <>
      <PageHeader
        breadcrumbs={crumbs}
        title={REPORT_CATEGORY_LABELS[r.category]}
        description={`Sent ${formatDateTime(r.created_at)} by ${r.reporter_name}. Only admins see who reported.`}
        action={<StatusBadge r={r} />}
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-2">
        <div className="flex flex-col gap-6">
          {r.urgent && r.can_act ? (
            <Alert tone="danger" title="Harassment or threats">
              Look at it first. If someone may be in danger, protect them before anything else.
            </Alert>
          ) : null}
          <Card>
            <CardHeader title="What the reporter wrote" />
            <p className="max-w-prose whitespace-pre-wrap p-5 pt-3 text-body text-text [overflow-wrap:anywhere]">
              {r.description}
            </p>
          </Card>
          <Target r={r} />
        </div>
        <div className="flex flex-col gap-6">
          {r.conflict ? (
            <Alert tone="info" title="Another admin handles this">
              {r.conflict}
            </Alert>
          ) : null}
          {r.can_act ? <Actions r={r} /> : null}
          {r.action ? (
            <Card>
              <CardHeader
                title={REPORT_ACTION_LABELS[r.action]}
                description={
                  r.handled_at
                    ? `By ${r.handled_by ?? "an admin"}, ${formatDateTime(r.handled_at)}`
                    : undefined
                }
              />
              <div className="p-5 pt-3">
                <p className="text-body text-text [overflow-wrap:anywhere]">{r.outcome_note}</p>
                {r.misconduct_case_id ? (
                  <Link
                    to={`/admin/disputes/${r.misconduct_case_id}`}
                    className="mt-2 inline-flex min-h-11 items-center text-body-sm font-medium text-primary hover:underline"
                  >
                    Open the misconduct case
                  </Link>
                ) : null}
              </div>
            </Card>
          ) : null}
          <Card>
            <CardHeader
              title="Integrity flags"
              description="Rating manipulation is checked through the flags."
            />
            {r.open_flags.length === 0 ? (
              <p className="p-5 pt-3 text-body-sm text-text-muted">
                No open flags about this person.
              </p>
            ) : (
              <ul className="p-5 pt-3">
                {r.open_flags.map((f) => (
                  <li key={f.id}>
                    <Link
                      to={`/admin/flags/${f.id}`}
                      className="inline-flex min-h-11 items-center text-body-sm font-medium text-primary hover:underline"
                    >
                      Flag {f.rule}, {formatDateTime(f.created_at)}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
