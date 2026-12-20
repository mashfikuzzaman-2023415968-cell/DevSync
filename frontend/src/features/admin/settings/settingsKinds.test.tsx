/** Platform settings: every kind of field the schema can describe (D277). A switch, a choice, text,
 * a plain number above an exclusive minimum and a JSON list are shown and saved as their stored
 * types; invalid JSON is caught on the field before anything is sent; reputation groups say
 * they act at the next recalculation; a group without a label shows its key; Discard puts the
 * loaded values back; a failed load offers a retry. */
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { SettingsView } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";

import AdminSettings from "./AdminSettings";

const API = "https://testserver/api/v1";
const REASON = "Turn the CAPTCHA on and widen the review window for the pilot.";
const view: SettingsView = {
  version: 3,
  values: {
    captcha: { enabled: false, provider: "altcha", note: null, weights: [1, 2], cutoff: 0.5 },
    rep: { gamma: 0.9 },
    future_group: { size: 2 },
  },
  changed_at: "2026-12-04T06:00:00Z",
  changed_by: null,
  reason: "Seed.",
  fields_schema: {
    type: "object",
    properties: {
      captcha: { $ref: "#/$defs/Captcha" },
      rep: { $ref: "#/$defs/Rep" },
      future_group: { $ref: "#/$defs/Future" },
      missing: { $ref: "#/$defs/Missing" },
    },
    $defs: {
      Captcha: {
        description: "Bot checks.",
        properties: {
          enabled: { type: "boolean", title: "Enabled", description: "Ask for a proof of work" },
          provider: { title: "Provider", enum: ["altcha", "none"] },
          note: { type: "string", title: "Note" },
          weights: { title: "Weights", type: "array" },
          cutoff: { type: "number", title: "Cutoff", exclusiveMinimum: 0 },
        },
      },
      Rep: {
        description: "Reputation.",
        properties: { gamma: { type: "number", title: "Gamma", minimum: 0, maximum: 1 } },
      },
      Future: { properties: { size: { type: "integer", title: "size" } } },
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

describe("platform settings: kinds of field", () => {
  it("edits a switch, a choice, text, a number and JSON, and saves them as their types", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    server.use(
      csrf(),
      http.get(`${API}/admin/settings`, () => HttpResponse.json(view)),
      http.put(`${API}/admin/settings`, async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({ ...view, version: 4 });
      }),
    );
    show();
    expect(await screen.findByText(/No changes\. Version 3, saved .*\.$/)).toBeInTheDocument();
    expect(screen.getByText(/Ask for a proof of work/)).toBeInTheDocument();
    expect(screen.getByText("above 0")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Missing/ })).toBeNull(); // no values, no group

    await user.click(screen.getByRole("switch", { name: /Enabled/ }));
    const note = screen.getByRole("textbox", { name: "Note" });
    await user.type(note, "Pilot");
    const cutoff = screen.getByRole("textbox", { name: /Cutoff/ });
    await user.clear(cutoff);
    await user.type(cutoff, "0.75");
    const weights = screen.getByRole("textbox", { name: "Weights" });
    await user.clear(weights);
    await user.type(weights, "[[3, 4");
    expect(screen.getByText("4 settings changed from version 3.")).toBeInTheDocument();
    expect(screen.getByText("4 changed")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getAllByRole("button", { name: "Save changes" }).at(-1) as HTMLElement);
    expect(await screen.findByText("This isn’t valid JSON.")).toBeInTheDocument();
    expect(sent).toEqual([]);
    await user.keyboard("{Escape}");

    await user.type(weights, "]");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getAllByRole("button", { name: "Save changes" }).at(-1) as HTMLElement);
    expect(await screen.findByText("Settings saved")).toBeInTheDocument();
    expect(sent[0]).toEqual({
      values: {
        captcha: {
          enabled: true,
          provider: "altcha",
          note: "Pilot",
          weights: [3, 4],
          cutoff: 0.75,
        },
        rep: { gamma: 0.9 },
        future_group: { size: 2 },
      },
      reason: REASON,
    });
  });

  it("notes reputation groups, shows an unlabelled group's key, and discards changes", async () => {
    const user = userEvent.setup();
    server.use(http.get(`${API}/admin/settings`, () => HttpResponse.json(view)));
    show();
    await user.click(await screen.findByRole("button", { name: "Reputation" }));
    expect(
      screen.getByText(/Changes here act at the next reputation recalculation\./),
    ).toBeInTheDocument();
    const gamma = screen.getByRole("textbox", { name: /Gamma/ });
    await user.clear(gamma);
    await user.type(gamma, "0.8");
    expect(screen.getByText("1 setting changed from version 3.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(gamma).toHaveValue("0.9");
    await user.click(screen.getByRole("button", { name: "future_group" }));
    expect(screen.getByRole("textbox", { name: "Size" })).toHaveValue("2");
  });

  it("offers a retry when the settings fail to load", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      http.get(`${API}/admin/settings`, () => {
        calls += 1;
        return HttpResponse.json(
          { error: { code: "INTERNAL_ERROR", message: "x", request_id: "req_1" } },
          { status: 500 },
        );
      }),
    );
    show();
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    await expect.poll(() => calls).toBe(2);
  });
});
