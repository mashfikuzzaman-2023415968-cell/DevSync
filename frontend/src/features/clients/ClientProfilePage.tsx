/**
 * Client profile `/clients/:id` (screen 56, §25.3.6) for every signed-in user: the rating, the
 * verified payment records, category averages, twelve months of history and the written reviews
 * with the client's responses. No amounts, and an open dispute is never shown as a finding.
 */
import { CalendarDays, FileSearch, MessageSquareText, Star } from "lucide-react";
import type { ReactNode } from "react";
import { useParams } from "react-router";
import { ApiError } from "@/api/client";
import type { ClientRecord, ProjectPayments } from "@/api/types";
import { STAR_SCALE, TrendChart } from "@/components/TrendChart";
import { Button } from "@/components/ui/Button";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState, PageHeader, Progress } from "@/components/ui/Feedback";
import { CATEGORY_LABELS } from "@/features/reviews/labels";
import { formatDate, formatDateTime } from "@/lib/format";
import { useClientHistory, useClientProfile, useClientReviews, usePaymentRecords } from "./api";
import { HowNumbers } from "./HowNumbers";
import { useMe } from "@/features/auth/api";
import { ReportButton } from "@/features/reports/ReportButton";
import {
  againWords,
  CATEGORY_ORDER,
  RECORD_KINDS,
  RECORD_NOTES,
  RECORD_STATUS,
  reliabilityWords,
  reviewsWords,
  stars,
  starsSentence,
} from "./labels";
import { ReviewItem } from "./ReviewItem";

const requestId = (e: unknown) => (e instanceof ApiError ? e.requestId : null);
const MONTH = new Intl.DateTimeFormat("en-GB", {
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

function Fact({ label, value, note }: { label: string; value: ReactNode; note?: string }) {
  return (
    <div className="min-w-0 border-t border-border py-3">
      <dt className="text-body-sm text-text-muted">{label}</dt>
      <dd className="mt-0.5 text-lead font-semibold tabular text-text">{value}</dd>
      {note ? <dd className="text-caption text-text-muted">{note}</dd> : null}
    </div>
  );
}

function Records({ c }: { c: ClientRecord }) {
  const p = c.payments;
  return (
    <Card>
      <CardHeader
        title="Verified records"
        description="Counted from the platform’s own payment and project records."
      />
      <dl className="grid grid-cols-2 gap-x-6 px-5 pb-3 pt-3 md:grid-cols-4">
        <Fact label="Payment reliability" value={reliabilityWords(c)} />
        <Fact label="On time" value={p.on_time} />
        <Fact label="Late" value={p.late} />
        <Fact label="Waiting" value={p.pending} />
        <Fact
          label="Unresolved payment disputes"
          value={c.open_payment_disputes}
          {...(c.open_payment_disputes ? { note: "Not a finding against anyone" } : {})}
        />
        <Fact label="Resolved disputes" value={p.resolved} />
        <Fact label="Completed projects" value={c.completed_projects} />
        <Fact label="Would work with them again" value={againWords(c)} />
      </dl>
    </Card>
  );
}

function Categories({ c }: { c: ClientRecord }) {
  const shown = CATEGORY_ORDER.filter((k) => c.categories[k]);
  return (
    <Card>
      <CardHeader title="What developers rated" description="Averages out of 5." />
      {shown.length ? (
        <ul className="space-y-4 p-5">
          {shown.map((k) => {
            const a = c.categories[k];
            if (!a) return null;
            const label = CATEGORY_LABELS[k] ?? k;
            return (
              <li key={k}>
                <div className="mb-1.5 flex justify-between gap-3 text-body-sm">
                  <span className="text-text">{label}</span>
                  <span className="text-text-muted">
                    <span className="font-medium tabular text-text">{stars(a.average)}</span> from{" "}
                    {reviewsWords(a.n)}
                  </span>
                </div>
                <Progress value={Number(a.average)} max={5} label={`${label}, out of 5`} />
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="p-5 text-body-sm text-text-muted">
          Ratings appear after the first completed project.
        </p>
      )}
    </Card>
  );
}

function History({ id }: { id: string }) {
  const q = useClientHistory(id);
  return (
    <Card>
      <CardHeader title="Last 12 months" description="The rating at the end of each month." />
      <div className="p-5">
        {q.isPending ? (
          <Skeleton className="h-56 w-full" />
        ) : q.isError ? (
          <ErrorState requestId={requestId(q.error)} onRetry={() => void q.refetch()} />
        ) : q.data.points.length === 0 ? (
          <p className="text-body-sm text-text-muted">Nothing has changed on this record yet.</p>
        ) : (
          <>
            <TrendChart
              title="Rating by month"
              noun="month"
              scale={STAR_SCALE}
              points={q.data.points.map((p) => ({
                label: MONTH.format(new Date(p.month)),
                detail: `${String(p.on_time)} on time, ${String(p.late)} late, ${String(p.open_payment_disputes)} unresolved`,
              }))}
              series={[
                {
                  name: "Rating",
                  values: q.data.points.map((p) => (p.stars === null ? null : Number(p.stars) / 5)),
                },
              ]}
            />
            <h3 className="mt-6 text-body-sm font-medium text-text">Recent changes</h3>
            <ul className="mt-2 space-y-1 text-body-sm">
              {q.data.changes.slice(0, 5).map((c, i) => (
                <li key={`${c.at}-${String(i)}`} className="flex justify-between gap-4">
                  <span className="text-text">{c.reason}</span>
                  <span className="shrink-0 text-text-muted" data-volatile>
                    {formatDate(c.at)}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </Card>
  );
}

function ProjectRecords({ project }: { project: ProjectPayments }) {
  return (
    <li className="py-4">
      <h3 className="font-medium text-text [overflow-wrap:anywhere]">{project.project_title}</h3>
      <p className="text-caption text-text-muted">Completed {formatDate(project.completed_at)}</p>
      <ul className="mt-2 divide-y divide-border">
        {project.records.map((r, i) => {
          const s = RECORD_STATUS[r.status];
          return (
            <li
              key={`${r.milestone_name}-${r.kind}-${String(i)}`}
              className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2"
            >
              <div className="min-w-0">
                <p className="text-body-sm text-text [overflow-wrap:anywhere]">
                  {RECORD_KINDS[r.kind]}: {r.milestone_name}
                </p>
                <p className="text-caption text-text-muted" data-volatile>
                  Due {formatDateTime(r.due_at)}
                  {r.done_at ? `, done ${formatDateTime(r.done_at)}` : ""}
                  {r.note ? `. ${RECORD_NOTES[r.note]}` : ""}
                </p>
              </div>
              <Badge tone={s.tone}>{s.label}</Badge>
            </li>
          );
        })}
        {project.records.length === 0 ? (
          <li className="py-2 text-body-sm text-text-muted">No payment had a due date.</li>
        ) : null}
      </ul>
    </li>
  );
}

function PaymentRecords({ id }: { id: string }) {
  const q = usePaymentRecords(id);
  const items = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Card>
      <CardHeader
        title="Payment records"
        description="Completed projects only. Amounts stay private."
      />
      <div className="px-5 pb-5">
        {q.isPending ? (
          <Skeleton className="mt-3 h-32 w-full" />
        ) : q.isError ? (
          <ErrorState requestId={requestId(q.error)} onRetry={() => void q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<FileSearch />}
            title="No records yet"
            description="They appear when this client’s first project is completed."
          />
        ) : (
          <>
            <ul className="divide-y divide-border">
              {items.map((p) => (
                <ProjectRecords key={p.project_id} project={p} />
              ))}
            </ul>
            {q.hasNextPage ? (
              <Button
                variant="outline"
                loading={q.isFetchingNextPage}
                onClick={() => void q.fetchNextPage()}
              >
                Show more records
              </Button>
            ) : null}
          </>
        )}
      </div>
    </Card>
  );
}

function Reviews({ id }: { id: string }) {
  const q = useClientReviews(id);
  const items = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Card>
      <CardHeader title="Reviews from developers" description="Newest first." />
      <div className="px-5 pb-5">
        {q.isPending ? (
          <Skeleton className="mt-3 h-40 w-full" />
        ) : q.isError ? (
          <ErrorState requestId={requestId(q.error)} onRetry={() => void q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<MessageSquareText />}
            title="No reviews yet"
            description="Developers review a client when a project is completed."
          />
        ) : (
          <>
            <ul className="divide-y divide-border">
              {items.map((r) => (
                <ReviewItem key={r.id} clientId={id} review={r} />
              ))}
            </ul>
            {q.hasNextPage ? (
              <Button
                variant="outline"
                loading={q.isFetchingNextPage}
                onClick={() => void q.fetchNextPage()}
              >
                Show more reviews
              </Button>
            ) : null}
          </>
        )}
      </div>
    </Card>
  );
}

export default function ClientProfilePage() {
  const { clientId = "" } = useParams();
  const q = useClientProfile(clientId);
  const me = useMe();
  if (q.isPending)
    return (
      <div role="status" aria-label="Loading the client’s profile" className="space-y-6">
        <Skeleton className="h-16 w-2/3" />
        <Skeleton className="h-48 w-full rounded-xl" />
        <Skeleton className="h-64 w-full rounded-xl" />
      </div>
    );
  if (q.isError)
    return (
      <Card>
        {q.error instanceof ApiError && q.error.status === 404 ? (
          <EmptyState
            icon={<FileSearch />}
            title="Client not found"
            description="This profile doesn’t exist, or the account was deleted."
          />
        ) : (
          <ErrorState requestId={requestId(q.error)} onRetry={() => void q.refetch()} />
        )}
      </Card>
    );
  const c = q.data;
  return (
    <>
      <PageHeader
        title={c.name}
        description="Client on DevSync"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <HowNumbers />
            {me.data && me.data.id !== clientId && me.data.role !== "ADMIN" ? (
              <ReportButton targetType="USER" targetId={clientId} />
            ) : null}
          </div>
        }
      >
        <ul className="flex flex-wrap gap-x-6 gap-y-2 text-body-sm text-text-muted">
          <li className="inline-flex items-center gap-1.5 font-medium text-text">
            {c.stars === null ? null : (
              <Star className="size-4 fill-warning text-warning" aria-hidden="true" />
            )}
            {starsSentence(c)}
          </li>
          <li className="inline-flex items-center gap-1.5">
            <CalendarDays className="size-4" aria-hidden="true" />
            On DevSync since {formatDate(c.member_since)}
          </li>
          {c.is_you ? <li>This is your profile as others see it.</li> : null}
        </ul>
      </PageHeader>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
        <Records c={c} />
        <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-2">
          <Categories c={c} />
          <History id={clientId} />
        </div>
        <Reviews id={clientId} />
        <PaymentRecords id={clientId} />
      </div>
    </>
  );
}
