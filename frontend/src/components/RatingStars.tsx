/**
 * A 1–5 star rating as a radio group (spec §13.3 rating stars; D185): native radio inputs, so
 * arrow keys move between stars and Space/Enter choose; each star is a 44 px target with its
 * words ("4 stars") for screen readers. Read-only mode shows the stars with a text alternative.
 */
import { Star } from "lucide-react";
import { useId } from "react";
import { cn } from "@/lib/cn";

const STARS = [1, 2, 3, 4, 5] as const;

export function starWords(n: number): string {
  return n === 1 ? "1 star" : `${String(n)} stars`;
}

export function RatingStars({
  value,
  onChange,
  legend = "Rating",
  error,
  readOnly = false,
}: {
  value: number | null;
  onChange?: (value: number) => void;
  legend?: string;
  error?: string | undefined;
  readOnly?: boolean;
}) {
  const name = useId();
  if (readOnly) {
    return (
      <span
        className="inline-flex items-center gap-0.5"
        role="img"
        aria-label={value ? starWords(value) : "Not rated"}
      >
        {STARS.map((n) => (
          <Star
            key={n}
            aria-hidden="true"
            className={cn(
              "size-4",
              value && n <= value ? "fill-warning text-warning" : "text-text-subtle",
            )}
          />
        ))}
      </span>
    );
  }
  return (
    <fieldset aria-invalid={error ? true : undefined}>
      <legend className="mb-1 text-body-sm font-medium text-text">{legend}</legend>
      <div className="flex items-center">
        {STARS.map((n) => {
          const id = `${name}-${String(n)}`;
          const lit = value !== null && n <= value;
          return (
            <label
              key={n}
              htmlFor={id}
              className="group relative inline-flex size-11 cursor-pointer items-center justify-center rounded-md has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary"
            >
              <input
                id={id}
                type="radio"
                name={name}
                value={n}
                checked={value === n}
                onChange={() => onChange?.(n)}
                className="sr-only"
              />
              <span className="sr-only">{starWords(n)}</span>
              <Star
                aria-hidden="true"
                className={cn(
                  "size-7 transition-colors duration-fast",
                  lit ? "fill-warning text-warning" : "text-text-subtle group-hover:text-warning",
                )}
              />
            </label>
          );
        })}
        <span className="ml-2 text-body-sm text-text-muted" aria-hidden="true">
          {value ? starWords(value) : "Choose a rating"}
        </span>
      </div>
      {error ? (
        <p role="alert" className="mt-1 text-caption font-medium text-danger">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
