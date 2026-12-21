/**
 * A user's sanctions for admins (screen 44, §25.7; D386): the history and earlier findings as a
 * guide, issuing one, lifting it, and the review of its appeal by a senior admin who didn't issue
 * it. Appeals that wait are listed under Users → Appeals. Senior admins also say who else is one.
 */
import { Scale } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import type {
  AdminSanction,
  AdminUserSanctions,
  SanctionAppealDecisionBody,
  SanctionKind,
} from "@/api/types";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { Checkbox, RadioGroup } from "@/components/ui/Choice";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState } from "@/components/ui/Feedback";
import { Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { appealStatusLabel, disputeCategoryLabel } from "@/features/disputes/labels";
import {
  changeSenior,
  claimSanctionAppeal,
  decideSanctionAppeal,
  issueSanction,
  liftSanction,
  useSanctionAppeals,
  useUserSanctions,
} from "@/features/sanctions/api";
import { FACTORS, SANCTION_KINDS, SANCTION_LABELS } from "@/features/sanctions/labels";
import { SanctionItem } from "@/features/sanctions/SanctionCard";
import { SanctionDialog } from "@/features/sanctions/SanctionDialog";
import {
  newSanction,
  SanctionFields,
  sanctionTodo,
  toSanction,
} from "@/features/sanctions/SanctionFields";
import { formatDate, formatDateTime } from "@/lib/format";
import { useRefreshUsers } from "./api";

export const NO_CONFLICT =
  "I didn’t issue this sanction, and I have no personal or financial interest in the result";

function Failed({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <ErrorState requestId={error instanceof ApiError ? error.requestId : null} onRetry={retry} />
  );
}

function ClaimAppeal({ appealId }: { appealId: string }) {
  const refresh = useRefreshUsers();
  const [open, setOpen] = useState(false);
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        setSure(false);
        setError(null);
      }}
      trigger={<Button>Take this appeal</Button>}
      title="Take this appeal?"
      footer={
        <Button
          disabled={!sure}
          loading={busy}
          onClick={() => {
            setBusy(true);
            claimSanctionAppeal(appealId)
              .then(async () => {
                setOpen(false);
                toast({ tone: "success", title: "You are reviewing this appeal" });
                await refresh();
              })
              .catch((e: unknown) => {
                setError(e instanceof ApiError ? e.message : "That didn’t work. Try again.");
              })
              .finally(() => {
                setBusy(false);
              });
          }}
        >
          Take this appeal
        </Button>
      }
    >
      <Checkbox
        label={NO_CONFLICT}
        checked={sure}
        onCheckedChange={(on) => {
          setSure(on === true);
        }}
      />
      {error ? (
        <Alert tone="danger" className="mt-3">
          {error}
        </Alert>
      ) : null}
    </Dialog>
  );
}

const RESULTS = [
  { value: "CONFIRMED", label: "Keep the sanction" },
  { value: "MODIFIED", label: "Replace it with a milder one" },
  { value: "REVERSED", label: "End the sanction" },
] as const;

function DecideAppeal({
  s,
  appealId,
  data,
}: {
  s: AdminSanction;
  appealId: string;
  data: AdminUserSanctions;
}) {
  const refresh = useRefreshUsers();
  const [result, setResult] = useState<SanctionAppealDecisionBody["result"]>("CONFIRMED");
  // Milder or the same kind: an appeal never makes a sanction harder.
  const milder = SANCTION_KINDS.slice(0, SANCTION_KINDS.indexOf(s.kind) + 1).filter(
    (k) => k !== "BAN",
  );
  const [draft, setDraft] = useState(() => newSanction(milder.at(-1) ?? "INFORMAL_WARNING"));
  const missing = result === "MODIFIED" ? sanctionTodo(draft, data.max_days) : [];
  return (
    <ReasonDialog
      trigger={<Button>Decide the appeal</Button>}
      title="Decide the appeal"
      description="Your decision is final on DevSync. You’ll be asked for an authenticator code."
      label="Reason for the result"
      actionLabel="Decide appeal"
      min={50}
      max={4000}
      stepUp
      ready={missing.length === 0}
      onSubmit={async (reason) => {
        await decideSanctionAppeal(appealId, {
          result,
          reason,
          replacement: result === "MODIFIED" ? toSanction(draft) : null,
        });
        await refresh();
        toast({ tone: "success", title: "Appeal decided" });
      }}
    >
      <RadioGroup
        legend="Result"
        value={result}
        onValueChange={(v) => {
          setResult(v as SanctionAppealDecisionBody["result"]);
        }}
        options={[...RESULTS]}
      />
      {result === "MODIFIED" ? (
        <>
          <SanctionFields
            draft={draft}
            kinds={milder}
            sections={data.policy_sections}
            maxDays={data.max_days}
            onChange={setDraft}
          />
          {missing.length ? (
            <p className="text-body-sm text-text-muted">Still needed: {missing.join(", ")}.</p>
          ) : null}
        </>
      ) : null}
    </ReasonDialog>
  );
}

function SanctionActions({ s, data }: { s: AdminSanction; data: AdminUserSanctions }) {
  const refresh = useRefreshUsers();
  return (
    <>
      <details className="text-body-sm">
        <summary className="flex min-h-11 cursor-pointer items-center font-medium text-primary lg:min-h-0">
          What was weighed
        </summary>
        <dl className="mt-2 grid gap-x-4 gap-y-1 sm:grid-cols-[14rem_minmax(0,1fr)]">
          {FACTORS.map(([k, words]) => (
            <div key={k} className="contents">
              <dt className="text-text-muted">{words}</dt>
              <dd className="text-text [overflow-wrap:anywhere]">{s.factors[k]}</dd>
            </div>
          ))}
        </dl>
      </details>
      <p className="text-caption text-text-muted">Issued by {s.decided_by}</p>
      {s.appeal_conflict && s.appeal && !s.appeal.decided_at ? (
        <p className="text-body-sm text-text-muted">{s.appeal_conflict}</p>
      ) : null}
      {s.can_lift || s.can_claim_appeal || s.can_decide_appeal ? (
        <div className="flex flex-col gap-2 sm:flex-row">
          {s.appeal && s.can_claim_appeal ? <ClaimAppeal appealId={s.appeal.id} /> : null}
          {s.appeal && s.can_decide_appeal ? (
            <DecideAppeal s={s} appealId={s.appeal.id} data={data} />
          ) : null}
          {s.can_lift ? (
            <ReasonDialog
              trigger={<Button variant="outline">Lift sanction</Button>}
              title={`Lift this ${SANCTION_LABELS[s.kind].toLowerCase()}`}
              description="It ends now, and so does an appeal of it. The person reads your reason. You’ll be asked for an authenticator code."
              label="Reason"
              actionLabel="Lift sanction"
              max={2000}
              stepUp
              onSubmit={async (reason) => {
                await liftSanction(s.id, reason);
                await refresh();
                toast({ tone: "success", title: "Sanction lifted" });
              }}
            />
          ) : null}
        </div>
      ) : null}
    </>
  );
}

function Findings({ data }: { data: AdminUserSanctions }) {
  if (data.findings.length === 0) return null;
  return (
    <div className="border-t border-border p-5">
      <h3 className="text-body-sm font-semibold text-text">Earlier findings</h3>
      <p className="mt-0.5 text-body-sm text-text-muted">
        Decided disputes that found against them. A guide for you, never a rule.
      </p>
      <ul className="mt-2 divide-y divide-border">
        {data.findings.map((f) => (
          <li key={f.dispute_id} className="py-2">
            <Link
              to={`/admin/disputes/${f.dispute_id}`}
              className="inline-flex min-h-11 items-center text-body-sm font-medium text-primary hover:underline lg:min-h-0"
            >
              {disputeCategoryLabel(f.category as Parameters<typeof disputeCategoryLabel>[0])},{" "}
              {formatDate(f.decided_at)}
            </Link>
            <p className="text-body-sm text-text [overflow-wrap:anywhere]">{f.summary}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function SanctionsCard({ userId }: { userId: string }) {
  const q = useUserSanctions(userId);
  const refresh = useRefreshUsers();
  if (q.isPending) return <Skeleton className="h-40" />;
  if (q.isError)
    return (
      <Card>
        <Failed error={q.error} retry={() => void q.refetch()} />
      </Card>
    );
  const data = q.data;
  const kinds = SANCTION_KINDS.filter((k) => k !== "BAN" || data.can_ban) as [
    SanctionKind,
    ...SanctionKind[],
  ];
  return (
    <Card id="sanctions" className="scroll-mt-24">
      <CardHeader
        title="Sanctions"
        description="Warnings, limits, suspensions and bans, newest first."
        action={
          data.can_issue ? (
            <SanctionDialog
              trigger={<Button variant="outline">Issue a sanction</Button>}
              title={`Issue a sanction for ${data.display_name}`}
              description="Choose the mildest one that fits. They’re told what applies, why and how to appeal. You’ll be asked for an authenticator code."
              actionLabel="Issue sanction"
              kinds={kinds}
              sections={data.policy_sections}
              maxDays={data.max_days}
              onSubmit={async (body) => {
                await issueSanction(userId, body);
                await refresh();
                toast({ tone: "success", title: "Sanction issued" });
              }}
            />
          ) : null
        }
      />
      {data.items.length === 0 ? (
        <p className="px-5 pb-5 pt-2 text-body-sm text-text-muted">None so far.</p>
      ) : (
        <ul className="divide-y divide-border">
          {data.items.map((s) => (
            <SanctionItem key={s.id} s={s} caseLink={(id) => `/admin/disputes/${id}`}>
              <SanctionActions s={s} data={data} />
            </SanctionItem>
          ))}
        </ul>
      )}
      <Findings data={data} />
    </Card>
  );
}

/** Beside the account actions, for a senior admin looking at another admin. */
export function SeniorCard({ userId }: { userId: string }) {
  const data = useUserSanctions(userId).data;
  const refresh = useRefreshUsers();
  if (!data || (!data.senior && !data.can_change_senior)) return null;
  const next = !data.senior;
  return (
    <Card className="mt-6 flex flex-col gap-3 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-body font-semibold text-text">Senior admin</h2>
        <Badge tone={data.senior ? "primary" : "neutral"}>{data.senior ? "Yes" : "No"}</Badge>
      </div>
      <p className="text-body-sm text-text-muted">
        Senior admins review appeals, assign cases and can ban someone.
      </p>
      {data.can_change_senior ? (
        <ReasonDialog
          trigger={
            <Button variant="outline">{next ? "Make senior admin" : "Remove senior role"}</Button>
          }
          title={
            next
              ? `Make ${data.display_name} a senior admin`
              : `Remove the senior role from ${data.display_name}`
          }
          description="It applies at once and is kept in the audit log. You’ll be asked for an authenticator code."
          label="Reason"
          actionLabel={next ? "Make senior admin" : "Remove senior role"}
          stepUp
          onSubmit={async (reason) => {
            await changeSenior(userId, next, reason);
            await refresh();
            toast({ tone: "success", title: next ? "Senior admin added" : "Senior role removed" });
          }}
        />
      ) : null}
    </Card>
  );
}

/** Users → Appeals: sanctions that don't belong to a dispute (those are decided on the case). */
export function SanctionAppealList() {
  const q = useSanctionAppeals();
  return (
    <Card>
      {q.isPending ? (
        <div className="p-5" role="status" aria-label="Loading appeals">
          <Skeleton className="h-24" />
        </div>
      ) : q.isError ? (
        <Failed error={q.error} retry={() => void q.refetch()} />
      ) : q.data.items.length === 0 ? (
        <EmptyState
          icon={<Scale className="size-6" aria-hidden="true" />}
          title="No appeals waiting"
          description="Appeals of warnings, limits, suspensions and bans appear here. Those that belong to a dispute are under Disputes."
        />
      ) : (
        <ul className="divide-y divide-border">
          {q.data.items.map((a) => (
            <li key={a.id} className="flex flex-col gap-1 px-5 py-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Link
                  to={`/admin/users/${a.user_id}#sanctions`}
                  aria-label={`Open the appeal by ${a.appellant}`}
                  className="inline-flex min-h-11 items-center font-medium text-primary hover:underline lg:min-h-0"
                >
                  {a.appellant}
                </Link>
                <Badge tone={a.status === "FILED" ? "warning" : "info"}>
                  {appealStatusLabel(a.status as Parameters<typeof appealStatusLabel>[0])}
                </Badge>
              </div>
              <p className="text-body-sm text-text-muted">
                {SANCTION_LABELS[a.kind]}, <span data-volatile>{formatDateTime(a.created_at)}</span>
                {a.reviewer ? `. Reviewed by ${a.reviewer}` : ""}
              </p>
              {a.conflict ? <p className="text-body-sm text-text-muted">{a.conflict}</p> : null}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
