/** Task drawer (spec §13.5 #30; D143, D148, D172): loading and the two error states (a task
 * that is gone, one that didn't load); the details with where the task may move next and why
 * not; dependencies (locked until done, removing one, adding a same-milestone one, the tasks that
 * wait for this one); evidence (links shown as plain https links that open in a new tab and are
 * never fetched, file names, notes, who added them); adding evidence with the server's field
 * error and its general refusal; the lead's Edit and Delete (with the confirm), and none of the
 * lead's tools for a reader. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import type { TaskCard, TaskDetail } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { TaskDrawer } from "./TaskDrawer";

const API = "https://testserver/api/v1";
const PID = "p";

const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });

const ME = {
  id: "lead", email: "a@x.test", display_name: "Arif Hossain", role: "DEVELOPER",
  status: "ACTIVE", phone_verified: true, email_verified: true,
}; // prettier-ignore

const detail = (over: Partial<TaskDetail> = {}): TaskDetail => ({
  id: "t1", milestone_id: "ms1", title: "Stock list API", status: "IN_PROGRESS",
  description: "Paging and filters.", assignee: { id: "dev", name: "Nusrat Jahan" },
  deadline: null, estimate_hours: "8.0", difficulty: "MEDIUM", position: "V", progress_pct: 50,
  blocked_by: 0, evidence_count: 0, comment_count: 0, last_activity_at: "2026-11-20T05:00:00Z",
  version: 2, created_by: { id: "lead", name: "Arif Hossain" }, can_edit: false,
  can_move_to: [], dependencies: [], dependents: [], evidence: [], ...over,
}); // prettier-ignore

const card = (id: string, over: Partial<TaskCard> = {}): TaskCard => ({
  id, milestone_id: "ms1", title: `Task ${id}`, status: "TODO", assignee: null, deadline: null,
  estimate_hours: "4.0", difficulty: "EASY", position: "V", progress_pct: 0, blocked_by: 0,
  evidence_count: 0, comment_count: 0, last_activity_at: "2026-11-20T05:00:00Z", version: 1,
  ...over,
}); // prettier-ignore

type Evidence = TaskDetail["evidence"][number];

const evidence = (over: Partial<Evidence> = {}): Evidence => ({
  id: "e1", kind: "LINK", url: "https://example.com/pr/1", file_id: null, file_name: null,
  note: null, added_by: { id: "dev", name: "Nusrat Jahan" }, created_at: "2026-11-21T05:00:00Z",
  ...over,
}); // prettier-ignore

const refuse = (status: number, code: string, message: string, extra: object = {}) =>
  HttpResponse.json({ error: { code, message, request_id: "r", ...extra } }, { status });

/** A refusal the task read answers with, instead of the task. */
interface Refusal {
  status: number;
  code: string;
}

function open(
  task: TaskDetail | Refusal,
  opts: { candidates?: TaskCard[]; me?: string; files?: object[] } = {},
) {
  const onMove = vi.fn();
  const onClose = vi.fn();
  server.use(
    csrf(),
    http.get(`${API}/tasks/t1`, () =>
      "code" in task ? refuse(task.status, task.code, "Refused.") : HttpResponse.json(task),
    ),
    http.get(`${API}/me`, () => HttpResponse.json(ME)),
    http.get(`${API}/comments`, () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get(`${API}/projects/${PID}/files`, () =>
      HttpResponse.json({ items: opts.files ?? [], next_cursor: null }),
    ),
  );
  renderRoutes(
    [
      {
        path: "/",
        element: (
          <>
            <TaskDrawer
              projectId={PID}
              taskId="t1"
              onClose={onClose}
              onMove={onMove}
              candidates={opts.candidates ?? []}
              milestones={[{ value: "ms1", label: "Build" }]}
              members={[
                { value: "lead", label: "Arif Hossain" },
                { value: "dev", label: "Nusrat Jahan" },
              ]}
              myUserId={opts.me ?? null}
              writable
            />
            <Toaster />
          </>
        ),
      },
    ],
    "/",
  );
  return { onMove, onClose };
}

describe("TaskDrawer", () => {
  it("says when the task is gone and when it didn't load", async () => {
    open({ status: 404, code: "NOT_FOUND" });
    expect(await screen.findByText("This task is gone", {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("says when the task didn't load", async () => {
    open({ status: 500, code: "INTERNAL_ERROR" });
    expect(
      await screen.findByText("The task didn’t load", {}, { timeout: 5000 }),
    ).toBeInTheDocument();
  });

  it("shows the details and where the task may move, with the reason when it can't", async () => {
    const user = userEvent.setup();
    const task = detail({
      deadline: "2026-12-04",
      can_move_to: [
        { status: "TODO", allowed: true, reason: null },
        { status: "REVIEW", allowed: false, reason: "Finish the tasks it waits for first." },
      ],
    });
    const { onMove } = open(task);
    expect(await screen.findByText("Paging and filters.")).toBeInTheDocument();
    expect(screen.getByText("Nusrat Jahan")).toBeInTheDocument();
    expect(screen.getByText("8 hours")).toBeInTheDocument();
    expect(screen.getByText("Build")).toBeInTheDocument();
    expect(screen.getByText("Finish the tasks it waits for first.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Review" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "To do" }));
    expect(onMove).toHaveBeenCalledWith(task, "TODO");
    // A reader gets none of the lead's tools.
    expect(screen.queryByRole("button", { name: "Edit task" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add evidence" })).not.toBeInTheDocument();
    expect(screen.getByText("No other tasks.")).toBeInTheDocument();
    expect(screen.getByText("Nothing attached yet.")).toBeInTheDocument();
  });

  it("shows evidence as plain links and file names, never previews", async () => {
    open(
      detail({
        evidence: [
          evidence({ note: "The pull request" }),
          evidence({ id: "e2", kind: "FILE", url: null, file_id: "f1", file_name: "board.png" }),
        ],
      }),
    );
    const link = await screen.findByRole("link", { name: /https:\/\/example\.com\/pr\/1/ });
    expect(link).toHaveAttribute("rel", "noopener noreferrer nofollow");
    expect(link).toHaveAttribute("target", "_blank");
    expect(screen.getByText("board.png")).toBeInTheDocument();
    expect(screen.getByText("The pull request")).toBeInTheDocument();
    expect(screen.getAllByText("Added by Nusrat Jahan")).toHaveLength(2);
    expect(document.querySelector("img[src^='https']")).toBeNull();
  });

  it("lets the lead remove and add dependencies, and says who waits for this task", async () => {
    const user = userEvent.setup();
    let removed = false;
    let added: unknown;
    server.use(
      http.delete(`${API}/tasks/t1/dependencies/d1`, () => {
        removed = true;
        return new HttpResponse(null, { status: 204 });
      }),
      http.post(`${API}/tasks/t1/dependencies`, async ({ request }) => {
        added = await request.json();
        return HttpResponse.json({}, { status: 201 });
      }),
    );
    open(
      detail({
        can_edit: true,
        dependencies: [{ id: "d1", title: "Schema", status: "IN_PROGRESS" }],
        dependents: [
          { id: "x1", title: "Stock screen", status: "TODO" },
          { id: "x2", title: "Alerts", status: "TODO" },
        ],
      }),
      {
        candidates: [
          card("c1", { title: "Seed data" }),
          card("t1"),
          card("o", { milestone_id: "x" }),
        ],
      },
    );
    expect(await screen.findByText("Schema")).toBeInTheDocument();
    expect(screen.getByText("Stock screen, Alerts wait for this task.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Stop waiting for Schema" }));
    await waitFor(() => {
      expect(removed).toBe(true);
    });
    // Only same-milestone tasks other than this one are offered.
    await user.click(screen.getByRole("combobox", { name: "Add a task it waits for" }));
    expect(screen.queryByRole("option", { name: "Task t1" })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Task o" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "Seed data" }));
    await user.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => {
      expect(added).toBeTruthy();
    });
  });

  it("says why a dependency change was refused", async () => {
    const user = userEvent.setup();
    server.use(
      http.delete(`${API}/tasks/t1/dependencies/d1`, () =>
        refuse(409, "INVALID_STATE", "That would reopen a finished task."),
      ),
    );
    open(
      detail({
        can_edit: true,
        dependencies: [{ id: "d1", title: "Schema", status: "DONE" }],
        dependents: [{ id: "x1", title: "Stock screen", status: "TODO" }],
      }),
    );
    expect(await screen.findByText("Stock screen waits for this task.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Stop waiting for Schema" }));
    expect(await screen.findByText("That would reopen a finished task.")).toBeInTheDocument();
  });

  it("lets the assignee add a link, and shows the server's field error", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      http.post(`${API}/tasks/t1/evidence`, async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? refuse(422, "VALIDATION_ERROR", "Check the form.", {
              fields: { url: "Only https links." },
            })
          : HttpResponse.json(evidence(), { status: 201 });
      }),
    );
    open(detail({ can_move_to: [{ status: "REVIEW", allowed: true, reason: null }] }), {
      me: "dev",
    });
    const link = await screen.findByLabelText("Link");
    await user.type(link, "https://example.com/pr/2");
    await user.click(screen.getByRole("button", { name: "Add evidence" }));
    expect(await screen.findByText("Only https links.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add evidence" }));
    expect(await screen.findByText("Evidence added")).toBeInTheDocument();
    expect(bodies[1]).toEqual({ kind: "LINK", url: "https://example.com/pr/2", note: null });
  });

  it("shows the server's general refusal of evidence", async () => {
    const user = userEvent.setup();
    server.use(
      http.post(`${API}/tasks/t1/evidence`, () =>
        refuse(409, "INVALID_STATE", "This task can't take evidence now."),
      ),
    );
    open(detail({ can_edit: true }));
    await user.type(await screen.findByLabelText("Link"), "https://example.com/doc");
    await user.click(screen.getByRole("button", { name: "Add evidence" }));
    expect(await screen.findByText("This task can't take evidence now.")).toBeInTheDocument();
  });

  it("asks for an upload first when a file is chosen but the project has none", async () => {
    const user = userEvent.setup();
    open(detail({ can_edit: true }));
    await user.click(await screen.findByRole("combobox", { name: "Kind" }));
    await user.click(screen.getByRole("option", { name: "Screenshot" }));
    expect(screen.getByText("Upload an image to the project’s Files first.")).toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "Kind" }));
    await user.click(screen.getByRole("option", { name: "File" }));
    expect(screen.getByText("Upload a file to the project’s Files first.")).toBeInTheDocument();
  });

  it("lets the lead edit and delete a task that isn't done", async () => {
    const user = userEvent.setup();
    let deleted = false;
    server.use(
      http.delete(`${API}/tasks/t1`, () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { onClose } = open(detail({ can_edit: true }));
    await user.click(await screen.findByRole("button", { name: "Edit task" }));
    expect(await screen.findByRole("dialog", { name: "Edit task" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Delete task" }));
    const confirm = await screen.findByRole("alertdialog");
    await user.click(within(confirm).getByRole("button", { name: "Delete task" }));
    await waitFor(() => {
      expect(deleted).toBe(true);
    });
    expect(await screen.findByText("Task deleted")).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
  });

  it("attaches a project file, offering only images for a screenshot", async () => {
    const user = userEvent.setup();
    let body: unknown;
    server.use(
      http.post(`${API}/tasks/t1/evidence`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(evidence(), { status: 201 });
      }),
    );
    const file = (id: string, name: string, mime: string) => ({
      id, name, mime, size_bytes: 10, links: [], can_delete: false, created_at: "2026-11-21T05:00:00Z",
      uploaded_by: { id: "dev", name: "Nusrat Jahan" },
    }); // prettier-ignore
    open(detail({ can_edit: true }), {
      files: [file("f1", "spec.pdf", "application/pdf"), file("f2", "board.png", "image/png")],
    });
    await user.click(await screen.findByRole("combobox", { name: "Kind" }));
    await user.click(screen.getByRole("option", { name: "Screenshot" }));
    await user.click(screen.getByRole("combobox", { name: "File" }));
    expect(screen.queryByRole("option", { name: "spec.pdf" })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("combobox", { name: "Kind" }));
    await user.click(screen.getByRole("option", { name: "File" }));
    await user.click(screen.getByRole("combobox", { name: "File" }));
    await user.click(screen.getByRole("option", { name: "spec.pdf" }));
    await user.type(screen.getByLabelText("Note (optional)"), "The agreed spec");
    await user.click(screen.getByRole("button", { name: "Add evidence" }));
    await waitFor(() => {
      expect(body).toEqual({ kind: "FILE", file_id: "f1", note: "The agreed spec" });
    });
  });

  it("offers no delete for a finished task", async () => {
    open(detail({ can_edit: true, status: "DONE" }));
    expect(await screen.findByRole("button", { name: "Edit task" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete task" })).not.toBeInTheDocument();
  });
});
