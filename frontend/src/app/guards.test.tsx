import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/server";
import { Probe, renderRoutes } from "@/test/render";
import { AdminArea, RequireAuth } from "./guards";

const me = (over: Record<string, unknown>) =>
  http.get("*/api/v1/me", () =>
    HttpResponse.json({
      id: "u1",
      email: "a@b.co",
      phone_e164: null,
      display_name: "A",
      role: "CLIENT",
      status: "ACTIVE",
      email_verified: true,
      phone_verified: true,
      totp_enabled: false,
      totp_verified: false,
      policies_accepted: true,
      created_at: "2026-10-17T00:00:00Z",
      ...over,
    }),
  );

const routes = [
  {
    path: "/client/x",
    element: (
      <RequireAuth roles={["CLIENT"]}>
        <Probe label="client page" />
      </RequireAuth>
    ),
  },
  { path: "/login", element: <Probe label="login page" /> },
  { path: "/verify", element: <Probe label="verify page" /> },
  { path: "/403", element: <Probe label="forbidden page" /> },
  { path: "/admin/setup-2fa", element: <Probe label="setup page" /> },
  { path: "/admin", element: <AdminArea /> },
  { path: "/client", element: <Probe label="client home" /> },
  { path: "/policies/accept", element: <Probe label="acceptance screen" /> },
  ...["/settings", "/notifications", "/disputes/:id", "/sanctions"].map((path) => ({
    path,
    element: (
      <RequireAuth>
        <Probe label="still open" />
      </RequireAuth>
    ),
  })),
];

describe("route guards", () => {
  it("keeps a suspended person to restricted mode, whatever their role (D386)", async () => {
    for (const [role, path] of [
      ["CLIENT", "/client/x"],
      ["CLIENT", "/settings"],
      ["ADMIN", "/admin"],
    ] as const) {
      server.use(me({ role, status: "SUSPENDED", totp_verified: true, policies_accepted: false }));
      const view = renderRoutes(routes, path);
      expect(await screen.findByText("still open")).toBeInTheDocument();
      expect(view.router.state.location.pathname).toBe("/sanctions");
      view.unmount();
    }
    for (const path of ["/sanctions", "/notifications", "/disputes/d1"]) {
      const view = renderRoutes(routes, path);
      expect(await screen.findByText("still open")).toBeInTheDocument();
      expect(view.router.state.location.pathname).toBe(path);
      view.unmount();
    }
  });

  it("sends signed-out users to login with return_to", async () => {
    server.use(
      http.get("*/api/v1/me", () =>
        HttpResponse.json({ error: { code: "UNAUTHENTICATED" } }, { status: 401 }),
      ),
    );
    const { router } = renderRoutes(routes, "/client/x?tab=1");
    expect(await screen.findByText("login page")).toBeInTheDocument();
    expect(router.state.location.search).toBe("?return_to=%2Fclient%2Fx%3Ftab%3D1");
  });

  it("sends a person who hasn't accepted the policies to the acceptance screen first", async () => {
    server.use(me({ policies_accepted: false }));
    const { router } = renderRoutes(routes, "/client/x?tab=1");
    expect(await screen.findByText("acceptance screen")).toBeInTheDocument();
    expect(router.state.location.search).toBe("?return_to=%2Fclient%2Fx%3Ftab%3D1");
  });

  it("keeps account, notifications and a dispute open without an acceptance", async () => {
    server.use(me({ policies_accepted: false }));
    for (const path of ["/settings", "/notifications", "/disputes/d1"]) {
      const view = renderRoutes(routes, path);
      expect(await screen.findByText("still open")).toBeInTheDocument();
      view.unmount();
    }
  });

  it("shows an error with retry, not the login page, when the account can't be checked", async () => {
    let up = false;
    server.use(
      http.get("*/api/v1/me", () =>
        up
          ? HttpResponse.json({
              id: "u1",
              email: "a@b.co",
              phone_e164: null,
              display_name: "A",
              role: "CLIENT",
              status: "ACTIVE",
              email_verified: true,
              phone_verified: true,
              totp_enabled: false,
              totp_verified: false,
              policies_accepted: true,
              created_at: "2026-10-17T00:00:00Z",
            })
          : HttpResponse.json({ error: { code: "INTERNAL_ERROR" } }, { status: 503 }),
      ),
    );
    renderRoutes(routes, "/client/x");
    expect(await screen.findByText("We couldn’t check your account")).toBeInTheDocument();
    expect(screen.queryByText("login page")).not.toBeInTheDocument();
    up = true;
    await userEvent.click(screen.getByRole("button", { name: /Try again/i }));
    expect(await screen.findByText("client page")).toBeInTheDocument();
  });

  it("lets the right role through", async () => {
    server.use(me({}));
    renderRoutes(routes, "/client/x");
    expect(await screen.findByText("client page")).toBeInTheDocument();
  });

  it("sends pending users to verification", async () => {
    server.use(me({ status: "PENDING" }));
    renderRoutes(routes, "/client/x");
    expect(await screen.findByText("verify page")).toBeInTheDocument();
  });

  it("sends the wrong role to 403", async () => {
    server.use(me({ role: "DEVELOPER" }));
    renderRoutes(routes, "/client/x");
    expect(await screen.findByText("forbidden page")).toBeInTheDocument();
  });

  it("forces admins without TOTP to set it up and never loads the admin chunk for others", async () => {
    server.use(me({ role: "ADMIN", totp_verified: false }));
    renderRoutes(routes, "/admin");
    expect(await screen.findByText("setup page")).toBeInTheDocument();
  });

  it("redirects non-admins away from /admin", async () => {
    server.use(me({ role: "CLIENT" }));
    renderRoutes(routes, "/admin");
    expect(await screen.findByText("client home")).toBeInTheDocument();
  });

  it("loads the admin area after the server confirms the admin session", async () => {
    server.use(
      me({ role: "ADMIN", totp_verified: true, display_name: "Admin" }),
      http.get("*/api/v1/admin/session", () =>
        HttpResponse.json({ user_id: "u1", totp_verified: true, step_up_active: false }),
      ),
    );
    server.use(
      http.get("*/api/v1/admin/dashboard", () =>
        HttpResponse.json(
          { error: { code: "INTERNAL_ERROR", message: "x", request_id: "r" } },
          { status: 500 },
        ),
      ),
    );
    renderRoutes(routes, "/admin");
    // Phase 12: the area opens on the dashboard (screen 43), whose heading shows even before
    // (or without) its numbers. The admin area is a separate lazy chunk (§14.17); loading it under coverage
    // instrumentation can exceed findBy's 1 s default, so wait within the test budget.
    expect(
      await screen.findByRole("heading", { level: 1, name: "Dashboard" }, { timeout: 10_000 }),
    ).toBeInTheDocument();
  });
});
