/** The lead's task form (spec §13.5 #30; D143, D172): create with every field and the
 * validation messages; "Nobody yet" sends no assignee and an empty deadline sends none; edit
 * sends `If-Match` with the task's version and the milestone only when it changed; the server's
 * field errors land on their fields and anything else shows above the form. */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import type { TaskDetail } from "@/api/types";
import { Button } from "@/components/ui/Button";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { TaskFormDialog } from "./TaskFormDialog";

const API = "https://testserver/api/v1";
const PID = "p";
const MILESTONES = [
  { value: "ms1", label: "Build" },
  { value: "ms2", label: "Launch" },
];
const MEMBERS = [{ value: "dev", label: "Nusrat Jahan" }];

const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });

const refuse = (status: number, code: string, message: string, extra: object = {}) =>
  HttpResponse.json({ error: { code, message, request_id: "r", ...extra } }, { status });

const TASK: TaskDetail = {
  id: "t1", milestone_id: "ms1", title: "Stock list API", status: "TODO",
  description: "Paging.", assignee: { id: "dev", name: "Nusrat Jahan" }, deadline: "2026-12-04",
  estimate_hours: "8.0", difficulty: "MEDIUM", position: "V", progress_pct: 0, blocked_by: 0,
  evidence_count: 0, comment_count: 0, last_activity_at: "2026-11-20T05:00:00Z", version: 4,
  created_by: { id: "lead", name: "Arif Hossain" }, can_edit: true, can_move_to: [],
  dependencies: [], dependents: [], evidence: [],
}; // prettier-ignore

function show(task?: TaskDetail) {
  server.use(csrf());
  renderRoutes(
    [
      {
        path: "/",
        element: (
          <>
            <TaskFormDialog
              projectId={PID}
              milestones={MILESTONES}
              members={MEMBERS}
              task={task}
              trigger={<Button>{task ? "Edit task" : "New task"}</Button>}
            />
            <Toaster />
          </>
        ),
      },
    ],
    "/",
  );
}

/** The milestones arrive (or refetch) after the dialog is open, as on a slow workspace. */
function LateMilestones() {
  const [milestones, setMilestones] = useState(MILESTONES.slice(1));
  return (
    <>
      <Button
        onClick={() => {
          setMilestones(MILESTONES);
        }}
      >
        Load milestones
      </Button>
      <TaskFormDialog
        projectId={PID}
        milestones={milestones}
        members={MEMBERS}
        open
        onOpenChange={() => undefined}
      />
    </>
  );
}

describe("TaskFormDialog", () => {
  it("keeps what was typed when the milestones change under the open form", async () => {
    const user = userEvent.setup();
    server.use(csrf());
    renderRoutes([{ path: "/", element: <LateMilestones /> }], "/");
    const dialog = await screen.findByRole("dialog", { name: "New task" });
    await user.type(within(dialog).getByLabelText(/Title/), "Stock list API");
    await user.type(within(dialog).getByLabelText(/Estimate/), "8");
    // The dialog is modal, so the change comes from outside it, as a query refetch would.
    act(() => {
      screen.getByRole("button", { name: "Load milestones", hidden: true }).click();
    });
    expect(within(dialog).getByLabelText(/Title/)).toHaveValue("Stock list API");
    expect(within(dialog).getByLabelText(/Estimate/)).toHaveValue("8");
  });

  it("checks the fields, then creates the task in To do with nobody assigned", async () => {
    const user = userEvent.setup();
    const sent: { url?: string; body?: unknown } = {};
    server.use(
      http.post(`${API}/milestones/:id/tasks`, async ({ request }) => {
        sent.url = request.url;
        sent.body = await request.json();
        return HttpResponse.json(TASK, { status: 201 });
      }),
    );
    show();
    await user.click(screen.getByRole("button", { name: "New task" }));
    const dialog = await screen.findByRole("dialog", { name: "New task" });
    await user.click(within(dialog).getByRole("button", { name: "Create task" }));
    expect(await within(dialog).findByText("Give the task a title")).toBeInTheDocument();
    expect(
      within(dialog).getByText("Hours with at most one decimal, like 8 or 2.5"),
    ).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText(/Title/), "Stock list API");
    await user.type(within(dialog).getByLabelText(/Estimate/), "0");
    await user.click(within(dialog).getByRole("button", { name: "Create task" }));
    expect(await within(dialog).findByText("More than 0 hours")).toBeInTheDocument();
    await user.clear(within(dialog).getByLabelText(/Estimate/));
    await user.type(within(dialog).getByLabelText(/Estimate/), "2.5");
    await user.click(within(dialog).getByRole("button", { name: "Create task" }));
    await waitFor(() => {
      expect(sent.body).toEqual({
        title: "Stock list API", description: "", assignee_id: null, deadline: null,
        estimate_hours: "2.5", difficulty: "MEDIUM",
      }); // prettier-ignore
    });
    expect(sent.url).toContain("/milestones/ms1/tasks");
    expect(await screen.findByText("Task created")).toBeInTheDocument();
  });

  it("edits with the version, sending the milestone only when it changed", async () => {
    const user = userEvent.setup();
    const sent: { body?: unknown; ifMatch?: string | null }[] = [];
    server.use(
      http.patch(`${API}/tasks/t1`, async ({ request }) => {
        sent.push({ body: await request.json(), ifMatch: request.headers.get("If-Match") });
        return HttpResponse.json(TASK);
      }),
    );
    show(TASK);
    await user.click(screen.getByRole("button", { name: "Edit task" }));
    let dialog = await screen.findByRole("dialog", { name: "Edit task" });
    expect(within(dialog).getByLabelText(/Title/)).toHaveValue("Stock list API");
    expect(within(dialog).getByLabelText(/Estimate/)).toHaveValue("8");
    await user.click(within(dialog).getByRole("button", { name: "Save task" }));
    await waitFor(() => {
      expect(sent).toHaveLength(1);
    });
    expect(sent[0]?.ifMatch).toBe("4");
    expect(sent[0]?.body).not.toHaveProperty("milestone_id");
    expect(await screen.findByText("Task saved")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Edit task" }));
    dialog = await screen.findByRole("dialog", { name: "Edit task" });
    await user.click(within(dialog).getByRole("combobox", { name: /Milestone/ }));
    await user.click(screen.getByRole("option", { name: "Launch" }));
    await user.click(within(dialog).getByRole("combobox", { name: /Assignee/ }));
    await user.click(screen.getByRole("option", { name: "Nobody yet" }));
    await user.click(within(dialog).getByRole("button", { name: "Save task" }));
    await waitFor(() => {
      expect(sent).toHaveLength(2);
    });
    expect(sent[1]?.body).toMatchObject({ milestone_id: "ms2", assignee_id: null });
  });

  it("puts the server's field error on its field and anything else above the form", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      http.patch(`${API}/tasks/t1`, () => {
        calls += 1;
        return calls === 1
          ? refuse(422, "VALIDATION_ERROR", "Check the form.", {
              fields: { deadline: "Not before the project starts." },
            })
          : refuse(409, "VERSION_CONFLICT", "Someone changed this task. Reload and try again.");
      }),
    );
    show(TASK);
    await user.click(screen.getByRole("button", { name: "Edit task" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit task" });
    await user.click(within(dialog).getByRole("button", { name: "Save task" }));
    expect(await within(dialog).findByText("Not before the project starts.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Save task" }));
    expect(await within(dialog).findByRole("alert")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });
});
