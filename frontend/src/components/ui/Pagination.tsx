/**
 * Cursor pages for the admin lists (D287): "Newer" / "Older" (25 a page) with the result count,
 * never an endless table. The cursors walked so far are kept in component state; the page
 * starts again when its filters change (`resetKey`).
 */
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "./Button";

export interface Pager {
  cursor: string | null;
  page: number;
  next: (cursor: string) => void;
  back: () => void;
}

export function usePager(resetKey: string): Pager {
  const [stack, setStack] = useState<string[]>([]);
  useEffect(() => {
    setStack([]);
  }, [resetKey]);
  return {
    cursor: stack.at(-1) ?? null,
    page: stack.length + 1,
    next: (cursor) => {
      setStack((s) => [...s, cursor]);
    },
    back: () => {
      setStack((s) => s.slice(0, -1));
    },
  };
}

export function Pagination({
  pager,
  nextCursor,
  total,
  noun,
  backLabel = "Newer",
  nextLabel = "Older",
}: {
  pager: Pager;
  nextCursor: string | null;
  total?: number;
  /** "dispute" → "12 disputes". */
  noun: string;
  backLabel?: string;
  nextLabel?: string;
}) {
  const hasBack = pager.page > 1;
  if (!hasBack && !nextCursor && total === undefined) return null;
  return (
    <nav
      aria-label="Pages"
      className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-5 py-3"
    >
      <p className="text-body-sm text-text-muted tabular" aria-live="polite">
        {total !== undefined ? `${String(total)} ${total === 1 ? noun : `${noun}s`}` : null}
        {hasBack || nextCursor
          ? `${total !== undefined ? ", " : ""}page ${String(pager.page)}`
          : null}
      </p>
      <div className="flex gap-2">
        <Button variant="outline" disabled={!hasBack} onClick={pager.back}>
          <ChevronLeft className="size-4" aria-hidden="true" />
          {backLabel}
        </Button>
        <Button
          variant="outline"
          disabled={!nextCursor}
          onClick={() => {
            if (nextCursor) pager.next(nextCursor);
          }}
        >
          {nextLabel}
          <ChevronRight className="size-4" aria-hidden="true" />
        </Button>
      </div>
    </nav>
  );
}
