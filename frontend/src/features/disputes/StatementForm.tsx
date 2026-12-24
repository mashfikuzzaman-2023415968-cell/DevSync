/** A party's words in a case (§25.6.3): a message in direct resolution, a statement in the formal
 * case, or the answer to an admin's question; with project files and the agreement terms it is
 * about. */
import { useState } from "react";
import { ApiError } from "@/api/client";
import type { Agreement, DisputeView } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { toast } from "@/components/ui/toast-store";
import { useAgreement } from "@/features/agreement/api";
import { useAddStatement } from "./api";
import { termLabel } from "./labels";
import { PickList, type Pick } from "./PickList";
import { ProjectFilePicker } from "./ProjectFilePicker";

const MAX_TERMS = 20;

/** What can be cited, by the keys the server knows (`dispute_decisions.agreement_terms`). */
export function citable(agreement: Agreement | undefined): Pick[] {
  if (!agreement) return [];
  const { milestones, ...rest } = agreement.terms;
  return [
    ...milestones.flatMap((m, i) =>
      [...m.deliverables, ...m.acceptance_criteria].map((item) => ({
        value: `m${String(i + 1)}.${item.id}`,
        label: `${m.name}: ${item.text}`,
      })),
    ),
    ...Object.keys(rest).map((key) => ({ value: key, label: termLabel(key) })),
  ];
}

export function StatementForm({
  view,
  question,
}: {
  view: DisputeView;
  /** The question this answers. */
  question?: { id: string; text: string };
}) {
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<string[]>([]);
  const [terms, setTerms] = useState<string[]>([]);
  const newCase = Boolean(view.process);
  const agreement = useAgreement(view.project_id, null, newCase);
  const add = useAddStatement(view.id);
  const terms_ = citable(agreement.data);
  const label = question
    ? "Your answer"
    : view.status === "NEGOTIATION"
      ? "Your message"
      : "Your statement";
  const send = question ? "Send answer" : view.status === "NEGOTIATION" ? "Send message" : "Add statement"; // prettier-ignore
  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate(
          {
            body: body.trim(),
            file_ids: files,
            ...(terms.length ? { terms } : {}),
            ...(question ? { kind: "INFO_ANSWER" as const, info_request_id: question.id } : {}),
          },
          {
            onSuccess: () => {
              setBody("");
              setFiles([]);
              setTerms([]);
              toast({
                tone: "success",
                title: question
                  ? "Answer sent"
                  : view.status === "NEGOTIATION"
                    ? "Message sent"
                    : "Statement added",
              });
            },
          },
        );
      }}
    >
      <FormField
        label={label}
        hint={
          question
            ? "An admin reads it with the case."
            : `What happened, in your words. ${String(view.statements_left)} left.`
        }
      >
        <Textarea
          value={body}
          maxLength={4000}
          counter
          rows={question ? 3 : 5}
          onChange={(e) => {
            setBody(e.target.value);
          }}
        />
      </FormField>
      {terms_.length ? (
        <PickList
          label="Agreement terms this is about (optional)"
          add="Add a term"
          options={terms_}
          chosen={terms}
          max={MAX_TERMS}
          onChange={setTerms}
        />
      ) : null}
      <ProjectFilePicker projectId={view.project_id} chosen={files} onChange={setFiles} />
      {add.error ? (
        <Alert tone="danger" title="Not sent">
          {add.error instanceof ApiError ? add.error.message : "Try again."}
        </Alert>
      ) : null}
      <div>
        <Button type="submit" disabled={body.trim().length < 1} loading={add.isPending}>
          {send}
        </Button>
      </div>
    </form>
  );
}
