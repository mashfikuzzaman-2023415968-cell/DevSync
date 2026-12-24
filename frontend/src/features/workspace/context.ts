/** What every workspace tab knows about the caller (D142), read from the layout's outlet. */
import { useOutletContext } from "react-router";
import type { TeamView } from "@/api/types";

export interface WorkspaceTab {
  path: string;
  label: string;
  /** Filled by a later phase: shown, not linked, saying which. */
  later?: string;
  /** Shown only in these project states (Phase 11: reviews from the window on, D249). */
  when?: readonly string[];
  /** Shown when the project has disputes, or in these states (D300). */
  whenDisputes?: readonly string[];
}

/** §13.4's order (D160). */
export const WORKSPACE_TABS: WorkspaceTab[] = [
  { path: "overview", label: "Overview" },
  { path: "tasks", label: "Tasks" },
  { path: "timeline", label: "Timeline" },
  { path: "milestones", label: "Milestones" },
  { path: "team", label: "Team" },
  // §25.5: readable from the team stage on, so members accept it before the start.
  { path: "agreement", label: "Agreement" },
  { path: "plan-changes", label: "Plan changes" },
  { path: "check-ins", label: "Check-ins" },
  { path: "files", label: "Files" },
  { path: "discussion", label: "Discussion" },
  { path: "payments", label: "Payments" },
  { path: "evidence", label: "Evidence" },
  { path: "risks", label: "Risks" },
  { path: "reviews", label: "Reviews", when: ["REVIEW_WINDOW", "COMPLETED"] },
  { path: "post-mortem", label: "Post-mortem", when: ["COMPLETED"] },
  // §13.4 "+ Disputes when any"; also while the work is on (D300), and after the project ends:
  // some disputes stay open to it for 180 days (§25.6.1).
  {
    path: "disputes",
    label: "Disputes",
    whenDisputes: ["IN_PROGRESS", "ON_HOLD", "REVIEW_WINDOW", "COMPLETED", "CANCELLED"],
  },
];

/** The tabs this project shows in its current state. */
export function visibleTabs(
  projectStatus: string,
  counts: { disputes?: number } = {},
): WorkspaceTab[] {
  return WORKSPACE_TABS.filter((t) => {
    if (t.whenDisputes) return (counts.disputes ?? 0) > 0 || t.whenDisputes.includes(projectStatus);
    return !t.when || t.when.includes(projectStatus);
  });
}

export interface WorkspaceContext {
  team: TeamView;
  projectId: string;
  /** The project's client: reads everything, comments, posts and uploads only (§1.6). */
  isClient: boolean;
  /** The caller's user id when they are a member (the lead included). */
  myUserId: string | null;
  isLead: boolean;
  /** Past TEAM_PENDING: the work tabs are open. */
  started: boolean;
}

export function workspaceContext(team: TeamView): WorkspaceContext {
  const member = team.view === "member" ? team : null;
  const me = member?.members.find((m) => m.id === member.my_member_id);
  return {
    team,
    projectId: team.project_id,
    isClient: team.view === "client",
    myUserId: me?.developer_id ?? null,
    isLead: Boolean(me?.is_lead && me.status === "ACTIVE"),
    started: team.project_status !== "TEAM_PENDING",
  };
}

export function useWorkspace(): WorkspaceContext {
  return useOutletContext<WorkspaceContext>();
}

/** The workspace header's one line: where the project is now. Unknown states read as started,
 * so a later phase's state never shows "waiting to start" on a running project. */
export function statusLine(projectStatus: string): string {
  switch (projectStatus) {
    case "TEAM_PENDING":
      return "Waiting to start: the other tabs open when it does.";
    case "REVIEW_WINDOW":
      return "Every milestone is paid. Reviews are open until the window closes.";
    case "COMPLETED":
      return "Completed.";
    // Phase 12 (D266, D276; D264 item 5): each state is worded.
    case "ON_HOLD":
      return "Paused while an admin decides a dispute about a member who left. The workspace is read-only.";
    case "CANCELLED":
      return "Cancelled.";
    default:
      return "In progress.";
  }
}
