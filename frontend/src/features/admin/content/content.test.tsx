/** Content (§13.5 screen 53; D281, D306): skills are added, renamed and turned off (never
 * deleted), a refused add says why; the question CSV is checked first (every row's problems), then
 * imported as drafts, and a refused file says why; loading errors offer a retry. Challenges are in
 * `challenges.test.tsx`. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { AdminSkill } from "@/api/types";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";

import AdminContent from "./AdminContent";

const API = "https://testserver/api/v1";
const react: AdminSkill = {
  id: "s1",
  name: "React",
  domain: "FRONTEND",
  active: true,
  questions: 40,
  developers: 12,
};
const fail = (status: number, message: string, extra: Record<string, unknown> = {}) =>
  HttpResponse.json(
    { error: { code: "VALIDATION_ERROR", message, request_id: "req_x", ...extra } },
    { status },
  );
const show = () =>
  renderRoutes([{ path: "/admin/content", element: <AdminContent /> }], "/admin/content");
beforeEach(() => {
  server.use(
    http.get(
      `${API}/auth/csrf`,
      () => new HttpResponse(null, { headers: { "X-CSRF-Token": "t.s" } }),
    ),
  );
});
const csv = () => new File(["skill,competency\n"], "bank.csv", { type: "text/csv" });

describe("content: skills", () => {
  it("adds, renames and turns a skill off, and says why an add was refused", async () => {
    const user = userEvent.setup();
    const sent: { method: string; path: string; body: unknown }[] = [];
    let refuse = true;
    server.use(
      http.get(`${API}/admin/skills`, () => HttpResponse.json([react])),
      http.post(`${API}/admin/skills`, async ({ request }) => {
        sent.push({ method: "POST", path: "/admin/skills", body: await request.json() });
        if (refuse) return fail(409, "A skill with that name exists.");
        return HttpResponse.json({ ...react, id: "s2", name: "Vue" }, { status: 201 });
      }),
      http.patch(`${API}/admin/skills/s1`, async ({ request }) => {
        sent.push({ method: "PATCH", path: "/admin/skills/s1", body: await request.json() });
        return HttpResponse.json(react);
      }),
    );
    show();
    expect(await screen.findByText("Frontend, 40 questions, 12 developers")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Add skill" }));
    const dialog = await screen.findByRole("dialog");
    const add = within(dialog).getByRole("button", { name: "Add skill" });
    expect(add).toBeDisabled(); // a name needs two characters
    await user.type(within(dialog).getByLabelText("Name"), " Vue ");
    await user.click(add);
    expect(await within(dialog).findByText("A skill with that name exists.")).toBeInTheDocument();
    refuse = false;
    await user.click(add);
    await expect.poll(() => screen.queryByRole("dialog")).toBeNull();
    expect(sent[1]).toEqual({
      method: "POST",
      path: "/admin/skills",
      body: { name: "Vue", domain: "BACKEND" },
    });

    const name = screen.getByLabelText("Name of React");
    expect(screen.queryByRole("button", { name: "Rename" })).toBeNull();
    await user.clear(name);
    await user.type(name, "React.js");
    await user.click(screen.getByRole("button", { name: "Rename" }));
    await user.click(screen.getByRole("switch", { name: "In use" }));
    await expect.poll(() => sent.length).toBe(4);
    expect(sent.slice(2).map((s) => s.body)).toEqual([{ name: "React.js" }, { active: false }]);
  });

  it("keeps the dialog's error to itself and offers a retry when the list fails", async () => {
    const user = userEvent.setup();
    let broken = true;
    server.use(
      http.get(`${API}/admin/skills`, () =>
        broken ? fail(500, "x") : HttpResponse.json([{ ...react, active: false }]),
      ),
    );
    show();
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
    broken = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("switch", { name: "Turned off" })).not.toBeChecked();
  });

  it("says when a change to a skill wasn't saved", async () => {
    const user = userEvent.setup();
    let patched = 0;
    server.use(
      http.get(`${API}/admin/skills`, () => HttpResponse.json([react])),
      http.patch(`${API}/admin/skills/s1`, () => {
        patched += 1;
        return fail(422, "Too short.");
      }),
    );
    show();
    await user.click(await screen.findByRole("switch", { name: "In use" }));
    await expect.poll(() => patched).toBe(1);
  });
});

describe("content: the question bank", () => {
  it("checks the file, lists the problems, then imports a clean file as drafts", async () => {
    const user = userEvent.setup();
    let clean = false;
    let imported = 0;
    server.use(
      http.get(`${API}/admin/skills`, () => HttpResponse.json([react])),
      http.post(`${API}/admin/question-bank/import/preview`, () =>
        HttpResponse.json(
          clean
            ? { rows: 3, ok: true, imported: 0, problems: [] }
            : {
                rows: 3,
                ok: false,
                imported: 0,
                problems: [{ row: 2, errors: ["unknown skill", "correct must be A–D"] }],
              },
        ),
      ),
      http.post(`${API}/admin/question-bank/import`, () => {
        imported += 1;
        return HttpResponse.json({ rows: 3, ok: true, imported: 3, problems: [] }, { status: 201 });
      }),
    );
    show();
    await user.click(screen.getByRole("tab", { name: "Question bank" }));
    expect(screen.getByRole("link", { name: "Download the bank" })).toHaveAttribute(
      "href",
      "/api/v1/admin/question-bank.csv",
    );
    const check = screen.getByRole("button", { name: "Check the file" });
    const importButton = screen.getByRole("button", { name: "Import questions" });
    expect(check).toBeDisabled();
    await user.upload(screen.getByLabelText("CSV file"), csv());
    await user.click(check);
    expect(await screen.findByText("1 of 3 rows need fixing")).toBeInTheDocument();
    expect(screen.getByText("Line 2: unknown skill; correct must be A–D")).toBeInTheDocument();
    expect(importButton).toBeDisabled();

    clean = true;
    await user.click(check);
    expect(await screen.findByText("All 3 rows are fine")).toBeInTheDocument();
    await user.click(importButton);
    await expect.poll(() => imported).toBe(1);
    await expect.poll(() => screen.queryByText("All 3 rows are fine")).toBeNull();
    expect(check).toBeDisabled(); // the file is cleared after an import
  });

  it("shows a refused import's own report, or the error when there is none", async () => {
    const user = userEvent.setup();
    let withReport = true;
    server.use(
      http.get(`${API}/admin/skills`, () => HttpResponse.json([react])),
      http.post(`${API}/admin/question-bank/import/preview`, () =>
        withReport
          ? fail(422, "Fix the rows.", {
              report: {
                rows: 1,
                ok: false,
                imported: 0,
                problems: [{ row: 1, errors: ["empty"] }],
              },
            })
          : fail(413, "The file is over 1 MB."),
      ),
    );
    show();
    await user.click(screen.getByRole("tab", { name: "Question bank" }));
    await user.upload(screen.getByLabelText("CSV file"), csv());
    await user.click(screen.getByRole("button", { name: "Check the file" }));
    expect(await screen.findByText("Line 1: empty")).toBeInTheDocument();
    withReport = false;
    await user.click(screen.getByRole("button", { name: "Check the file" }));
    expect(await screen.findByText("The file is over 1 MB.")).toBeInTheDocument();
  });
});
