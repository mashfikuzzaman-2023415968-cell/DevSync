/** The audit log on screen (§13.5 screen 55; D278): entries newest first with what changed on
 * demand; the URL's filters go to the list and to the CSV link; the chain check says intact with
 * the row count, or names the first broken entry; empty and error states. */
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { AuditEntry } from "@/api/types";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import AdminAudit from "./AdminAudit";

const API = "https://testserver/api/v1";
const entry: AuditEntry = {
  seq: 4211,
  at: "2026-12-05T06:00:00Z",
  action: "dispute.resolve",
  actor_id: "a1",
  actor: "Tahmid Rahman",
  actor_role: "ADMIN",
  entity_type: "dispute",
  entity_id: "3e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b",
  before: { status: "UNDER_REVIEW" },
  after: { status: "RESOLVED", outcome: "PARTIAL" },
  request_id: "req_1",
};
const show = (path = "/admin/audit") =>
  renderRoutes([{ path: "/admin/audit", element: <AdminAudit /> }], path);

describe("the audit log", () => {
  it("lists entries with their changes and sends the filters to the list and the CSV", async () => {
    const user = userEvent.setup();
    const asked: string[] = [];
    server.use(
      http.get(`${API}/admin/audit`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json({ items: [entry], next_cursor: null });
      }),
    );
    show("/admin/audit?action=dispute.&from=2026-12-01");
    expect(await screen.findByText("dispute.resolve")).toBeInTheDocument();
    expect(asked[0]).toBe("?action=dispute.&from=2026-12-01");
    expect(screen.getByRole("link", { name: "Download CSV" })).toHaveAttribute(
      "href",
      "/api/v1/admin/audit.csv?action=dispute.&from=2026-12-01",
    );
    expect(screen.getByText(/Tahmid Rahman \(admin\), entry 4211/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show what changed" }));
    expect(screen.getByText(/"outcome": "PARTIAL"/)).toBeInTheDocument();
  });

  it("checks the chain: intact with the count, or the first broken entry", async () => {
    const user = userEvent.setup();
    let intact = true;
    server.use(
      http.get(`${API}/admin/audit`, () => HttpResponse.json({ items: [], next_cursor: null })),
      http.get(`${API}/admin/audit/verify`, () =>
        HttpResponse.json({
          intact,
          rows: 9005,
          first_broken_seq: intact ? null : 812,
          checked_at: "2026-12-06T06:00:00Z",
        }),
      ),
    );
    show();
    expect(await screen.findByText("No entries yet")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Check the chain" }));
    expect(await screen.findByText("Chain intact, 9,005 rows")).toBeInTheDocument();
    intact = false;
    await user.click(screen.getByRole("button", { name: "Check the chain" }));
    expect(await screen.findByText("The chain breaks at entry 812")).toBeInTheDocument();
  });

  it("offers a retry when the list fails", async () => {
    server.use(
      http.get(`${API}/admin/audit`, () =>
        HttpResponse.json(
          { error: { code: "INTERNAL_ERROR", message: "x", request_id: "r" } },
          { status: 500 },
        ),
      ),
    );
    show();
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
