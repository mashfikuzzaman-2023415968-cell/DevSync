/** The client changes the agreement while bidding is open (§25.5.2): a new version with a reason;
 * everyone with a bid is told. Kept items keep their ids. */
import { useState } from "react";
import { ApiError } from "@/api/client";
import type { Agreement } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Accordion } from "@/components/ui/Disclosure";
import { Alert } from "@/components/ui/Feedback";
import { FormField, Textarea } from "@/components/ui/Field";
import { Sheet } from "@/components/ui/Overlay";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import { useEditAgreement } from "./api";
import { ItemsEditor, type Item } from "./ItemsEditor";
import { listOk, REVISION_OPTIONS, TERM_KEYS, termsOf } from "./terms";
import { TermsFields } from "./TermsFields";

interface Row {
  id: string;
  name: string;
  deliverables: Item[];
  acceptance_criteria: Item[];
  revisions_included: number;
}

const rowsOf = (a: Agreement): Row[] =>
  a.terms.milestones.map((m) => ({
    id: m.id,
    name: m.name,
    deliverables: m.deliverables,
    acceptance_criteria: m.acceptance_criteria,
    revisions_included: m.revisions_included,
  }));
const clean = (items: Item[]) =>
  items.map((i) => (i.id ? { id: i.id, text: i.text.trim() } : { text: i.text.trim() }));
const same = (x: unknown, y: unknown) => JSON.stringify(x) === JSON.stringify(y);

export function EditAgreement({ agreement }: { agreement: Agreement }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        variant="outline"
        onClick={() => {
          setOpen(true);
        }}
      >
        Edit agreement
      </Button>
      {open ? (
        <EditSheet
          agreement={agreement}
          onClose={() => {
            setOpen(false);
          }}
        />
      ) : null}
    </>
  );
}

function EditSheet({ agreement, onClose }: { agreement: Agreement; onClose: () => void }) {
  const save = useEditAgreement(agreement.project_id);
  const [terms, setTerms] = useState(() => termsOf(agreement.terms));
  const [rows, setRows] = useState(() => rowsOf(agreement));
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const err = save.error instanceof ApiError ? save.error : null;

  const old = termsOf(agreement.terms);
  const oldRows = rowsOf(agreement);
  const changed = Object.fromEntries(
    TERM_KEYS.filter((k) => terms[k] !== old[k]).map((k) => [k, terms[k]]),
  );
  const milestones = rows.flatMap((r, i) => {
    const before = oldRows[i];
    if (!before || same(r, before)) return [];
    return [
      {
        id: r.id,
        deliverables: clean(r.deliverables),
        acceptance_criteria: clean(r.acceptance_criteria),
        revisions_included: r.revisions_included,
      },
    ];
  });
  const nothing = Object.keys(changed).length === 0 && milestones.length === 0;
  const incomplete = rows.some(
    (r) =>
      !listOk(
        "deliverables",
        r.deliverables.map((x) => x.text),
      ) ||
      !listOk(
        "acceptance_criteria",
        r.acceptance_criteria.map((x) => x.text),
      ),
  );
  const reasonError = reason.trim().length < 5 ? "Say what changed and why." : undefined;
  const update = (id: string, patch: Partial<Row>) => {
    setRows((all) => all.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  };

  return (
    <Sheet
      open
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
      title="Edit the agreement"
      description="Saving makes a new version and tells everyone who has bid."
      footer={
        <Button
          loading={save.isPending}
          onClick={() => {
            setTouched(true);
            if (nothing || incomplete || reasonError) return;
            save.mutate(
              { reason: reason.trim(), ...changed, milestones },
              {
                onSuccess: (a) => {
                  toast({ tone: "success", title: `Version ${String(a.version)} saved` });
                  onClose();
                },
              },
            );
          }}
        >
          Save new version
        </Button>
      }
    >
      <div className="space-y-6">
        <Accordion
          items={rows.map((r) => ({
            id: r.id,
            title: r.name,
            content: (
              <div className="space-y-5">
                {(["deliverables", "acceptance_criteria"] as const).map((kind) => (
                  <ItemsEditor
                    key={kind}
                    kind={kind}
                    items={r[kind]}
                    onChange={(next) => {
                      update(r.id, { [kind]: next });
                    }}
                  />
                ))}
                <FormField label="Revisions included">
                  {(a11y) => (
                    <Select
                      {...a11y}
                      value={String(r.revisions_included)}
                      options={REVISION_OPTIONS}
                      onChange={(v) => {
                        update(r.id, { revisions_included: Number(v) });
                      }}
                    />
                  )}
                </FormField>
              </div>
            ),
          }))}
        />
        <TermsFields
          value={terms}
          errors={err?.fields ?? {}}
          onChange={(patch) => {
            setTerms((t) => ({ ...t, ...patch }));
          }}
        />
        <FormField
          label="What changed and why"
          hint="Bidders read this."
          required
          error={touched ? reasonError : undefined}
        >
          <Textarea
            rows={3}
            value={reason}
            maxLength={500}
            onChange={(e) => {
              setReason(e.target.value);
            }}
          />
        </FormField>
        {touched && nothing ? (
          <Alert tone="info">Nothing has changed yet, so there is no new version to save.</Alert>
        ) : null}
        {touched && incomplete ? (
          <Alert tone="warning">
            Every milestone needs at least one complete deliverable and criterion.
          </Alert>
        ) : null}
        {err ? <Alert tone="danger">{err.message}</Alert> : null}
      </div>
    </Sheet>
  );
}
