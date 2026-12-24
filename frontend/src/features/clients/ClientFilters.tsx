/** The client part of the search filters (§25.3.7, D378). Saved defaults fill the URL once per
 * visit when it has no client filter, so clearing them stays cleared and a shared link wins. */
import { useEffect, useRef } from "react";
import { ApiError } from "@/api/client";
import type { SearchPreferencesInput } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Checkbox } from "@/components/ui/Choice";
import { Field, FormField } from "@/components/ui/Field";
import { Select } from "@/components/ui/Select";
import { toast } from "@/components/ui/toast-store";
import type { SearchFilters } from "@/features/marketplace/api";
import { CLIENT_KEYS, preferenceParams, type ParsedFilters } from "@/features/marketplace/filters";
import { useSavePreferences, useSearchPreferences } from "./api";

const ANY = "any";
const RATINGS = [2, 2.5, 3, 3.5, 4, 4.5, 5];

export function ClientFilters({
  params,
  filters,
  errors,
  patch,
}: {
  params: URLSearchParams;
  filters: SearchFilters;
  errors: ParsedFilters["errors"];
  patch: (next: Record<string, string | undefined>) => void;
}) {
  const saved = useSearchPreferences();
  const save = useSavePreferences();
  const applied = useRef(false);
  useEffect(() => {
    if (applied.current || !saved.data) return;
    applied.current = true;
    const defaults = preferenceParams(saved.data);
    if (Object.keys(defaults).length && !CLIENT_KEYS.some((k) => params.has(k))) patch(defaults);
  }, [saved.data, params, patch]);

  const now: SearchPreferencesInput = {
    client_min_rating: filters.client_min_rating ?? null,
    client_min_projects: filters.client_min_projects ?? null,
    client_no_open_disputes: filters.client_no_open_disputes ?? false,
    include_new_clients: filters.include_new_clients ?? true,
  };
  const changed =
    saved.data !== undefined &&
    JSON.stringify(preferenceParams(now)) !== JSON.stringify(preferenceParams(saved.data));
  const rating = filters.client_min_rating;
  const ratings = rating && !RATINGS.includes(rating) ? [rating, ...RATINGS] : RATINGS;

  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1.5 text-body-sm font-medium text-text">Client</legend>
      <FormField label="Lowest rating">
        {(a11y) => (
          <Select
            {...a11y}
            value={rating ? String(rating) : ANY}
            onChange={(v) => {
              patch({ client_min_rating: v === ANY ? undefined : v });
            }}
            options={[
              { value: ANY, label: "Any rating" },
              ...ratings.map((n) => ({ value: String(n), label: `${n.toFixed(1)} stars or more` })),
            ]}
          />
        )}
      </FormField>
      <Field
        label="Completed projects, at least"
        type="number"
        inputMode="numeric"
        min={0}
        max={50}
        value={params.get("client_min_projects") ?? ""}
        error={errors.client_min_projects}
        onChange={(e) => {
          patch({ client_min_projects: e.target.value || undefined });
        }}
      />
      <div>
        <Checkbox
          label="No unresolved payment disputes"
          checked={now.client_no_open_disputes}
          onCheckedChange={(v) => {
            patch({ client_no_open_disputes: v === true ? "true" : undefined });
          }}
        />
        <Checkbox
          label="Include new clients"
          description="They have no completed project yet, so no rating."
          checked={now.include_new_clients}
          onCheckedChange={(v) => {
            patch({ include_new_clients: v === true ? undefined : "false" });
          }}
        />
      </div>
      {changed && !errors.client_min_projects ? (
        <Button
          variant="outline"
          size="sm"
          loading={save.isPending}
          onClick={() => {
            save.mutate(now, {
              onSuccess: () => {
                toast({
                  tone: "success",
                  title: "Client filters saved",
                  description: "They’re filled in when you open this page. Clients aren’t told.",
                });
              },
              onError: (e) => {
                toast({
                  tone: "danger",
                  title: "Could not save the filters",
                  description: e instanceof ApiError ? e.message : "Please try again.",
                });
              },
            });
          }}
        >
          Save as my defaults
        </Button>
      ) : null}
    </fieldset>
  );
}
