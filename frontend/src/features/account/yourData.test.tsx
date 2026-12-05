/** Your data and the danger zone (§13.5 screen 19; D282): an export starts and shows when it is
 * ready, with a download link; the daily limit is explained; deleting needs the password and
 * DELETE typed, the balance typed when the wallet holds money, an authenticator code for admins;
 * a refusal stays in the dialog. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { DeleteAccountCard, ExportCard } from "./YourData";

const API = "https://testserver/api/v1";
const me = (role: string) => ({
  id: "u1",
  email: "rahim@example.com",
  phone_e164: null,
  display_name: "Rahim Uddin",
  role,
  status: "ACTIVE",
  email_verified: true,
  phone_verified: true,
  payment_verified: true,
  totp_enabled: role === "ADMIN",
  totp_verified: role === "ADMIN",
  created_at: "2026-10-01T00:00:00Z",
});
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const none = { status: "NONE", requested_at: null, finished_at: null, url: null, expires_at: null };

const assign = vi.fn();
beforeEach(() => {
  assign.mockReset();
  vi.stubGlobal("location", { href: "https://testserver/settings", assign });
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("your data", () => {
  it("starts an export and links to it once ready", async () => {
    const user = userEvent.setup();
    let state: Record<string, unknown> = none;
    server.use(
      csrf(),
      http.get(`${API}/me/export`, () => HttpResponse.json(state)),
      http.post(`${API}/me/export`, () => {
        state = {
          ...none,
          status: "SUCCEEDED",
          url: "/api/v1/files/blob/x",
          expires_at: "2026-12-07T06:00:00Z",
        };
        return HttpResponse.json(state, { status: 202 });
      }),
    );
    renderRoutes([{ path: "/settings", element: <ExportCard /> }], "/settings");
    await user.click(await screen.findByRole("button", { name: "Export my data" }));
    expect(await screen.findByRole("link", { name: "Download the ZIP" })).toHaveAttribute(
      "href",
      "/api/v1/files/blob/x",
    );
  });

  it("explains the daily limit", async () => {
    const user = userEvent.setup();
    server.use(
      csrf(),
      http.get(`${API}/me/export`, () => HttpResponse.json(none)),
      http.post(`${API}/me/export`, () =>
        HttpResponse.json(
          { error: { code: "RATE_LIMITED", message: "x", request_id: "r" } },
          { status: 429 },
        ),
      ),
    );
    renderRoutes([{ path: "/settings", element: <ExportCard /> }], "/settings");
    await user.click(await screen.findByRole("button", { name: "Export my data" }));
    expect(await screen.findByText(/two exports today/)).toBeInTheDocument();
  });
});

describe("deleting the account", () => {
  it("needs the password, DELETE and the balance typed, and keeps a refusal visible", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      csrf(),
      http.get(`${API}/me`, () => HttpResponse.json(me("CLIENT"))),
      http.get(`${API}/wallet`, () => HttpResponse.json({ balance_paisa: 50_000 })),
      http.post(`${API}/me/delete`, async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? HttpResponse.json(
              {
                error: {
                  code: "INVALID_STATE",
                  message: "“Inventory” is in progress. Finish or cancel it first.",
                  request_id: "r",
                  current_state: "ACTIVE",
                  allowed_actions: [],
                },
              },
              { status: 409 },
            )
          : new HttpResponse(null, { status: 204 });
      }),
    );
    renderRoutes([{ path: "/settings", element: <DeleteAccountCard /> }], "/settings");
    await user.click(await screen.findByRole("button", { name: "Delete account" }));
    const go = screen.getAllByRole("button", { name: "Delete account" }).at(-1) as HTMLElement;
    await user.type(screen.getByLabelText("Password"), "secret phrase 1");
    await user.type(screen.getByLabelText("Type DELETE to confirm"), "DELETE");
    expect(go).toBeDisabled(); // the balance isn't typed yet
    await user.type(await screen.findByLabelText(/Your wallet holds ৳500\. Type 500/), "500");
    await user.click(go);
    expect(
      await screen.findByText(/is in progress\. Finish or cancel it first/),
    ).toBeInTheDocument();
    await user.click(go);
    await waitFor(() => {
      expect(assign).toHaveBeenCalledWith("/");
    });
    expect(bodies[0]).toEqual({
      password: "secret phrase 1",
      confirm: "DELETE",
      forfeit_paisa: 50_000,
    });
  });

  it("asks an admin for an authenticator code", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      csrf(),
      http.get(`${API}/me`, () => HttpResponse.json(me("ADMIN"))),
      http.post(`${API}/me/delete`, () => {
        calls += 1;
        return calls === 1
          ? HttpResponse.json(
              { error: { code: "STEP_UP_REQUIRED", message: "x", request_id: "r" } },
              { status: 403 },
            )
          : new HttpResponse(null, { status: 204 });
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
    );
    renderRoutes([{ path: "/settings", element: <DeleteAccountCard /> }], "/settings");
    await user.click(await screen.findByRole("button", { name: "Delete account" }));
    await user.type(screen.getByLabelText("Password"), "secret phrase 1");
    await user.type(screen.getByLabelText("Type DELETE to confirm"), "DELETE");
    await user.click(
      screen.getAllByRole("button", { name: "Delete account" }).at(-1) as HTMLElement,
    );
    const confirm = await screen.findByRole("button", { name: "Confirm and delete" });
    await user.keyboard("123456");
    await user.click(confirm);
    await waitFor(() => {
      expect(calls).toBe(2);
    });
  });
});
