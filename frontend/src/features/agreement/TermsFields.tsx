/** The project-level terms the client chooses (§25.5.1), in the wizard and when editing. */
import { Switch } from "@/components/ui/Choice";
import { FormField, Textarea } from "@/components/ui/Field";
import { Select, type Option } from "@/components/ui/Select";
import {
  CONFIDENTIALITY_LABEL,
  FUNDING_OPTIONS,
  IP_LABEL,
  NOTICE_OPTIONS,
  optionsOf,
  PORTFOLIO_LABEL,
  RESPONSE_OPTIONS,
  REVIEW_OPTIONS,
  type ProjectTerms,
} from "./terms";

export function TermsFields({
  value,
  onChange,
  errors,
}: {
  value: ProjectTerms;
  onChange: (patch: Partial<ProjectTerms>) => void;
  errors: Record<string, string>;
}) {
  const choose = (
    key: keyof ProjectTerms,
    label: string,
    hint: string,
    options: Option[],
    numeric = false,
  ) => (
    <FormField label={label} hint={hint} error={errors[key]}>
      {(a11y) => (
        <Select
          {...a11y}
          value={String(value[key])}
          options={options}
          onChange={(v) => {
            onChange({ [key]: numeric ? Number(v) : v });
          }}
        />
      )}
    </FormField>
  );
  const write = (
    key: "client_provides" | "confidentiality_notes" | "extra_terms",
    label: string,
    hint: string,
    max: number,
  ) => (
    <FormField label={label} hint={hint} error={errors[key]} className="sm:col-span-2">
      {(a11y) => (
        <Textarea
          {...a11y}
          rows={3}
          maxLength={max}
          value={value[key]}
          onChange={(e) => {
            onChange({ [key]: e.target.value });
          }}
        />
      )}
    </FormField>
  );
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5 sm:grid-cols-2">
      {write(
        "client_provides",
        "What you provide (optional)",
        "Access, content, accounts or data the team needs from you.",
        1000,
      )}
      {choose(
        "review_days",
        "Time to review work",
        "How long you take to answer a submitted milestone.",
        REVIEW_OPTIONS,
        true,
      )}
      {choose(
        "funding_days",
        "Time to fund a milestone",
        "Counted from when the milestone is ready to start.",
        FUNDING_OPTIONS,
        true,
      )}
      {choose(
        "response_hours",
        "Time to answer questions",
        "For both sides, in the project discussion.",
        RESPONSE_OPTIONS,
        true,
      )}
      {choose(
        "notice_days",
        "Notice before leaving",
        "What a member is asked to give. Nobody is made to stay.",
        NOTICE_OPTIONS,
        true,
      )}
      {choose(
        "ip_ownership",
        "Who owns the work",
        "Ownership or the licence passes when a milestone is paid.",
        optionsOf(IP_LABEL),
      )}
      {choose(
        "portfolio_use",
        "Portfolio",
        "Whether the team may show the finished work.",
        optionsOf(PORTFOLIO_LABEL),
      )}
      {choose(
        "confidentiality",
        "Confidentiality",
        "It never stops anyone from giving evidence to DevSync.",
        optionsOf(CONFIDENTIALITY_LABEL),
      )}
      <div className="space-y-3">
        <Switch
          label="Source code is included"
          checked={value.source_code_included}
          onCheckedChange={(on) => {
            onChange({ source_code_included: on });
          }}
        />
        <Switch
          label="Material is returned or deleted at the end"
          checked={value.return_or_delete_on_end}
          onCheckedChange={(on) => {
            onChange({ return_or_delete_on_end: on });
          }}
        />
      </div>
      {write(
        "confidentiality_notes",
        "Confidentiality notes (optional)",
        "What needs special care, and who may see it.",
        1000,
      )}
      {write(
        "extra_terms",
        "Anything else (optional)",
        "These terms can’t override the rights and dispute policy or the law.",
        2000,
      )}
    </div>
  );
}
