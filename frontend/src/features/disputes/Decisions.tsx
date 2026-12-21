/**
 * The decision record and what a party can do with it (§25.6.3 stages 4 and 5; D383–D385): the
 * findings with the records and rules they rest on, "Accept the decision", and one appeal within
 * the window. Every decision and appeal carries the legal boundary (§25.0).
 */
import { useState } from "react";
import { ApiError } from "@/api/client";
import type { AppealIn, CaseAppeal, CaseDecision, CaseProcess, DisputeView } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Checkbox } from "@/components/ui/Choice";
import { Badge, Card, CardHeader } from "@/components/ui/Display";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { ConfirmDialog, Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { useIntentKey } from "@/features/payments/api";
import { sanctionTitle } from "@/features/sanctions/labels";
import { formatDateTime } from "@/lib/format";
import { textLength } from "@/lib/text";
import { useAppeal, useCaseStep } from "./api";
import {
  LEGAL_BOUNDARY,
  appealPartLabel,
  appealResultLabel,
  appealStatusLabel,
  evidenceLabel,
  findingLabel,
  resultLabel,
  termLabel,
} from "./labels";
import { FactsList } from "./Offers";
import { ProjectFilePicker } from "./ProjectFilePicker";

function evidenceWords(d: CaseDecision): string {
  const kinds = d.evidence_considered.filter((e) => e.kind === "SNAPSHOT");
  const count = (kind: string) => d.evidence_considered.filter((e) => e.kind === kind).length;
  const plural = (n: number, one: string) => `${String(n)} ${one}${n === 1 ? "" : "s"}`;
  return [
    ...kinds.map((e) => evidenceLabel(e.ref as Parameters<typeof evidenceLabel>[0])),
    count("STATEMENT") ? plural(count("STATEMENT"), "statement") : "",
    count("FILE") ? plural(count("FILE"), "file") : "",
  ]
    .filter(Boolean)
    .join(", ");
}

function Text({ title, children }: { title: string; children: string }) {
  return (
    <div>
      <h3 className="text-body-sm font-semibold text-text">{title}</h3>
      <p className="mt-1 whitespace-pre-line text-body text-text [overflow-wrap:anywhere]">
        {children}
      </p>
    </div>
  );
}

export function DecisionRecord({
  decision: d,
  terms = {},
}: {
  decision: CaseDecision;
  /** The words of each term, where the reader's screen has them. */
  terms?: Record<string, string>;
}) {
  const about = d.finding_subjects.length ? `: ${d.finding_subjects.join(", ")}` : "";
  return (
    <article className="flex flex-col gap-4 p-5">
      <header>
        <p className="text-body font-semibold text-text">
          {d.appeal_result ? `Appeal: ${appealResultLabel(d.appeal_result)}` : "Decision"}
          {d.appeal_result === "CONFIRMED" || d.appeal_result === "RETURNED"
            ? ""
            : `: ${resultLabel(d.outcome.kind)}`}
        </p>
        <p className="text-caption text-text-muted" data-volatile>
          {formatDateTime(d.created_at)}
          {d.decided_by ? `, by ${d.decided_by}` : ""}
        </p>
        <FactsList facts={d.outcome} />
      </header>
      <Text title="Summary">{d.summary}</Text>
      <Text title="Findings">{d.findings}</Text>
      <Text title="Why">{d.explanation}</Text>
      <dl className="grid gap-x-4 gap-y-2 text-body-sm sm:grid-cols-[10rem_minmax(0,1fr)]">
        <dt className="text-text-muted">Finding against</dt>
        <dd className="text-text">
          {findingLabel(d.finding_against)}
          {about}
        </dd>
        <dt className="text-text-muted">Records considered</dt>
        <dd className="text-text">{evidenceWords(d)}</dd>
        {d.terms_cited.length ? (
          <>
            <dt className="text-text-muted">Agreement terms</dt>
            <dd className="text-text">
              {d.terms_cited.map((t) => terms[t] ?? termLabel(t)).join("; ")}
            </dd>
          </>
        ) : null}
        <dt className="text-text-muted">Policy sections</dt>
        <dd className="text-text">{d.policy_sections.join(", ")}</dd>
        {d.sanctions.length ? (
          <>
            <dt className="text-text-muted">{d.decided_by ? "Sanctions" : "Your sanction"}</dt>
            <dd className="text-text">
              {d.sanctions.map((s) => (
                <span key={s.id} className="block">
                  {d.decided_by ? `${s.name}: ` : ""}
                  {sanctionTitle(s.kind, s.scopes)}
                  {s.ends_at ? <span data-volatile> until {formatDateTime(s.ends_at)}</span> : null}
                </span>
              ))}
            </dd>
          </>
        ) : null}
      </dl>
    </article>
  );
}

const PARTS = ["FINDINGS", "OUTCOME", "SANCTION", "PROCEDURE"] as const;
const MIN = 50;

function AppealForm({ view }: { view: DisputeView }) {
  const [open, setOpen] = useState(false);
  const [parts, setParts] = useState<AppealIn["parts"]>([]);
  const [grounds, setGrounds] = useState("");
  const [overlooked, setOverlooked] = useState("");
  const [procedure, setProcedure] = useState("");
  const [files, setFiles] = useState<string[]>([]);
  const appeal = useAppeal(view.id);
  // A party reads only their own sanctions, so any that is here is theirs to challenge.
  const sanctioned = view.process?.decisions.some((d) => d.sanctions.length > 0) ?? false;
  const ready = parts.length > 0 && textLength(grounds.trim()) >= MIN;
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) appeal.reset();
      }}
      trigger={<Button variant="outline">Appeal the decision</Button>}
      title="Appeal the decision"
      description="A senior admin who had no part in the decision reviews it. You can appeal once."
      size="lg"
      footer={
        <Button
          disabled={!ready}
          loading={appeal.isPending}
          onClick={() => {
            appeal
              .file({
                parts,
                grounds: grounds.trim(),
                overlooked_evidence: overlooked.trim() || null,
                procedural_issue: procedure.trim() || null,
                file_ids: files,
              })
              .then(
                () => {
                  setOpen(false);
                  toast({ tone: "success", title: "Appeal filed" });
                },
                () => undefined, // shown in the form
              );
          }}
        >
          File appeal
        </Button>
      }
    >
      <div className="flex flex-col gap-5">
        <fieldset className="flex flex-col gap-1">
          <legend className="mb-1 text-body-sm font-medium text-text">What you challenge</legend>
          {PARTS.filter((p) => p !== "SANCTION" || sanctioned).map((p) => (
            <Checkbox
              key={p}
              label={appealPartLabel(p)}
              checked={parts.includes(p)}
              onCheckedChange={(on) => {
                setParts(on ? [...parts, p] : parts.filter((x) => x !== p));
              }}
            />
          ))}
        </fieldset>
        <FormField
          label="Why the decision should change"
          hint="Between 50 and 4,000 characters."
          required
        >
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
        {open ? (
          <ProjectFilePicker projectId={view.project_id} chosen={files} onChange={setFiles} />
        ) : null}
        {appeal.error ? (
          <Alert tone="danger" title="Not filed">
            {appeal.error instanceof ApiError ? appeal.error.message : "Try again."}
          </Alert>
        ) : null}
      </div>
    </Dialog>
  );
}

export function AppealItem({ appeal: a, caseId }: { appeal: CaseAppeal; caseId?: string }) {
  const step = useCaseStep(caseId ?? "");
  return (
    <li className="flex flex-col gap-2 px-5 py-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-text">
          {a.mine ? "Your appeal" : `Appeal by ${a.appellant}`}
        </p>
        <Badge
          tone={a.status === "DECIDED" ? "success" : a.status === "WITHDRAWN" ? "neutral" : "info"}
        >
          {a.result ? appealResultLabel(a.result) : appealStatusLabel(a.status)}
        </Badge>
      </div>
      <p className="text-caption text-text-muted" data-volatile>
        Filed {formatDateTime(a.created_at)}. Challenges:{" "}
        {a.parts.map((p) => appealPartLabel(p).toLowerCase()).join(", ")}.
      </p>
      <p className="whitespace-pre-line text-body-sm text-text [overflow-wrap:anywhere]">
        {a.grounds}
      </p>
      {a.overlooked_evidence ? (
        <p className="text-body-sm text-text [overflow-wrap:anywhere]">
          <span className="text-text-muted">Overlooked evidence: </span>
          {a.overlooked_evidence}
        </p>
      ) : null}
      {a.procedural_issue ? (
        <p className="text-body-sm text-text [overflow-wrap:anywhere]">
          <span className="text-text-muted">Procedure: </span>
          {a.procedural_issue}
        </p>
      ) : null}
      {a.file_ids?.length ? (
        <p className="text-caption text-text-muted">
          {a.file_ids.length} {a.file_ids.length === 1 ? "file" : "files"} attached
        </p>
      ) : null}
      {step.error ? (
        <Alert tone="danger">
          {step.error instanceof ApiError ? step.error.message : "That didn’t work. Try again."}
        </Alert>
      ) : null}
      {caseId && a.mine && a.status === "FILED" ? (
        <div>
          <ConfirmDialog
            trigger={<Button variant="outline">Withdraw appeal</Button>}
            title="Withdraw your appeal?"
            description="The decision stays as it is. You can’t appeal it again."
            confirmLabel="Withdraw appeal"
            onConfirm={() =>
              step.mutateAsync({ path: `/appeals/${a.id}/withdraw` }).then(
                () => {
                  toast({ tone: "success", title: "Appeal withdrawn" });
                },
                () => undefined,
              )
            }
          />
        </div>
      ) : null}
    </li>
  );
}

function AcceptDecision({ view }: { view: DisputeView }) {
  const step = useCaseStep(view.id);
  const intent = useIntentKey();
  return (
    <>
      <ConfirmDialog
        trigger={<Button>Accept the decision</Button>}
        title="Accept the decision?"
        description="You give up your appeal. Once everyone has accepted, the decision is carried out at once."
        confirmLabel="Accept the decision"
        destructive={false}
        onConfirm={() =>
          step
            .mutateAsync({ path: `/disputes/${view.id}/accept-decision`, key: intent.key() })
            .then(
              () => {
                toast({ tone: "success", title: "Decision accepted" });
              },
              () => undefined,
            )
        }
      />
      {step.error ? (
        <Alert tone="danger">
          {step.error instanceof ApiError ? step.error.message : "That didn’t work. Try again."}
        </Alert>
      ) : null}
    </>
  );
}

export function Decisions({ view, process }: { view: DisputeView; process: CaseProcess }) {
  if (process.decisions.length === 0) return null;
  return (
    <>
      <Card>
        <CardHeader
          title="Decision"
          description={
            process.waiting_to_run
              ? "It is carried out once the time to appeal has passed, or when everyone accepts it."
              : undefined
          }
        />
        <div className="divide-y divide-border">
          {process.decisions.map((d) => (
            <DecisionRecord key={d.id} decision={d} />
          ))}
        </div>
        <div className="flex flex-col gap-3 border-t border-border p-5">
          {process.accepted_by.length ? (
            <p className="text-body-sm text-text">Accepted by {process.accepted_by.join(", ")}.</p>
          ) : null}
          {process.can_accept || process.can_appeal ? (
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              {process.can_accept ? <AcceptDecision view={view} /> : null}
              {process.can_appeal ? <AppealForm view={view} /> : null}
            </div>
          ) : null}
          <p className="text-caption text-text-muted">{LEGAL_BOUNDARY}</p>
        </div>
      </Card>
      {process.appeals.length ? (
        <Card>
          <CardHeader title="Appeals" />
          <ol className="divide-y divide-border">
            {process.appeals.map((a) => (
              <AppealItem key={a.id} appeal={a} caseId={view.id} />
            ))}
          </ol>
        </Card>
      ) : null}
    </>
  );
}
