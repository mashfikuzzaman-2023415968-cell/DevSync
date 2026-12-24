/** The sections of a policy (§25.4.1). Everything is plain text, so nothing is parsed or
 * injected; a wide table scrolls inside its own frame. */
import { FileText } from "lucide-react";
import type { PolicyBlock, PolicySection } from "./api";

function Block({ block }: { block: PolicyBlock }) {
  switch (block.type) {
    case "p":
      return <p>{block.text}</p>;
    case "note":
      return (
        <p className="rounded-md border border-border bg-surface-2 px-4 py-3 text-body-sm text-text">
          {block.text}
        </p>
      );
    case "ul":
      return (
        <ul className="list-disc space-y-1.5 pl-6 marker:text-text-muted">
          {block.items.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ul>
      );
    case "ol":
      return (
        <ol className="list-decimal space-y-1.5 pl-6 marker:text-text-muted">
          {block.items.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ol>
      );
    case "table":
      return (
        <div
          className="overflow-x-auto rounded-md border border-border"
          role="region"
          aria-label="Table"
          // Keyboard users scroll a wide table by focusing it.
          // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
        >
          <table className="w-full min-w-md border-collapse text-left text-body-sm">
            <thead className="bg-surface-2 text-text">
              <tr>
                {block.head.map((cell, i) => (
                  <th key={i} scope="col" className="px-4 py-2.5 font-semibold">
                    {cell}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {block.rows.map((row, r) => (
                <tr key={r}>
                  {row.map((cell, c) => (
                    <td key={c} className="px-4 py-2.5 align-top">
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

/** "5" is a part; "5.3" a section inside it; a word ("final") shows without a number. */
export const isPart = (id: string) => !id.includes(".");
export const sectionTitle = (s: Pick<PolicySection, "id" | "heading">) =>
  /^[1-9]/.test(s.id) ? `${s.id} ${s.heading}` : s.heading;

export function PolicyDocument({
  sections,
  anchor = "section",
}: {
  sections: PolicySection[];
  /** Prefix of the headings' ids, so a sheet over the page doesn't repeat them. */
  anchor?: string;
}) {
  return (
    <div className="space-y-8 text-body text-text-muted [overflow-wrap:anywhere]">
      {sections.map((s) => {
        const Heading = isPart(s.id) ? "h2" : "h3";
        return (
          <section key={s.id} aria-labelledby={`${anchor}-${s.id}`} className="space-y-3">
            <Heading
              id={`${anchor}-${s.id}`}
              className={
                isPart(s.id)
                  ? "scroll-mt-20 text-h4 font-semibold text-text"
                  : "scroll-mt-20 text-body font-semibold text-text"
              }
            >
              {sectionTitle(s)}
            </Heading>
            {s.blocks.map((block, i) => (
              <Block key={i} block={block} />
            ))}
          </section>
        );
      })}
    </div>
  );
}

export function PendingReview({ reviewed }: { reviewed: boolean }) {
  if (reviewed) return null;
  return (
    <p className="flex items-start gap-3 rounded-md border border-border bg-warning-bg px-4 py-3 text-body-sm text-text">
      <FileText className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
      Proposed policy: pending review by a qualified lawyer in Bangladesh.
    </p>
  );
}
