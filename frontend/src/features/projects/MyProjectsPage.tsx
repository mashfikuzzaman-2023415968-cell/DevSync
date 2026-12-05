/**
 * The client's projects (spec §13.5 client "My projects"). A list with status, budget, team
 * size and deadline; each row links to its plan. Draft and bidding projects can be cancelled,
 * which asks for a short reason.
 */
import { CirclePlus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import type { ProjectListItem } from "@/api/types";
import { ApiError } from "@/api/client";
import { NodeArt } from "@/components/brand/NodeArt";
import { Button } from "@/components/ui/Button";
import { Badge, Card, Skeleton } from "@/components/ui/Display";
import { Dialog } from "@/components/ui/Overlay";
import { EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { Field, FormField, Textarea } from "@/components/ui/Field";
import { toast } from "@/components/ui/toast-store";
import { formatDate, formatDays, formatMoney } from "@/lib/format";
import { useCancelProject, useMyProjects } from "./api";
import { ClientProjectPulse } from "./ProjectPulse";
import { PROJECT_STATUS_TONE, projectStatusLabel } from "./status";

const CANCELLABLE = new Set(["DRAFT", "BIDDING", "FORMING", "TEAM_PENDING", "IN_PROGRESS"]);

export default function MyProjectsPage() {
  const projects = useMyProjects();
  const rows = projects.data?.pages.flatMap((page) => page.items) ?? [];

  const action = (
    <Button asChild>
      <Link to="/client/projects/new">
        <CirclePlus aria-hidden="true" />
        Create project
      </Link>
    </Button>
  );

  return (
    <>
      <PageHeader
        title="My projects"
        description="Everything you've planned, open for bids or in progress."
        action={action}
      />

      {projects.isLoading ? (
        <Card>
          <Skeleton className="h-40 w-full" />
        </Card>
      ) : projects.isError ? (
        <Card>
          <ErrorState
            requestId={projects.error instanceof ApiError ? projects.error.requestId : null}
            onRetry={() => void projects.refetch()}
          />
        </Card>
      ) : rows.length === 0 ? (
        <Card>
          <EmptyState
            art={<NodeArt />}
            title="No projects yet"
            description="Describe the work, split it into milestones and DevSync shows the critical path before anyone bids."
            action={action}
          />
        </Card>
      ) : (
        <>
          <Card className="overflow-hidden p-0">
            <ul className="divide-y divide-border">
              {rows.map((p) => (
                <ProjectRow key={p.id} project={p} />
              ))}
            </ul>
          </Card>
          {projects.hasNextPage ? (
            <div className="mt-6 flex justify-center">
              <Button
                variant="outline"
                loading={projects.isFetchingNextPage}
                onClick={() => void projects.fetchNextPage()}
              >
                Load more
              </Button>
            </div>
          ) : null}
        </>
      )}
    </>
  );
}

function ProjectRow({ project: p }: { project: ProjectListItem }) {
  return (
    <li className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <Link
            to={
              p.status === "DRAFT"
                ? `/client/projects/new?draft=${p.id}`
                : `/client/projects/${p.id}/plan`
            }
            className="truncate font-medium text-text hover:text-primary hover:underline"
          >
            {p.title}
          </Link>
          <Badge tone={PROJECT_STATUS_TONE[p.status] ?? "neutral"}>
            {projectStatusLabel(p.status)}
          </Badge>
        </div>
        <p className="mt-1 text-body-sm text-text-muted">
          Budget {formatMoney(p.budget_paisa)}, team of {p.team_size}, {formatDays(p.deadline_days)}{" "}
          to deliver
          {p.bidding_deadline ? `, bids close ${formatDate(p.bidding_deadline)}` : ""}
        </p>
        {p.status === "IN_PROGRESS" ? (
          <div className="mt-2">
            <ClientProjectPulse projectId={p.id} />
          </div>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {p.status === "DRAFT" ? (
          <Button asChild size="sm">
            <Link to={`/client/projects/new?draft=${p.id}`}>Continue editing</Link>
          </Button>
        ) : (
          <Button asChild variant="outline" size="sm">
            <Link to={`/client/projects/${p.id}/plan`}>View plan</Link>
          </Button>
        )}
        {CANCELLABLE.has(p.status) && (
          <CancelDialog id={p.id} title={p.title} working={p.status === "IN_PROGRESS"} />
        )}
      </div>
    </li>
  );
}

/** Cancel before the work starts (free, §8), or while it is on (D276): un-started funded
 * milestones are refunded, each active one goes to an admin, and the reason (20+ characters,
 * like the server) is what the team and the admin read. A refusal says what to finish first. */
function CancelDialog({ id, title, working }: { id: string; title: string; working: boolean }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [typed, setTyped] = useState("");
  const cancel = useCancelProject(id);
  // Spec §17 Phase 4: confirm by typing the project title (a serious, visible action).
  const ready = reason.trim().length >= (working ? 20 : 3) && typed.trim() === title.trim();

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) {
          setReason("");
          setTyped("");
        }
      }}
      trigger={
        <Button variant="ghost" size="sm">
          Cancel
        </Button>
      }
      title="Cancel this project?"
      description={
        working
          ? `The work on “${title}” stops. Milestones you funded that haven’t started are refunded (the fee isn’t). Work in progress goes to an admin, who decides what it’s worth; that money is on hold until then.`
          : `“${title}” will be withdrawn. Tell bidders why.`
      }
      footer={
        <>
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Keep it
          </Button>
          <Button
            variant="destructive"
            loading={cancel.isPending}
            disabled={!ready}
            onClick={() => {
              cancel.mutate(
                { reason: reason.trim() },
                {
                  onSuccess: () => {
                    toast({ tone: "success", title: "Project cancelled" });
                    setOpen(false);
                  },
                  onError: (e) => {
                    toast({
                      tone: "danger",
                      title: "Could not cancel",
                      description: e instanceof ApiError ? e.message : "Please try again.",
                    });
                  },
                },
              );
            }}
          >
            Cancel project
          </Button>
        </>
      }
    >
      <FormField
        label="Reason"
        hint={
          working
            ? "At least 20 characters. Your team and the admin read it."
            : "Shared with anyone who bid."
        }
      >
        {(a11y) => (
          <Textarea
            {...a11y}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
            }}
            rows={3}
            maxLength={500}
            placeholder="e.g. Requirements changed and we're re-scoping."
          />
        )}
      </FormField>
      <div className="mt-4">
        <Field
          label={`Type “${title}” to confirm`}
          autoComplete="off"
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value);
          }}
        />
      </div>
    </Dialog>
  );
}
