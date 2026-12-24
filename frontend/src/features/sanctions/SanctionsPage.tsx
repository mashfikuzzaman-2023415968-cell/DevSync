/**
 * Your sanctions (screen 61; §25.7, D386): what applies, why, until when, and one appeal. For a
 * suspended person this is also the home of restricted mode, with the ways that never close: an
 * open case, the export of their data and deletion.
 */
import { ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import type { MySanctions, Sanction } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { ConfirmDialog, Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { DeleteAccountCard, ExportCard } from "@/features/account/YourData";
import { useMyDisputes } from "@/features/disputes/api";
import { DisputeRows } from "@/features/disputes/DisputeList";
import { LegalCard } from "@/features/policies/LegalCard";
import { formatDateTime } from "@/lib/format";
import { textLength } from "@/lib/text";
import { useMySanctions, useSanctionAppeal } from "./api";
import { SanctionItem } from "./SanctionCard";

const MIN = 50;

function AppealDialog({ s }: { s: Sanction }) {
  const { file } = useSanctionAppeal(s.id);
  const [open, setOpen] = useState(false);
  const [grounds, setGrounds] = useState("");
  const [overlooked, setOverlooked] = useState("");
  const [procedure, setProcedure] = useState("");
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) file.reset();
      }}
      trigger={<Button>Appeal this sanction</Button>}
      title="Appeal this sanction"
      description="A senior admin who didn’t issue it reviews it. They can end it, make it milder or leave it, never make it harder. You can appeal once."
      size="lg"
      footer={
        <Button
          disabled={textLength(grounds.trim()) < MIN}
          loading={file.isPending}
          onClick={() => {
            file.mutate(
              {
                grounds: grounds.trim(),
                overlooked_evidence: overlooked.trim() || null,
                procedural_issue: procedure.trim() || null,
              },
              {
                onSuccess: () => {
                  setOpen(false);
                  toast({ tone: "success", title: "Appeal filed" });
                },
              },
            );
          }}
        >
          File appeal
        </Button>
      }
    >
      <div className="flex flex-col gap-5">
        <FormField label="Why it should change" hint="Between 50 and 4,000 characters." required>
          <Textarea
            value={grounds}
            maxLength={4000}
            counter
            rows={5}
            onChange={(e) => {
              setGrounds(e.target.value);
            }}
          />
        </FormField>
        <FormField label="Evidence that was overlooked (optional)">
          <Textarea
            value={overlooked}
            maxLength={2000}
            rows={3}
            onChange={(e) => {
              setOverlooked(e.target.value);
            }}
          />
        </FormField>
        <FormField label="A problem with the procedure (optional)">
          <Textarea
            value={procedure}
            maxLength={2000}
            rows={3}
            onChange={(e) => {
              setProcedure(e.target.value);
            }}
          />
        </FormField>
        {file.error ? (
          <Alert tone="danger" title="Not filed">
            {file.error instanceof ApiError ? file.error.message : "Try again."}
          </Alert>
        ) : null}
      </div>
    </Dialog>
  );
}

function AppealActions({ s }: { s: Sanction }) {
  const { withdraw } = useSanctionAppeal(s.id);
  if (s.appeal?.status === "FILED") {
    return (
      <div className="flex flex-col gap-2">
        <div>
          <ConfirmDialog
            trigger={<Button variant="outline">Withdraw appeal</Button>}
            title="Withdraw your appeal?"
            description="The sanction stays as it is. You can’t appeal it again."
            confirmLabel="Withdraw appeal"
            onConfirm={() =>
              withdraw.mutateAsync().then(
                () => {
                  toast({ tone: "success", title: "Appeal withdrawn" });
                },
                () => undefined, // shown below
              )
            }
          />
        </div>
        {withdraw.error ? (
          <Alert tone="danger">
            {withdraw.error instanceof ApiError
              ? withdraw.error.message
              : "That didn’t work. Try again."}
          </Alert>
        ) : null}
      </div>
    );
  }
  if (s.can_appeal && s.appeal_until) {
    return (
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <AppealDialog s={s} />
        <p className="text-body-sm text-text-muted" data-volatile>
          You can appeal until {formatDateTime(s.appeal_until)}.
        </p>
      </div>
    );
  }
  if (s.appeal_with_case && s.status === "ACTIVE") {
    return (
      <p className="text-body-sm text-text-muted">
        It is part of a decision. Appeal it with the decision, on the dispute’s page.
      </p>
    );
  }
  return null;
}

/** What still works while the account is suspended (§25.7.4). */
function RestrictedNotice({ m }: { m: MySanctions }) {
  const locks = m.items.filter(
    (s) => s.status === "ACTIVE" && (s.kind === "SUSPENSION" || s.kind === "BAN"),
  );
  const last = locks.some((s) => s.ends_at === null)
    ? null
    : (locks
        .map((s) => s.ends_at ?? "")
        .sort()
        .at(-1) ?? null);
  return (
    <Alert
      tone="danger"
      title={m.final ? "Your account is banned" : "Your account is suspended"}
      className="mb-6"
    >
      {m.final ? (
        <>The ban is final. You can still answer an open dispute and take or delete your data.</>
      ) : (
        <>
          {last ? <span data-volatile>It ends on {formatDateTime(last)}. </span> : null}
          Until then you can read this page, appeal, answer an open dispute and take or delete your
          data.
        </>
      )}
    </Alert>
  );
}

function OpenCases() {
  const q = useMyDisputes(null);
  return (
    <Card>
      <CardHeader title="Your disputes" description="You can answer and appeal as before." />
      {q.isPending ? (
        <div className="p-5" role="status" aria-label="Loading your disputes">
          <Skeleton className="h-20" />
        </div>
      ) : q.isError ? (
        <ErrorState
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      ) : (
        <div className="pt-3">
          <DisputeRows
            items={q.data.items}
            showProject
            empty={{ title: "No disputes", description: "You aren’t part of a dispute." }}
          />
        </div>
      )}
    </Card>
  );
}

export default function SanctionsPage() {
  const q = useMySanctions();
  const [params] = useSearchParams();
  const chosen = params.get("sanction");
  return (
    <>
      <PageHeader
        title="Your sanctions"
        description="Warnings and limits on your account, why they apply and what you can do."
      />
      {q.isPending ? (
        <div role="status" aria-label="Loading your sanctions">
          <Skeleton className="h-64" />
        </div>
      ) : q.isError ? (
        <Card>
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      ) : (
        <>
          {q.data.restricted ? <RestrictedNotice m={q.data} /> : null}
          <div className="flex flex-col gap-6">
            <Card>
              {q.data.items.length === 0 ? (
                <EmptyState
                  icon={<ShieldCheck className="size-6" aria-hidden="true" />}
                  title="Nothing on your account"
                  description="You have no warnings or limits."
                />
              ) : (
                <ul className="divide-y divide-border">
                  {q.data.items.map((s) => (
                    <SanctionItem
                      key={s.id}
                      s={s}
                      highlight={s.id === chosen}
                      caseLink={(id) => `/disputes/${id}`}
                    >
                      <AppealActions s={s} />
                    </SanctionItem>
                  ))}
                </ul>
              )}
            </Card>
            <p className="text-caption text-text-muted">
              {q.data.legal_boundary}{" "}
              <Link to="/policies/rights" className="text-primary underline underline-offset-2">
                Read the policy
              </Link>
            </p>
            {q.data.restricted ? (
              <>
                <OpenCases />
                <LegalCard />
                <ExportCard />
                <DeleteAccountCard />
              </>
            ) : null}
          </div>
        </>
      )}
    </>
  );
}
