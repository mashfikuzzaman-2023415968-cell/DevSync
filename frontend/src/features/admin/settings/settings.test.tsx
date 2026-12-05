/** Platform settings on screen (§13.5 screen 54; D277): fields come from the server's schema
 * (labels, limits, groups); a change is counted and saved with a reason and the edited version in
 * If-Match; a per-field 422 lands on its field and its group; another admin saving first shows
 * the reload notice; history compares a version with the one before. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { SettingsView } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import AdminSettings from "./AdminSettings";

const API = "https://testserver/api/v1";
const REASON = "Raise the spike alert; automatic approvals are normal now.";
const view: SettingsView = {
  version: 7,
  values: {
    alerts: { auto_approval_spike: 10, inactive_days: 7 },
    newcomer: { threshold: 3, pass_mark: "0.60" },
  },
  changed_at: "2026-12-04T06:00:00Z",
  changed_by: "Tahmid Rahman",
  reason: "Phase 12.",
  fields_schema: {
    type: "object",
    properties: {
      alerts: { $ref: "#/$defs/AlertSettings" },
      newcomer: { $ref: "#/$defs/NewcomerSettings" },
    },
    $defs: {
      AlertSettings: {
        description: "Alert thresholds.",
        properties: {
          auto_approval_spike: {
            type: "integer",
            title: "Auto Approval Spike",
            minimum: 1,
            maximum: 1000,
          },
          inactive_days: { type: "integer", title: "Inactive Days", minimum: 1, maximum: 60 },
        },
      },
      NewcomerSettings: {
        description: "Who counts as a newcomer.",
        properties: {
          threshold: { type: "integer", title: "Threshold", minimum: 1, maximum: 20 },
          pass_mark: {
            title: "Pass Mark",
            anyOf: [{ type: "number", minimum: 0, maximum: 1 }, { type: "string" }],
          },
        },
      },
    },
  },
};
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const show = () =>
  renderRoutes(
    [
      {
        path: "/admin/settings",
        element: (
          <>
            <AdminSettings />
            <Toaster />
          </>
        ),
      },
    ],
    "/admin/settings",
  );

async function changeSpike(user: ReturnType<typeof userEvent.setup>, value: string) {
  const field = await screen.findByRole("textbox", { name: "Auto approval spike" });
  await user.clear(field);
  await user.type(field, value);
}

describe("platform settings", () => {
  it("saves a change with a reason and the edited version", async () => {
    const user = userEvent.setup();
    const sent: { body: unknown; ifMatch: string | null }[] = [];
    server.use(
      csrf(),
      http.get(`${API}/admin/settings`, () => HttpResponse.json(view)),
      http.put(`${API}/admin/settings`, async ({ request }) => {
        sent.push({ body: await request.json(), ifMatch: request.headers.get("If-Match") });
        return HttpResponse.json({ ...view, version: 8 });
      }),
    );
    show();
    expect(await screen.findByText(/from 1, up to 1000/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
    await changeSpike(user, "25");
    expect(screen.getByText("1 setting changed from version 7.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getAllByRole("button", { name: "Save changes" }).at(-1) as HTMLElement);
    expect(await screen.findByText("Settings saved")).toBeInTheDocument();
    expect(sent[0]?.ifMatch).toBe('"7"');
    expect(sent[0]?.body).toEqual({
      values: {
        alerts: { auto_approval_spike: 25, inactive_days: 7 },
        newcomer: { threshold: 3, pass_mark: "0.60" },
      },
      reason: REASON,
    });
  });

  it("puts a server error on its field and group, and says when another admin saved first", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      csrf(),
      http.get(`${API}/admin/settings`, () => HttpResponse.json(view)),
      http.put(`${API}/admin/settings`, () => {
        calls += 1;
        return calls === 1
          ? HttpResponse.json(
              {
                error: {
                  code: "INVALID_SETTINGS",
                  message: "The settings are not valid.",
                  fields: { "newcomer.pass_mark": "Input should be less than or equal to 1" },
                  request_id: "r",
                },
              },
              { status: 422 },
            )
          : HttpResponse.json(
              {
                error: {
                  code: "VERSION_CONFLICT",
                  message: "The settings changed.",
                  request_id: "r",
                },
              },
              { status: 409 },
            );
      }),
    );
    show();
    await changeSpike(user, "25");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getAllByRole("button", { name: "Save changes" }).at(-1) as HTMLElement);
    expect(await screen.findByText("Input should be less than or equal to 1")).toBeInTheDocument();
    expect(screen.getByDisplayValue("0.60")).toBeInTheDocument(); // its group opened behind the dialog
    await user.click(screen.getAllByRole("button", { name: "Save changes" }).at(-1) as HTMLElement);
    expect(await screen.findByText("Another admin saved first")).toBeInTheDocument();
  });

  it("compares a version with the one before", async () => {
    const user = userEvent.setup();
    server.use(
      http.get(`${API}/admin/settings`, () => HttpResponse.json(view)),
      http.get(`${API}/admin/settings/history`, () =>
        HttpResponse.json({
          items: [
            {
              version: 7,
              changed_at: "2026-12-04T06:00:00Z",
              changed_by: "Tahmid Rahman",
              reason: "Phase 12.",
            },
          ],
          next_before: null,
        }),
      ),
      http.get(`${API}/admin/settings/diff`, () =>
        HttpResponse.json({
          a: 6,
          b: 7,
          changes: [{ key: "alerts.auto_approval_spike", before: null, after: 10 }],
        }),
      ),
    );
    show();
    await user.click(await screen.findByRole("tab", { name: "History" }));
    await user.click(await screen.findByRole("button", { name: "Compare with version 6" }));
    expect(await screen.findByText("alerts.auto_approval_spike")).toBeInTheDocument();
    await waitFor(() => {
      expect(
        screen.getByRole("table", { name: "Changes from version 6 to version 7" }),
      ).toBeInTheDocument();
    });
  });
});
