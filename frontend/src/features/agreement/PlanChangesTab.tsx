/**
 * Workspace tab "Plan changes" (§25.5.4, D372): more work or time on a milestone, or a new
 * milestone at its own price. One side proposes, the other approves or rejects within three
 * working days; the server says who may do what.
 */
import { GitPullRequestArrow, Plus } from "lucide-react";
import { useState } from "react";
import { ApiError } from "@/api/client";
import type { PlanChange, PlanChangeBody } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { RadioGroup } from "@/components/ui/Choice";
import { Badge, Card, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState } from "@/components/ui/Feedback";
import { Field, FormField, Textarea } from "@/components/ui/Field";
import { ConfirmDialog, Sheet } from "@/components/ui/Overlay";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { useIntentKey } from "@/features/payments/api";
import { takaProblem, toPaisa, wholeIn } from "@/features/projects/schemas";
import { useWorkspace } from "@/features/workspace/context";
import { formatDateTime, formatDays, formatMoney } from "@/lib/format";
import { useAgreement, useAnswerChange, usePlanChanges, useProposeChange, type Verb } from "./api";
import { ItemsEditor, type Item } from "./ItemsEditor";
import { itemProblem, REVISION_OPTIONS } from "./terms";

const STATUS: Record<
  string,
  { label: string; tone: "warning" | "success" | "neutral" | "danger" }
> = {
  PENDING: { label: "Waiting for an answer", tone: "warning" },
  APPROVED: { label: "Approved", tone: "success" },
  REJECTED: { label: "Rejected", tone: "danger" },
  WITHDRAWN: { label: "Withdrawn", tone: "neutral" },
  EXPIRED: { label: "Not answered in time", tone: "neutral" },
};

function headline(c: PlanChange): string {
  if (c.kind === "CHANGE_ORDER") {
    return `New milestone “${c.name ?? ""}” for ${formatMoney(c.extra_paisa)}`;
  }
  return c.extra_days > 0
    ? `${formatDays(c.extra_days)} more for “${c.milestone_name}”`
    : `More work in “${c.milestone_name}”`;
}

function List({ title, items }: { title: string; items: { id: string; text: string }[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <h4 className="text-body-sm font-medium text-text">{title}</h4>
      <ul className="mt-1 list-disc pl-5 text-body-sm text-text-muted">
        {items.map((i) => (
          <li key={i.id}>{i.text}</li>
        ))}
      </ul>
    </div>
  );
}

const DONE: Record<Verb, string> = {
  approve: "Plan change approved",
  reject: "Plan change rejected",
  withdraw: "Plan change withdrawn",
};

function Change({ c, projectId }: { c: PlanChange; projectId: string }) {
  const answer = useAnswerChange(projectId);
  const intent = useIntentKey();
  const status = STATUS[c.status] ?? { label: c.status, tone: "neutral" as const };
  const error = answer.error instanceof ApiError ? answer.error.message : null;
  const send = async (verb: Verb) => {
    await answer.mutateAsync({ id: c.id, verb, key: intent.key() });
    intent.reset();
    toast({ tone: "success", title: DONE[verb] });
  };
  return (
    <Card className="space-y-4 p-5 [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-body font-semibold text-text">{headline(c)}</h3>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <p className="whitespace-pre-line text-body-sm text-text">{c.description}</p>
      <List title="Added deliverables" items={c.added_deliverables} />
      <List title="Added acceptance criteria" items={c.added_criteria} />
      <p className="text-body-sm text-text-muted">
        {c.kind === "CHANGE_ORDER"
          ? `Starts after “${c.milestone_name}” and takes ${formatDays(c.duration_days ?? 0)}. `
          : ""}
        Proposed by {c.proposed_by} ({c.by_client ? "client" : "team lead"}) on{" "}
        <span data-volatile>{formatDateTime(c.created_at)}</span>.{" "}
        {c.status === "PENDING" ? (
          <>
            Answer by <span data-volatile>{formatDateTime(c.respond_by)}</span>.
          </>
        ) : c.responded_by ? (
          `Answered by ${c.responded_by}.`
        ) : null}
        {c.agreement_version
          ? ` It is version ${String(c.agreement_version)} of the agreement.`
          : ""}
      </p>
      {c.response_note ? <p className="text-body-sm text-text">“{c.response_note}”</p> : null}
      {error ? <Alert tone="danger">{error}</Alert> : null}
      {c.can_answer ? (
        <div className="flex flex-col gap-2 sm:flex-row">
          <ConfirmDialog
            trigger={<Button>Approve change</Button>}
            title="Approve this plan change?"
            description={
              c.kind === "CHANGE_ORDER"
                ? `The budget grows by ${formatMoney(c.extra_paisa)} and the deadline by ${formatDays(c.duration_days ?? 0)}. The agreement gets a new version.`
                : `The deadline moves by ${formatDays(c.extra_days)}. The agreement gets a new version.`
            }
            confirmLabel="Approve change"
            destructive={false}
            onConfirm={() => send("approve").catch(() => undefined)}
          />
          <Button
            variant="outline"
            loading={answer.isPending}
            onClick={() => void send("reject").catch(() => undefined)}
          >
            Reject change
          </Button>
        </div>
      ) : null}
      {c.can_withdraw ? (
        <Button
          variant="outline"
          loading={answer.isPending}
          onClick={() => void send("withdraw").catch(() => undefined)}
        >
          Withdraw request
        </Button>
      ) : null}
    </Card>
  );
}

function Propose({ projectId, onClose }: { projectId: string; onClose: () => void }) {
  const agreement = useAgreement(projectId);
  const propose = useProposeChange(projectId);
  const [kind, setKind] = useState<PlanChangeBody["kind"]>("EXTEND_MILESTONE");
  const [milestone, setMilestone] = useState<string>();
  const [description, setDescription] = useState("");
  const [days, setDays] = useState("");
  const [name, setName] = useState("");
  const [price, setPrice] = useState("");
  const [revisions, setRevisions] = useState("2");
  const [deliverables, setDeliverables] = useState<Item[]>([]);
  const [criteria, setCriteria] = useState<Item[]>([]);
  const [touched, setTouched] = useState(false);
  const order = kind === "CHANGE_ORDER";
  const err = propose.error instanceof ApiError ? propose.error : null;
  const n = Number(days);

  const problems: Record<string, string> = {};
  if (!milestone) problems.milestone_id = "Choose a milestone.";
  if (description.trim().length < 20) problems.description = "Use at least 20 characters.";
  if (order) {
    if (!name.trim()) problems.name = "Name the new milestone.";
    if (!wholeIn(n, 1, 60) || days === "") problems.duration_days = "Use 1 to 60 days.";
    if (price.trim() === "" || takaProblem(price, 1)) {
      problems.extra_paisa = takaProblem(price, 1) ?? "Enter the price.";
    }
  } else if (days !== "" && !wholeIn(n, 0, 60)) {
    problems.extra_days = "Use 0 to 60 days.";
  }
  const short =
    deliverables.some((i) => itemProblem("deliverables", i.text)) ||
    criteria.some((i) => itemProblem("acceptance_criteria", i.text));
  if (short) problems.items = "Finish or remove the short items.";
  else if (order && (deliverables.length === 0 || criteria.length === 0)) {
    problems.items = "Add at least one deliverable and one criterion.";
  } else if (!order && n === 0 && deliverables.length + criteria.length === 0) {
    problems.items = "Add days, a deliverable or a criterion.";
  }
  const shown = (key: string) => (touched ? problems[key] : undefined) ?? err?.fields[key];

  const send = () => {
    setTouched(true);
    if (Object.keys(problems).length > 0 || !milestone) return;
    const texts = (items: Item[]) => items.map((i) => i.text.trim());
    propose.mutate(
      {
        kind,
        milestone_id: milestone,
        description: description.trim(),
        added_deliverables: texts(deliverables),
        added_criteria: texts(criteria),
        extra_days: order ? 0 : n,
        extra_paisa: order ? toPaisa(Number(price)) : 0,
        ...(order
          ? { name: name.trim(), duration_days: n, revisions_included: Number(revisions) }
          : {}),
      },
      {
        onSuccess: () => {
          toast({ tone: "success", title: "Plan change proposed" });
          onClose();
        },
      },
    );
  };

  return (
    <Sheet
      open
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
      title="Propose a plan change"
      description="The other side has three working days to answer. Nothing changes until they approve."
      footer={
        <Button loading={propose.isPending} onClick={send}>
          Propose change
        </Button>
      }
    >
      <div className="space-y-5">
        <RadioGroup
          legend="What changes"
          cards
          value={kind}
          onValueChange={(v) => {
            setKind(v as PlanChangeBody["kind"]);
          }}
          options={[
            {
              value: "EXTEND_MILESTONE",
              label: "More work or time",
              description: "On a milestone you already have. Its price stays the same.",
            },
            {
              value: "CHANGE_ORDER",
              label: "New paid work",
              description: "A new milestone with its own price, funded separately.",
            },
          ]}
        />
        <FormField
          label={order ? "Starts after" : "Milestone"}
          required
          error={shown("milestone_id")}
        >
          {(a11y) => (
            <Select
              {...a11y}
              value={milestone}
              onChange={setMilestone}
              placeholder="Choose a milestone"
              options={(agreement.data?.terms.milestones ?? []).map((m) => ({
                value: m.id,
                label: m.name,
              }))}
            />
          )}
        </FormField>
        {order ? (
          <Field
            label="Name of the new milestone"
            required
            maxLength={160}
            value={name}
            error={shown("name")}
            onChange={(e) => {
              setName(e.target.value);
            }}
          />
        ) : null}
        <FormField label="What is needed and why" required error={shown("description")}>
          <Textarea
            rows={4}
            maxLength={2000}
            value={description}
            onChange={(e) => {
              setDescription(e.target.value);
            }}
          />
        </FormField>
        <div className="grid grid-cols-2 gap-4">
          <Field
            label={order ? "Days it takes" : "Extra days"}
            type="number"
            inputMode="numeric"
            min={order ? 1 : 0}
            max={60}
            value={days}
            error={shown(order ? "duration_days" : "extra_days")}
            onChange={(e) => {
              setDays(e.target.value);
            }}
          />
          {order ? (
            <Field
              label="Price (৳)"
              type="number"
              inputMode="decimal"
              min={1}
              value={price}
              error={shown("extra_paisa")}
              onChange={(e) => {
                setPrice(e.target.value);
              }}
            />
          ) : null}
        </div>
        <ItemsEditor kind="deliverables" items={deliverables} onChange={setDeliverables} />
        <ItemsEditor kind="acceptance_criteria" items={criteria} onChange={setCriteria} />
        {order ? (
          <FormField label="Revisions included">
            {(a11y) => (
              <Select
                {...a11y}
                value={revisions}
                options={REVISION_OPTIONS}
                onChange={setRevisions}
              />
            )}
          </FormField>
        ) : null}
        {touched && problems.items ? <Alert tone="warning">{problems.items}</Alert> : null}
        {err ? <Alert tone="danger">{err.message}</Alert> : null}
      </div>
    </Sheet>
  );
}

export default function PlanChangesTab() {
  const { projectId } = useWorkspace();
  const q = usePlanChanges(projectId);
  const [proposing, setProposing] = useState(false);
  if (q.isPending) {
    return (
      <div aria-busy="true" aria-label="Loading plan changes">
        <Skeleton className="h-48 w-full rounded-xl" />
      </div>
    );
  }
  if (q.isError) {
    return (
      <Card>
        <ErrorState
          title="Plan changes didn’t load"
          requestId={q.error instanceof ApiError ? q.error.requestId : null}
          onRetry={() => void q.refetch()}
        />
      </Card>
    );
  }
  const { items, can_propose, why_not } = q.data;
  const button = can_propose ? (
    <Button
      onClick={() => {
        setProposing(true);
      }}
    >
      <Plus aria-hidden="true" /> Propose a change
    </Button>
  ) : null;
  return (
    <div className="max-w-4xl space-y-4">
      {items.length > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-h4 font-semibold text-text">Plan changes</h2>
          {button}
        </div>
      ) : null}
      {why_not ? <p className="text-body-sm text-text-muted">{why_not}</p> : null}
      {items.length === 0 ? (
        <Card>
          <EmptyState
            icon={<GitPullRequestArrow />}
            title="The plan is as agreed"
            description="New work, more time or a new price goes through a plan change that the client and the team lead both approve."
            action={button}
          />
        </Card>
      ) : (
        <ul className="space-y-4">
          {items.map((c) => (
            <li key={c.id}>
              <Change c={c} projectId={projectId} />
            </li>
          ))}
        </ul>
      )}
      {proposing ? (
        <Propose
          projectId={projectId}
          onClose={() => {
            setProposing(false);
          }}
        />
      ) : null}
    </div>
  );
}
