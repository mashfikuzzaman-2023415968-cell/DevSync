/** Reports on screen (§25.8): the report dialog, your reports in general terms, and the admin's
 * queue and actions (screen 59). The words repeat backend/app/core/fair_work_labels.py (D199). */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { AdminReport, MyReport } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { ReportPage, ReportQueue } from "@/features/admin/reports/AdminReports";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import {
  CONTENT_RULE_LABELS,
  REPORT_ACTION_LABELS,
  REPORT_CATEGORY_LABELS,
  REPORT_STATUS_LABELS,
} from "./labels";
import { ReportButton } from "./ReportButton";
import ReportsPage from "./ReportsPage";

const API = "https://testserver/api/v1";
const WHAT = "The post threatens to publish my home address if I don’t agree.";
const NOTE = "Checked the thread; the words break the rules.";

function csrf() {
  return http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
}

function mine(over: Partial<MyReport> = {}): MyReport {
  return {
    id: "r1",
    target_type: "DISCUSSION_POST",
    target_label: "A discussion post",
    category: "HARASSMENT_OR_THREAT",
    status: "RECEIVED",
    created_at: "2026-12-14T06:00:00Z",
    handled_at: null,
    ...over,
  };
}

function report(over: Partial<AdminReport> = {}): AdminReport {
  return {
    id: "r1",
    category: "REVIEW_CONTENT",
    status: "UNDER_REVIEW",
    target_type: "REVIEW",
    target_user_name: "Arif Hossain",
    urgent: false,
    created_at: "2026-12-14T06:00:00Z",
    reporter_id: "u9",
    reporter_name: "Nadia Karim",
    description: WHAT,
    file_ids: [],
    target: {
      type: "REVIEW",
      id: "rv1",
      user_id: "u2",
      user_name: "Arif Hossain",
      text: "Call her any time after midnight.",
      hidden: false,
      project_id: "p1",
      dispute_id: null,
      can_hide: true,
    },
    projects: [],
    open_flags: [],
    action: null,
    outcome_note: null,
    handled_by: null,
    handled_at: null,
    can_act: true,
    conflict: null,
    misconduct_case_id: null,
    ...over,
  };
}

describe("the same words as the server", () => {
  const source = readFileSync(
    resolve(__dirname, "../../../../backend/app/core/fair_work_labels.py"),
    "utf8",
  );
  it.each([
    ["REPORT_CATEGORY_LABELS", REPORT_CATEGORY_LABELS],
    ["REPORT_STATUS_LABELS", REPORT_STATUS_LABELS],
    ["REPORT_ACTION_LABELS", REPORT_ACTION_LABELS],
    ["CONTENT_RULE_LABELS", CONTENT_RULE_LABELS],
  ] as const)("%s", (name, mine) => {
    const start = source.indexOf(`\n${name}: `);
    expect(start, name).toBeGreaterThan(-1);
    const body = source.slice(start, source.indexOf("\n}", start));
    const rows = [...body.matchAll(/\.([A-Z_]+):\s*"([^"]+)"/g)].map((m) => [m[1], m[2]]);
    expect(Object.entries(mine)).toEqual(rows);
  });
});

describe("report words", () => {
  it("repeat the backend's labels", () => {
    expect(Object.keys(REPORT_CATEGORY_LABELS)).toHaveLength(15);
    expect(REPORT_CATEGORY_LABELS.HARASSMENT_OR_THREAT).toBe("Harassment or threats");
    expect(REPORT_CATEGORY_LABELS.PAYMENT_CIRCUMVENTION).toBe("Payment outside DevSync");
    expect(Object.values(REPORT_STATUS_LABELS)).toEqual([
      "Received",
      "Under review",
      "Action taken",
      "No breach found",
    ]);
    expect(Object.values(REPORT_ACTION_LABELS)).toEqual([
      "Content hidden",
      "Sanction issued",
      "Misconduct case opened",
      "No action",
    ]);
    // Stored as the public reason, so each one is at least 20 characters (the database's limit).
    for (const label of Object.values(CONTENT_RULE_LABELS)) {
      expect(label.length).toBeGreaterThanOrEqual(20);
    }
  });
});

describe("reporting", () => {
  it("needs a category and 20 characters, then sends and thanks", async () => {
    const sent: unknown[] = [];
    server.use(
      csrf(),
      http.post(`${API}/reports`, async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json(mine(), { status: 201 });
      }),
    );
    const user = userEvent.setup();
    renderRoutes(
      [
        {
          path: "/",
          element: (
            <>
              <ReportButton targetType="DISCUSSION_POST" targetId="p9" compact />
              <Toaster />
            </>
          ),
        },
      ],
      "/",
    );
    await user.click(screen.getByRole("button", { name: "Report this post" }));
    expect(screen.getByText(/won’t learn who reported them/)).toBeInTheDocument();
    const send = screen.getByRole("button", { name: "Send report" });
    await user.click(screen.getByRole("textbox", { name: /What happened/ }));
    await user.paste(WHAT);
    expect(send).toBeDisabled(); // no category yet
    await user.click(screen.getByRole("combobox", { name: /What kind of problem/ }));
    await user.click(await screen.findByRole("option", { name: "Harassment or threats" }));
    await user.click(send);
    expect(await screen.findByText("Report sent")).toBeInTheDocument();
    expect(screen.getByText(/look at it first/)).toBeInTheDocument();
    expect(sent).toEqual([
      {
        target_type: "DISCUSSION_POST",
        target_id: "p9",
        category: "HARASSMENT_OR_THREAT",
        description: WHAT,
        file_ids: [],
      },
    ]);
  });

  it("shows the server's refusal in the dialog", async () => {
    server.use(
      csrf(),
      http.post(`${API}/reports`, () =>
        HttpResponse.json(
          {
            error: { code: "RESTRICTED", message: "Opening disputes is limited on your account." },
          },
          { status: 403 },
        ),
      ),
    );
    const user = userEvent.setup();
    renderRoutes([{ path: "/", element: <ReportButton targetType="USER" targetId="u2" /> }], "/");
    await user.click(screen.getByRole("button", { name: "Report" }));
    await user.click(screen.getByRole("combobox", { name: /What kind of problem/ }));
    await user.click(await screen.findByRole("option", { name: "Something else" }));
    await user.click(screen.getByRole("textbox", { name: /What happened/ }));
    await user.paste(WHAT);
    await user.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByText(/limited on your account/)).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});

describe("your reports", () => {
  const page = (items: MyReport[] | null) => {
    server.use(
      http.get(`${API}/me/reports`, () =>
        items ? HttpResponse.json({ items }) : HttpResponse.json({}, { status: 500 }),
      ),
    );
    return renderRoutes([{ path: "/reports", element: <ReportsPage /> }], "/reports");
  };

  it("says what happened in general terms only", async () => {
    page([mine({ status: "ACTIONED", handled_at: "2026-12-15T06:00:00Z" })]);
    expect(await screen.findByText("Action taken")).toBeInTheDocument();
    expect(screen.getByText(/we don’t share the details/)).toBeInTheDocument();
    expect(screen.getByText("A discussion post: Harassment or threats")).toBeInTheDocument();
  });

  it("has an empty and an error state", async () => {
    page([]);
    expect(await screen.findByText("No reports")).toBeInTheDocument();
  });

  it("offers a retry when the list fails", async () => {
    page(null);
    expect(await screen.findByRole("button", { name: /Try again/ })).toBeInTheDocument();
  });
});

describe("the admin's reports", () => {
  function admin(data: AdminReport | number) {
    const sent: { path: string; body: unknown }[] = [];
    let now = data; // the server's current answer: an action changes it
    server.use(
      csrf(),
      http.get(`${API}/admin/reports/r1`, () =>
        typeof now === "number"
          ? HttpResponse.json(
              { error: { code: "NOT_FOUND", message: "Not found" } },
              { status: now },
            )
          : HttpResponse.json(now),
      ),
      http.get(`${API}/admin/users/u2/sanctions`, () =>
        HttpResponse.json({ error: { code: "NOT_FOUND", message: "Not found" } }, { status: 404 }),
      ),
      http.post(`${API}/admin/*`, async ({ request }) => {
        sent.push({
          path: new URL(request.url).pathname.replace("/api/v1/admin", ""),
          body: await request.json(),
        });
        now = report({
          status: "ACTIONED",
          action: "HIDE_CONTENT",
          outcome_note: NOTE,
          can_act: false,
        });
        return HttpResponse.json(now);
      }),
    );
    renderRoutes(
      [
        {
          path: "/admin/reports/:reportId",
          element: (
            <>
              <ReportPage />
              <Toaster />
            </>
          ),
        },
      ],
      "/admin/reports/r1",
    );
    return sent;
  }

  it("lists threats first and links each report", async () => {
    server.use(
      http.get(`${API}/admin/reports`, () =>
        HttpResponse.json({
          items: [
            { ...report(), id: "r2", category: "HARASSMENT_OR_THREAT", urgent: true },
            report(),
          ],
          next_cursor: null,
        }),
      ),
    );
    renderRoutes([{ path: "/admin/reports", element: <ReportQueue /> }], "/admin/reports");
    const rows = await screen.findAllByRole("link", { name: /Open the report about Arif/ });
    expect(rows[0]).toHaveAttribute("href", "/admin/reports/r2");
    expect(screen.getAllByText(/urgent/).length).toBeGreaterThan(0);
  });

  it("shows who reported and hides a text with a rule and a reason", async () => {
    const sent = admin(report());
    const user = userEvent.setup();
    expect(await screen.findByText(/by Nadia Karim/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Hide the text" }));
    const hide = screen.getAllByRole("button", { name: "Hide the text" }).at(-1);
    await user.click(screen.getByRole("textbox", { name: /Your reason/ }));
    await user.paste(NOTE);
    expect(hide).toBeDisabled(); // no rule yet
    await user.click(screen.getByRole("combobox", { name: /Which rule/ }));
    await user.click(await screen.findByRole("option", { name: "Abusive or insulting language" }));
    if (hide) await user.click(hide);
    expect(await screen.findByText("Text hidden")).toBeInTheDocument();
    expect(sent).toEqual([
      {
        path: "/reviews/rv1/hide-comment",
        body: { report_id: "r1", reason_category: "ABUSE", reason: NOTE },
      },
    ]);
    expect(await screen.findByText("Content hidden")).toBeInTheDocument();
  });

  it("records no action with a note", async () => {
    const sent = admin(report({ target: { ...report().target, can_hide: false } }));
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Record no action" }));
    expect(screen.queryByRole("button", { name: "Hide the text" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("textbox", { name: /Why no action/ }));
    await user.paste(NOTE);
    const buttons = screen.getAllByRole("button", { name: "Record no action" });
    const last = buttons.at(-1);
    if (last) await user.click(last);
    expect(await screen.findByText("Report closed")).toBeInTheDocument();
    expect(sent[0]).toEqual({ path: "/reports/r1/action", body: { action: "NONE", note: NOTE } });
  });

  it("offers no actions on one's own report", async () => {
    admin(
      report({ can_act: false, conflict: "You made this report, so another admin handles it." }),
    );
    expect(await screen.findByText("Another admin handles this")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Record no action" })).not.toBeInTheDocument();
  });

  it("says a missing report may be about the admin", async () => {
    admin(404);
    expect(await screen.findByText("Report not found")).toBeInTheDocument();
    expect(screen.getByText(/it’s about you/)).toBeInTheDocument();
  });
});
