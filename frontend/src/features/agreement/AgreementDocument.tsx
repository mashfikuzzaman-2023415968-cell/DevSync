/** An agreement in plain language (screen 58): the facts first, then each milestone, the chosen
 * terms and the standard ones. */
import type { ReactNode } from "react";
import { Link } from "react-router";
import type { Agreement, AgreementMilestone } from "@/api/types";
import { Accordion } from "@/components/ui/Disclosure";
import { Badge, Card, CardHeader } from "@/components/ui/Display";
import { formatDate, formatDays, formatMoney } from "@/lib/format";
import { bpPercent } from "@/lib/money";
import { CONFIDENTIALITY_LABEL, IP_LABEL, PORTFOLIO_LABEL } from "./terms";

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(0,1fr)] gap-x-8 gap-y-4 sm:grid-cols-2">
      {rows.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <dt className="text-body-sm text-text-muted">{label}</dt>
          <dd className="mt-0.5 text-body-sm text-text [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const Written = ({ text }: { text: string }) => <span className="whitespace-pre-line">{text}</span>;

function Items({ title, items }: { title: string; items: { id: string; text: string }[] }) {
  return (
    <div>
      <h4 className="text-body-sm font-medium text-text">{title}</h4>
      {items.length === 0 ? (
        <p className="mt-1 text-body-sm">None written down.</p>
      ) : (
        <ul className="mt-1 list-disc space-y-1 pl-5 text-body-sm marker:text-text-muted">
          {items.map((i) => (
            <li key={i.id}>{i.text}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Milestone({ m }: { m: AgreementMilestone }) {
  return (
    <div className="space-y-4 [overflow-wrap:anywhere]">
      {m.description ? <p className="whitespace-pre-line text-body-sm">{m.description}</p> : null}
      <Items title="Deliverables" items={m.deliverables} />
      <Items title="Acceptance criteria" items={m.acceptance_criteria} />
      <p className="text-body-sm">
        {m.revisions_included === 0
          ? "No revisions are included."
          : `${String(m.revisions_included)} ${m.revisions_included === 1 ? "revision is" : "revisions are"} included.`}{" "}
        Planned for {formatDays(m.duration_days)}
        {m.finish_day === null ? "" : `, finishing on day ${String(m.finish_day)}`}.
      </p>
    </div>
  );
}

export function AgreementDocument({ agreement }: { agreement: Agreement }) {
  const t = agreement.terms;
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title="The project" />
        <div className="space-y-5 p-5">
          <div>
            <h3 className="text-body-sm text-text-muted">Scope of work</h3>
            <p className="mt-0.5 whitespace-pre-line text-body-sm text-text [overflow-wrap:anywhere]">
              {t.scope || "Not written down."}
            </p>
          </div>
          <Facts
            rows={[
              ["Total budget", formatMoney(t.budget_paisa)],
              ["Platform fee", `${bpPercent(t.platform_fee_bp)} of each milestone`],
              ["Start", t.start_date ? formatDate(t.start_date) : "When the team is ready"],
              ["Deadline", formatDays(t.deadline_days)],
              [
                "What the client provides",
                <Written key="p" text={t.client_provides || "Nothing listed."} />,
              ],
            ]}
          />
        </div>
      </Card>
      <Card>
        <CardHeader title="Milestones" description="Work is reviewed against these criteria." />
        <Accordion
          className="px-5"
          items={t.milestones.map((m) => ({
            id: m.id,
            title: (
              <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
                <span className="[overflow-wrap:anywhere]">{m.name}</span>
                <span className="text-body-sm font-normal tabular text-text-muted">
                  {formatMoney(m.gross_paisa)}
                </span>
                {m.change_order ? (
                  <Badge tone="info" icon={false}>
                    Change order
                  </Badge>
                ) : null}
              </span>
            ),
            content: <Milestone m={m} />,
          }))}
        />
      </Card>
      <Card>
        <CardHeader title="Terms" />
        <div className="p-5">
          <Facts
            rows={[
              ["The client reviews work within", formatDays(t.review_days)],
              ["Work is approved automatically after", formatDays(t.auto_approve_days)],
              ["The client funds a ready milestone within", formatDays(t.funding_days)],
              ["Both sides answer questions within", `${String(t.response_hours)} hours`],
              ["Notice a member is asked to give", formatDays(t.notice_days)],
              ["Ownership", IP_LABEL[t.ip_ownership]],
              ["Source code", t.source_code_included ? "Included" : "Not included"],
              ["Portfolio", PORTFOLIO_LABEL[t.portfolio_use]],
              ["Confidentiality", CONFIDENTIALITY_LABEL[t.confidentiality]],
              [
                "Material at the end",
                t.return_or_delete_on_end ? "Returned or deleted" : "May be kept",
              ],
              ...(t.confidentiality_notes
                ? ([
                    ["Confidentiality notes", <Written key="c" text={t.confidentiality_notes} />],
                  ] as [string, ReactNode][])
                : []),
              ...(t.extra_terms
                ? ([["Extra terms", <Written key="e" text={t.extra_terms} />]] as [
                    string,
                    ReactNode,
                  ][])
                : []),
            ]}
          />
        </div>
      </Card>
      <Card>
        <CardHeader
          title="Standard terms"
          description="The same for every project on DevSync. Extra terms can’t override them."
        />
        <div className="space-y-4 p-5">
          {agreement.standard_terms.map((s) => (
            <section key={s.key}>
              <h3 className="text-body-sm font-medium text-text">{s.heading}</h3>
              <p className="mt-0.5 text-body-sm text-text-muted">{s.text}</p>
            </section>
          ))}
          <p className="text-body-sm text-text-muted">
            This agreement goes with version {t.policy_version} of the{" "}
            <Link to="/policies/rights" className="font-medium text-primary hover:underline">
              rights and dispute policy
            </Link>
            .
          </p>
        </div>
      </Card>
    </div>
  );
}
