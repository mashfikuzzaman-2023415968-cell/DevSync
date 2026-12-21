/** Unanswered questions at the top of the Overview, the most urgent first (§25.5.5). It shows
 * nothing while there are none; a failed load says so, because a deadline may be hidden. */
import { Link } from "react-router";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Display";
import { Alert } from "@/components/ui/Feedback";
import { QuestionState } from "./DiscussionTab";
import { useOpenQuestions } from "./discussionApi";

export function OpenQuestions({ projectId }: { projectId: string }) {
  const q = useOpenQuestions(projectId);
  if (q.isError) {
    return (
      <Alert tone="warning" title="Open questions didn’t load">
        <Button variant="outline" size="sm" onClick={() => void q.refetch()}>
          Try again
        </Button>
      </Alert>
    );
  }
  if (!q.data || q.data.length === 0) return null;
  return (
    <Card>
      <CardHeader title="Open questions" />
      <ul className="divide-y divide-border px-5 pb-2">
        {q.data.map((t) => (
          <li key={t.id} className="py-3 [overflow-wrap:anywhere]">
            <Link
              to={`/w/${projectId}/discussion?thread=${t.id}`}
              className="inline-flex min-h-11 items-center text-body-sm font-medium text-primary hover:underline sm:min-h-0"
            >
              {t.title}
            </Link>
            <QuestionState thread={t} />
          </li>
        ))}
      </ul>
    </Card>
  );
}
