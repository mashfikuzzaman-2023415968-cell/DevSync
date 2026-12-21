/** Users on screen (§13.5 screen 44; D270, D275, D294): the list sends its filters and has its
 * empty and error states; a user's page shows their sessions and history; suspending needs its full
 * basis (D386), their name typed and an authenticator code; your own account (or the last admin)
 * can't be suspended and the page says why; inviting an admin asks for a code; a rejection needs
 * a reason, a verification doesn't. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { AdminUserDetail, VerificationItem } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { fillSanction, userSanctions } from "@/test/sanctions";
import { server } from "@/test/server";
import { UserList, UserPage, Verifications } from "./AdminUsers";

const API = "https://testserver/api/v1";
const UID = "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f";
const REASON = "Repeated abusive messages to teammates after two warnings.";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "req_1" } }, { status });

const user = {
  id: UID,
  display_name: "Arif Hossain",
  email: "arif@example.com",
  phone: "+8801711000000",
  role: "DEVELOPER" as const,
  status: "ACTIVE" as const,
  created_at: "2026-10-01T06:00:00Z",
  last_seen_at: "2026-12-05T06:00:00Z",
};

const detail = (over: Partial<AdminUserDetail> = {}): AdminUserDetail => ({
  user,
  reputation: { performance: "0.82", competency: "0.76", teamwork: "0.88", is_newcomer: false },
  projects: [
    {
      id: "p1",
      title: "Inventory dashboard",
      status: "IN_PROGRESS",
      as_role: "MEMBER",
      member_status: "ACTIVE",
    },
  ],
  sessions: [
    {
      id: "s1",
      device: "Chrome on Windows",
      ip: "203.0.113.7",
      created_at: "2026-12-05T05:00:00Z",
      last_seen_at: "2026-12-05T06:00:00Z",
    },
  ],
  audit: [
    {
      seq: 4211,
      at: "2026-12-05T05:00:00Z",
      action: "auth.login",
      actor_role: "DEVELOPER",
      by_this_user: true,
    },
  ],
  can_suspend: true,
  can_restore: false,
  cannot_reason: null,
  ...over,
});

function showUser(u: AdminUserDetail) {
  server.use(
    csrf(),
    http.get(`${API}/admin/users/${UID}`, () => HttpResponse.json(u)),
    http.get(`${API}/admin/users/${UID}/sanctions`, () => HttpResponse.json(userSanctions())),
  );
  return renderRoutes(
    [
      {
        path: "/admin/users/:userId",
        element: (
          <>
            <UserPage />
            <Toaster />
          </>
        ),
      },
    ],
    `/admin/users/${UID}`,
  );
}

const noVerifications = () =>
  http.get(`${API}/admin/verifications`, () => HttpResponse.json({ items: [], pending: 0 }));

describe("the user list", () => {
  it("sends the URL's filters and links each person", async () => {
    const asked: string[] = [];
    server.use(
      noVerifications(),
      http.get(`${API}/admin/users`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json({ items: [user], total: 1, next_cursor: null });
      }),
    );
    renderRoutes(
      [{ path: "/admin/users", element: <UserList /> }],
      "/admin/users?q=arif&role=DEVELOPER",
    );
    expect(await screen.findAllByRole("link", { name: "Open Arif Hossain" })).not.toHaveLength(0);
    expect(asked[0]).toBe("?q=arif&role=DEVELOPER");
  });

  it("explains an empty result and an error", async () => {
    server.use(
      noVerifications(),
      http.get(`${API}/admin/users`, () =>
        HttpResponse.json({ items: [], total: 0, next_cursor: null }),
      ),
    );
    const first = renderRoutes([{ path: "/admin/users", element: <UserList /> }], "/admin/users");
    expect(await screen.findByText("No one matches")).toBeInTheDocument();
    first.unmount();
    server.use(http.get(`${API}/admin/users`, () => refuse(500, "INTERNAL_ERROR", "Broken")));
    renderRoutes([{ path: "/admin/users", element: <UserList /> }], "/admin/users");
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("a user", () => {
  it("shows sessions and history, and suspends with a basis, their name and a code", async () => {
    const u = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      http.post(`${API}/admin/users/${UID}/suspend`, async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code.")
          : HttpResponse.json({ user_id: UID, status: "SUSPENDED", sessions_revoked: 1 });
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
    );
    showUser(detail());
    expect(await screen.findByText("Chrome on Windows")).toBeInTheDocument();
    expect(screen.getByText("auth.login")).toBeInTheDocument();
    expect(screen.getByText(/Performance 82, competency 76, teamwork 88/)).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Suspend account" }));
    const basis = await fillSanction(u, "14");
    const go = screen.getByRole("button", { name: "Suspend account" });
    expect(go).toBeDisabled(); // the name isn't typed yet
    await u.type(screen.getByRole("textbox", { name: /Type “Arif Hossain”/ }), "Arif Hossain");
    await u.click(go);
    const confirm = await screen.findByRole("button", { name: "Confirm and continue" });
    await u.keyboard("123456");
    await u.click(confirm);
    expect(await screen.findByText("Account suspended")).toBeInTheDocument();
    expect(bodies[1]).toEqual({ days: 14, ...basis });
  });

  it("says why an account can't be suspended", async () => {
    showUser(
      detail({
        can_suspend: false,
        cannot_reason: "This is the last active admin; another admin must exist first.",
      }),
    );
    expect(
      await screen.findByText("This is the last active admin; another admin must exist first."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Suspend account" })).toBeNull();
  });

  it("restores a suspended account", async () => {
    const u = userEvent.setup();
    let sent: unknown = null;
    server.use(
      http.post(`${API}/admin/users/${UID}/restore`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ user_id: UID, status: "ACTIVE", sessions_revoked: 0 });
      }),
    );
    showUser(
      detail({ user: { ...user, status: "SUSPENDED" }, can_suspend: false, can_restore: true }),
    );
    await u.click(await screen.findByRole("button", { name: "Restore account" }));
    await u.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await u.click(screen.getByRole("button", { name: "Restore account" }));
    expect(await screen.findByText("Account restored")).toBeInTheDocument();
    expect(sent).toEqual({ reason: REASON });
  });
});

describe("inviting an admin", () => {
  it("asks for a code, then says the invitation was sent", async () => {
    const u = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      csrf(),
      noVerifications(),
      http.get(`${API}/admin/users`, () =>
        HttpResponse.json({ items: [], total: 0, next_cursor: null }),
      ),
      http.post(`${API}/admin/admins`, async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code.")
          : HttpResponse.json({ message: "ok" }, { status: 202 });
      }),
      http.post(`${API}/auth/step-up`, () => new HttpResponse(null, { status: 204 })),
    );
    renderRoutes(
      [
        {
          path: "/admin/users",
          element: (
            <>
              <UserList />
              <Toaster />
            </>
          ),
        },
      ],
      "/admin/users",
    );
    await u.click(await screen.findByRole("button", { name: "Invite an admin" }));
    const send = screen.getByRole("button", { name: "Send invitation" });
    await u.type(screen.getByRole("textbox", { name: "Email" }), "not-an-email");
    await u.type(screen.getByRole("textbox", { name: "Name" }), "Tahmid Rahman");
    expect(send).toBeDisabled();
    await u.clear(screen.getByRole("textbox", { name: "Email" }));
    await u.type(screen.getByRole("textbox", { name: "Email" }), "tahmid@example.com");
    await u.click(send);
    const confirm = await screen.findByRole("button", { name: "Confirm and send" });
    await u.keyboard("123456");
    await u.click(confirm);
    expect(await screen.findByText("Invitation sent")).toBeInTheDocument();
    expect(bodies[1]).toEqual({ email: "tahmid@example.com", display_name: "Tahmid Rahman" });
  });
});

describe("verifications", () => {
  const cert: VerificationItem = {
    id: "c1",
    kind: "CERTIFICATE",
    developer_id: UID,
    developer_name: "Arif Hossain",
    title: "AWS Certified Developer",
    detail: "Amazon Web Services",
    file_id: "f1",
    status: "PENDING",
    reason: null,
    created_at: "2026-12-03T06:00:00Z",
  };

  it("verifies without a reason and needs one to reject", async () => {
    const u = userEvent.setup();
    const sent: { path: string; body: unknown }[] = [];
    server.use(
      csrf(),
      http.get(`${API}/admin/verifications`, () =>
        HttpResponse.json({ items: [cert], pending: 1 }),
      ),
      http.post(`${API}/admin/certificates/c1/:action`, async ({ request, params }) => {
        sent.push({ path: String(params.action), body: await request.json() });
        return HttpResponse.json({ ...cert, status: "VERIFIED" });
      }),
    );
    renderRoutes(
      [
        {
          path: "/admin/users/verifications",
          element: (
            <>
              <Verifications />
              <Toaster />
            </>
          ),
        },
      ],
      "/admin/users/verifications",
    );
    expect(await screen.findByText("AWS Certified Developer")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the certificate file" })).toHaveAttribute(
      "href",
      expect.stringContaining("/files/f1/download"),
    );
    await u.click(screen.getByRole("button", { name: "Reject" }));
    expect(screen.getAllByRole("button", { name: "Reject" }).at(-1)).toBeDisabled();
    await u.keyboard("{Escape}");
    await u.click(screen.getByRole("button", { name: "Verify" }));
    await u.click(screen.getAllByRole("button", { name: "Verify" }).at(-1) as HTMLElement);
    await waitFor(() => {
      expect(sent).toEqual([{ path: "verify", body: { reason: null } }]);
    });
  });
});
