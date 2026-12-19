/** Coding challenges on `/dev/challenges` (§13.5 screen 14; D312): the practice ones, open to
 * every developer as often as they like. */
import { Code2 } from "lucide-react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import type { PracticeItem } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Card, Skeleton } from "@/components/ui/Display";
import { EmptyState, ErrorState } from "@/components/ui/Feedback";
import { useCodingOverview } from "./api";
import { languageName } from "./labels";

function Practice({ items }: { items: PracticeItem[] }) {
  return (
    <Card>
      {items.length ? (
        <ul className="divide-y divide-border px-5">
          {items.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 py-4">
              <div className="min-w-0">
                <h3 className="text-body font-medium text-text">{c.title}</h3>
                <p className="text-body-sm text-text-muted">
                  {c.skill}, {languageName(c.language_id)}
                </p>
              </div>
              <Button asChild variant="outline">
                <Link to={`/dev/challenges/code/${c.id}`} aria-label={`Practise ${c.title}`}>
                  Practise
                </Link>
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState
          icon={<Code2 />}
          title="No coding challenges yet"
          description="Practice challenges appear here once an admin adds them."
        />
      )}
    </Card>
  );
}

export function CodingSection() {
  const q = useCodingOverview();
  return (
    <section aria-labelledby="coding-title" className="mt-10">
      <h2 id="coding-title" className="text-h3 font-semibold text-text">
        Coding challenges
      </h2>
      <p className="mb-4 mt-1 max-w-prose text-body-sm text-text-muted">
        Write code in the browser and run it against sample tests. Practice runs are never scored.
      </p>
      {q.isPending ? (
        <Skeleton className="h-40 rounded-lg" />
      ) : q.isError ? (
        <Card>
          <ErrorState
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
            onRetry={() => void q.refetch()}
          />
        </Card>
      ) : (
        <Practice items={q.data.practice} />
      )}
    </section>
  );
}
