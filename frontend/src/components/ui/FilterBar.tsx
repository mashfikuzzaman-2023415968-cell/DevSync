/**
 * The admin lists' filters (D287): a search box and at most four choices, all kept in the URL
 * (`?status=OPEN&q=…`) so a filtered view can be shared and survives a reload, a "Clear filters"
 * button, and plain date fields (the server turns them into Asia/Dhaka day bounds,
 * `utc_bound()`). Changing a filter starts again from the first page.
 */
import { Search, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { Button } from "./Button";
import { Field, Input } from "./Field";
import { Select, type Option } from "./Select";

export interface FilterDef {
  param: string;
  label: string;
  /** The first option is "All" (no parameter). */
  options: readonly Option[];
}

const ALL = "__all";

export function FilterBar({
  search,
  filters = [],
  dates = false,
}: {
  search?: { param?: string; label: string };
  filters?: FilterDef[];
  dates?: boolean;
}) {
  const [params, setParams] = useSearchParams();
  const searchParam = search?.param ?? "q";
  const [text, setText] = useState(params.get(searchParam) ?? "");
  useEffect(() => {
    setText(params.get(searchParam) ?? "");
  }, [params, searchParam]);
  const set = (name: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    next.delete("cursor");
    setParams(next, { replace: true });
  };
  const names = [
    ...(search ? [searchParam] : []),
    ...filters.map((f) => f.param),
    ...(dates ? ["from", "to"] : []),
  ];
  const any = names.some((n) => params.get(n));
  return (
    <div role="search" className="mb-4 flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end">
      {search ? (
        <form
          className="relative sm:w-64"
          onSubmit={(e) => {
            e.preventDefault();
            set(searchParam, text.trim() || null);
          }}
        >
          <Search
            className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-text-muted"
            aria-hidden="true"
          />
          <Input
            type="search"
            aria-label={search.label}
            placeholder={search.label}
            enterKeyHint="search"
            maxLength={100}
            value={text}
            className="pl-9"
            onChange={(e) => {
              setText(e.target.value);
            }}
            onBlur={() => {
              if ((params.get(searchParam) ?? "") !== text.trim()) {
                set(searchParam, text.trim() || null);
              }
            }}
          />
        </form>
      ) : null}
      {filters.slice(0, 4).map((f) => (
        <span key={f.param} className="sm:w-48">
          <Select
            aria-label={f.label}
            value={params.get(f.param) ?? ALL}
            onChange={(v) => {
              set(f.param, v === ALL ? null : v);
            }}
            options={[{ value: ALL, label: `All: ${f.label.toLowerCase()}` }, ...f.options]}
          />
        </span>
      ))}
      {dates ? (
        <>
          <span className="sm:w-44">
            <Field
              label="From"
              type="date"
              value={params.get("from") ?? ""}
              onChange={(e) => {
                set("from", e.target.value || null);
              }}
            />
          </span>
          <span className="sm:w-44">
            <Field
              label="To"
              type="date"
              value={params.get("to") ?? ""}
              onChange={(e) => {
                set("to", e.target.value || null);
              }}
            />
          </span>
        </>
      ) : null}
      {any ? (
        <Button
          variant="ghost"
          onClick={() => {
            const next = new URLSearchParams(params);
            for (const n of [...names, "cursor"]) next.delete(n);
            setParams(next, { replace: true });
          }}
        >
          <X className="size-4" aria-hidden="true" />
          Clear filters
        </Button>
      ) : null}
    </div>
  );
}

/** The filters as the API wants them: only the ones that are set. */
export function filterQuery(params: URLSearchParams, names: string[]): string {
  const q = new URLSearchParams();
  for (const n of names) {
    const v = params.get(n);
    if (v) q.set(n, v);
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}
