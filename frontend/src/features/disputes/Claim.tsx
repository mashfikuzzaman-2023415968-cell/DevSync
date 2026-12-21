import type { CaseProcess } from "@/api/types";
import { formatDate } from "@/lib/format";
import { wishLabel } from "./labels";

/** The case as the opener described it, with what happened when. */
export function Claim({
  claim,
  asked,
  process,
}: {
  claim: string | null;
  asked: string | null;
  process: {
    events: CaseProcess["events"];
    requested_text: string | null;
    file_ids: string[] | null;
  } | null;
}) {
  return (
    <>
      <h2 className="text-body font-semibold text-text">The claim</h2>
      <p className="mt-2 whitespace-pre-line text-body text-text [overflow-wrap:anywhere]">
        {claim}
      </p>
      {process?.events.length ? (
        <ol className="mt-4 grid gap-y-2 text-body-sm">
          {process.events.map((e, i) => (
            <li key={i} className="grid gap-x-4 sm:grid-cols-[7rem_minmax(0,1fr)]">
              <span className="tabular text-text-muted">{formatDate(e.date)}</span>
              <span className="text-text [overflow-wrap:anywhere]">{e.text}</span>
            </li>
          ))}
        </ol>
      ) : null}
      <p className="mt-3 text-body-sm text-text-muted">
        Asked for: {wishLabel(asked ?? "")}
        {process?.requested_text ? `. ${process.requested_text}` : ""}
      </p>
      {process?.file_ids?.length ? (
        <p className="mt-1 text-caption text-text-muted">
          {process.file_ids.length} {process.file_ids.length === 1 ? "file" : "files"} attached
        </p>
      ) : null}
    </>
  );
}
