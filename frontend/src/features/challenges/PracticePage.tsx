/** `/dev/challenges/code/:challengeId`: practise one coding challenge (§13.5 screen 14; D312).
 * Runs are never scored and nothing is recorded on the profile. */
import { useParams } from "react-router";
import { api, ApiError } from "@/api/client";
import type { CodingQueued } from "@/api/types";
import { Breadcrumbs, Card, Skeleton } from "@/components/ui/Display";
import { ErrorState, PageHeader } from "@/components/ui/Feedback";
import { usePracticeChallenge } from "./api";
import { languageName } from "./labels";
import { Workbench } from "./Workbench";

const crumbs = (title: string) => (
  <Breadcrumbs items={[{ label: "Practice tests", to: "/dev/challenges" }, { label: title }]} />
);

export default function PracticePage() {
  const { challengeId = "" } = useParams();
  const q = usePracticeChallenge(challengeId);
  if (q.isPending)
    return (
      <>
        <PageHeader title="Coding practice" breadcrumbs={crumbs("Coding practice")} />
        <div className="grid gap-6 lg:grid-cols-[2fr_3fr]" aria-hidden="true">
          <Skeleton className="h-96 rounded-lg" />
          <Skeleton className="h-96 rounded-lg" />
        </div>
      </>
    );
  if (q.isError) {
    const gone = q.error instanceof ApiError && q.error.status === 404;
    return (
      <>
        <PageHeader title="Coding practice" breadcrumbs={crumbs("Coding practice")} />
        <Card>
          <ErrorState
            title={gone ? "This challenge isn’t available" : "The challenge didn’t load"}
            {...(gone
              ? { description: "It may have been turned off. Choose another one from the list." }
              : { onRetry: () => void q.refetch() })}
            requestId={q.error instanceof ApiError ? q.error.requestId : null}
          />
        </Card>
      </>
    );
  }
  const c = q.data;
  return (
    <div className="flex flex-col lg:h-[calc(100dvh-8rem)] lg:min-h-[40rem]">
      <PageHeader
        title={c.title}
        description={`Practice for ${c.skill}, ${languageName(c.language_id)}. Runs aren’t scored.`}
        breadcrumbs={crumbs(c.title)}
      />
      <Workbench
        task={{
          title: c.title,
          languageId: c.language_id,
          statement: c.statement_md,
          starter: c.starter_code,
          timeMs: c.time_limit_ms,
          memoryKb: c.memory_limit_kb,
          samples: c.samples,
        }}
        start={({ source, stdin }) =>
          api<CodingQueued>(`/coding-challenges/${c.id}/runs`, {
            method: "POST",
            body: stdin === null ? { source } : { source, stdin },
          })
        }
      />
    </div>
  );
}
