/** Platform alerts on screen (§13.5 screen 48; D274): open first by default and "All" sends no
 * status; the filters travel in the URL; empty and error states; an alert links to what it is
 * about and is resolved with a reason (no code); a resolved one shows who and why. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { AlertDetail } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { AlertPage, AlertQueue } from "./AdminAlerts";

const API = "https://testserver/api/v1";
const AID = "6c8e0a2b-4d6f-4a1c-9e3b-5d7f9a1c3e5b";
const REASON = "Decided today; the parties were waiting on a bank statement.";
const alert = {
  id: AID,
  type: "dispute.unresolved",
  severity: "MEDIUM" as const,
  status: "OPEN" as const,
  entity_type: "dispute",
  entity_id: "d1",
  message: "A dispute has been open for more than 7 days.",
  created_at: "2026-12-05T06:00:00Z",
  last_seen_at: "2026-12-06T06:00:00Z",
};
const detail = (over: Partial<AlertDetail> = {}): AlertDetail => ({
  alert,
  details: { days_open: 8 },
  link: "/admin/disputes/d1",
  resolved_by: null,
  resolved_at: null,
  resolution_reason: null,
  ...over,
});
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });

describe("the alert queue", () => {
  it("asks for open alerts first, sends the filters, and All sends no status", async () => {
    const user = userEvent.setup();
    const asked: string[] = [];
    server.use(
      http.get(`${API}/admin/alerts`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json({
          items: [alert],
          open_by_severity: { MEDIUM: 1 },
          total: 1,
          next_cursor: null,
        });
      }),
    );
    renderRoutes(
      [{ path: "/admin/alerts", element: <AlertQueue /> }],
      "/admin/alerts?severity=MEDIUM",
    );
    expect(
      await screen.findAllByRole("link", {
        name: "Open the alert: A dispute has been open more than 7 days",
      }),
    ).not.toHaveLength(0);
    expect(asked[0]).toBe("?status=OPEN&severity=MEDIUM");
    expect(screen.getByRole("radio", { name: "Open (1)" })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: "All" }));
    await waitFor(() => {
      expect(asked.at(-1)).toBe("?severity=MEDIUM");
    });
  });

  it("explains an empty queue and an error", async () => {
    server.use(
      http.get(`${API}/admin/alerts`, () =>
        HttpResponse.json({ items: [], open_by_severity: {}, total: 0, next_cursor: null }),
      ),
    );
    const first = renderRoutes(
      [{ path: "/admin/alerts", element: <AlertQueue /> }],
      "/admin/alerts",
    );
    expect(await screen.findByText("No open alerts")).toBeInTheDocument();
    first.unmount();
    server.use(
      http.get(`${API}/admin/alerts`, () =>
        HttpResponse.json(
          { error: { code: "INTERNAL_ERROR", message: "x", request_id: "r" } },
          { status: 500 },
        ),
      ),
    );
    renderRoutes([{ path: "/admin/alerts", element: <AlertQueue /> }], "/admin/alerts");
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

function show(d: AlertDetail) {
  server.use(
    csrf(),
    http.get(`${API}/admin/alerts/${AID}`, () => HttpResponse.json(d)),
  );
  renderRoutes(
    [
      {
        path: "/admin/alerts/:alertId",
        element: (
          <>
            <AlertPage />
            <Toaster />
          </>
        ),
      },
    ],
    `/admin/alerts/${AID}`,
  );
}

describe("an alert", () => {
  it("links to what it is about and is resolved with a reason", async () => {
    const user = userEvent.setup();
    let sent: unknown = null;
    server.use(
      http.post(`${API}/admin/alerts/${AID}/resolve`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(detail({ alert: { ...alert, status: "RESOLVED" } }));
      }),
    );
    show(detail());
    expect(await screen.findByRole("link", { name: "Open what it is about" })).toHaveAttribute(
      "href",
      "/admin/disputes/d1",
    );
    expect(screen.getByText("days open")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Resolve alert" }));
    const go = screen.getByRole("button", { name: "Resolve alert" });
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), "Too short");
    expect(go).toBeDisabled();
    await user.clear(screen.getByRole("textbox", { name: /Reason/ }));
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(go);
    expect(await screen.findByText("Alert resolved")).toBeInTheDocument();
    expect(sent).toEqual({ reason: REASON });
  });

  it("shows who resolved it and why", async () => {
    show(
      detail({
        alert: { ...alert, status: "RESOLVED" },
        resolved_by: "Tahmid Admin",
        resolved_at: "2026-12-06T07:00:00Z",
        resolution_reason: REASON,
      }),
    );
    expect(await screen.findByText(REASON)).toBeInTheDocument();
    expect(screen.getByText(/Resolved by Tahmid Admin/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Resolve alert" })).toBeNull();
  });
});
