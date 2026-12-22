/**
 * One table for every admin list (D287, spec §13.3 "data table"): a sticky header, numbers
 * right-aligned and tabular, sortable only where a column says so (the server whitelists the
 * sort), each row a link to its routed detail page. Below `md` the same rows render as a card
 * list (title, status badge, two or three facts, a chevron), as `ClientBidsPage` does.
 */
import { ChevronRight, ArrowDown, ArrowUp } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { cn } from "@/lib/cn";

export interface Column<T> {
  key: string;
  header: string;
  cell: (row: T) => ReactNode;
  /** Right-aligned, tabular figures (money, counts, ages). */
  numeric?: boolean;
  /** Offered as a sort by the server's whitelist. */
  sortable?: boolean;
  /** On the header and every cell of the column, e.g. `hidden lg:table-cell` to drop it at
   * tablet width. */
  className?: string;
}

export interface Sort {
  key: string;
  dir: "asc" | "desc";
}

export function DataTable<T>({
  caption,
  columns,
  rows,
  rowKey,
  rowHref,
  rowLabel,
  card,
  sort,
  onSort,
}: {
  /** Read by screen readers: what the table lists. */
  caption: string;
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  rowHref: (row: T) => string;
  /** The row's accessible name (the link's text on phones, `aria-label` on the row link). */
  rowLabel: (row: T) => string;
  /** The phone card: a title, a badge and two or three facts. */
  card: (row: T) => { title: ReactNode; badge?: ReactNode; facts: ReactNode[] };
  sort?: Sort | null;
  onSort?: (sort: Sort) => void;
}) {
  return (
    <>
      <div className="hidden md:block">
        <table className="w-full text-body-sm">
          <caption className="sr-only">{caption}</caption>
          <thead className="sticky top-0 z-10 bg-surface">
            <tr className="border-b border-border text-left text-text-muted">
              {columns.map((c) => {
                const active = sort?.key === c.key;
                return (
                  <th
                    key={c.key}
                    scope="col"
                    aria-sort={
                      active ? (sort.dir === "asc" ? "ascending" : "descending") : undefined
                    }
                    className={cn(
                      "px-3 py-3 font-medium first:pl-5 last:pr-5",
                      c.numeric && "text-right",
                      c.className,
                    )}
                  >
                    {c.sortable && onSort ? (
                      <button
                        type="button"
                        className="inline-flex min-h-9 items-center gap-1 hover:text-text"
                        onClick={() => {
                          onSort({
                            key: c.key,
                            dir: active && sort.dir === "asc" ? "desc" : "asc",
                          });
                        }}
                      >
                        {c.header}
                        {active ? (
                          sort.dir === "asc" ? (
                            <ArrowUp className="size-3.5" aria-hidden="true" />
                          ) : (
                            <ArrowDown className="size-3.5" aria-hidden="true" />
                          )
                        ) : null}
                      </button>
                    ) : (
                      c.header
                    )}
                  </th>
                );
              })}
              <th scope="col" className="py-3 pr-5">
                <span className="sr-only">Open</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={rowKey(row)}
                className="relative border-b border-border last:border-0 hover:bg-surface-2"
              >
                {columns.map((c) => (
                  <td
                    key={c.key}
                    className={cn(
                      "px-3 py-3 align-middle first:pl-5 last:pr-5",
                      c.numeric && "text-right tabular",
                      c.className,
                    )}
                  >
                    {c.cell(row)}
                  </td>
                ))}
                <td className="py-3 pr-5 text-right">
                  {/* The whole row is the link's target: an overlay keeps one tab stop per row. */}
                  <Link
                    to={rowHref(row)}
                    aria-label={rowLabel(row)}
                    className="inline-flex size-11 items-center justify-center rounded-md text-text-muted after:absolute after:inset-0 hover:text-text lg:size-9"
                  >
                    <ChevronRight className="size-4" aria-hidden="true" />
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="flex flex-col divide-y divide-border md:hidden" aria-label={caption}>
        {rows.map((row) => {
          const c = card(row);
          return (
            <li key={rowKey(row)}>
              <Link
                to={rowHref(row)}
                aria-label={rowLabel(row)}
                className="flex min-h-11 items-center gap-3 px-4 py-3 hover:bg-surface-2"
              >
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="truncate font-medium text-text">{c.title}</span>
                    {c.badge}
                  </span>
                  <span className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-body-sm text-text-muted">
                    {c.facts.map((f, i) => (
                      <span key={i}>{f}</span>
                    ))}
                  </span>
                </span>
                <ChevronRight className="size-4 shrink-0 text-text-muted" aria-hidden="true" />
              </Link>
            </li>
          );
        })}
      </ul>
    </>
  );
}
