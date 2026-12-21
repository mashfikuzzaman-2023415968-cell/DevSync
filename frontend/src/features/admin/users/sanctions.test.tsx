/** Sanctions for admins (screen 44, §25.7; D386): issuing one with its full basis, a ban only for a
 * senior admin, lifting, the review of an appeal, senior admins and the list of appeals. */
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { AdminUserSanctions } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { adminSanction, fillSanction, sanction, userSanctions } from "@/test/sanctions";
import { server } from "@/test/server";
import { SanctionAppealList, SanctionsCard, SeniorCard } from "./Sanctions";

const API = "https://testserver/api/v1";
const WHY = "The two messages were quotes, so this sanction doesn’t stand any more.";
const APPEAL = {
  id: "a1",
  status: "FILED" as const,
  grounds: "Both messages were quotes from the client’s own text.",
  overlooked_evidence: null,
  procedural_issue: null,
  result: null,
  result_reason: null,
  created_at: "2026-12-15T06:00:00Z",
  decided_at: null,
};

function show(data: AdminUserSanctions) {
  const sent: { path: string; body: unknown }[] = [];
  server.use(
    http.get("*/api/v1/auth/csrf", () => {
      document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
      return new HttpResponse(null, { status: 204 });
    }),
    http.get(`${API}/admin/users/u1/sanctions`, () => HttpResponse.json(data)),
    http.post(`${API}/admin/*`, async ({ request }) => {
      sent.push({
        path: new URL(request.url).pathname.replace("/api/v1/admin", ""),
        body: await request.json(),
      });
      return HttpResponse.json(data);
    }),
  );
  renderRoutes(
    [
      {
        path: "/",
        element: (
          <>
            <SanctionsCard userId="u1" />
            <SeniorCard userId="u1" />
            <Toaster />
          </>
        ),
      },
    ],
    "/",
  );
  return sent;
}

describe("a user's sanctions", () => {
  it("issues a restriction once everything is given, and offers no ban", async () => {
    const user = userEvent.setup();
    const sent = show(userSanctions());
    expect(await screen.findByText("None so far.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Issue a sanction" }));
    expect(screen.queryByRole("radio", { name: /^Ban/ })).toBeNull();
    await user.click(screen.getByRole("radio", { name: /^Restriction/ }));
    expect(screen.getByText(/Still needed: what it stops, a length/)).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Messages" }));
    const basis = await fillSanction(user, "14");
    expect(screen.queryByText(/Still needed/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Issue sanction" }));
    expect(await screen.findByText("Sanction issued")).toBeInTheDocument();
    expect(sent).toEqual([
      {
        path: "/users/u1/sanctions",
        body: { kind: "RESTRICTION", scopes: ["MESSAGING"], days: 14, ...basis },
      },
    ]);
  });

  it("lets a senior admin ban, and shows earlier findings as a guide", async () => {
    const user = userEvent.setup();
    show(
      userSanctions({
        can_ban: true,
        findings: [
          {
            dispute_id: "d1",
            category: "COMMUNICATION",
            summary: "Didn’t answer for three weeks.",
            decided_at: "2026-11-02T06:00:00Z",
          },
        ],
      }),
    );
    expect(await screen.findByText("Didn’t answer for three weeks.")).toBeInTheDocument();
    expect(screen.getByText(/A guide for you, never a rule/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Issue a sanction" }));
    await user.click(screen.getByRole("radio", { name: /^Ban/ }));
    expect(screen.queryByRole("textbox", { name: "Length in days" })).toBeNull();
  });

  it("lifts one with a reason", async () => {
    const user = userEvent.setup();
    const sent = show(userSanctions({ items: [adminSanction()] }));
    expect(await screen.findByText("Issued by Nadia Karim")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Lift sanction" }));
    await user.click(screen.getByRole("textbox", { name: /Reason/ }));
    await user.paste(WHY);
    await user.click(screen.getByRole("button", { name: "Lift sanction" }));
    expect(await screen.findByText("Sanction lifted")).toBeInTheDocument();
    expect(sent).toEqual([{ path: "/sanctions/s1/lift", body: { reason: WHY } }]);
  });
});

describe("an appeal of a sanction", () => {
  it("is taken with the no-conflict statement", async () => {
    const user = userEvent.setup();
    const item = adminSanction({ appeal: APPEAL, can_claim_appeal: true });
    const sent = show(userSanctions({ items: [item] }));
    await user.click(await screen.findByRole("button", { name: "Take this appeal" }));
    expect(screen.getByRole("button", { name: "Take this appeal" })).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: /I didn’t issue this sanction/ }));
    await user.click(screen.getByRole("button", { name: "Take this appeal" }));
    expect(await screen.findByText("You are reviewing this appeal")).toBeInTheDocument();
    expect(sent).toEqual([{ path: "/sanction-appeals/a1/claim", body: { no_conflict: true } }]);
  });

  it("offers only milder kinds as a replacement", async () => {
    const user = userEvent.setup();
    const item = adminSanction({
      ...sanction({ kind: "RESTRICTION", scopes: ["MESSAGING"] }),
      appeal: { ...APPEAL, status: "UNDER_REVIEW" },
      can_decide_appeal: true,
    });
    const sent = show(userSanctions({ items: [item] }));
    await user.click(await screen.findByRole("button", { name: "Decide the appeal" }));
    await user.click(screen.getByRole("radio", { name: "Replace it with a milder one" }));
    expect(screen.queryByRole("radio", { name: /^Suspension/ })).toBeNull();
    await user.click(screen.getByRole("radio", { name: /^Formal warning/ }));
    await user.click(screen.getByRole("textbox", { name: /Reason for the result/ }));
    await user.paste(WHY);
    expect(screen.getByRole("button", { name: "Decide appeal" })).toBeDisabled();
    const basis = await fillSanction(user);
    await user.click(screen.getByRole("button", { name: "Decide appeal" }));
    expect(await screen.findByText("Appeal decided")).toBeInTheDocument();
    expect(sent).toEqual([
      {
        path: "/sanction-appeals/a1/decision",
        body: {
          result: "MODIFIED",
          reason: WHY,
          replacement: { kind: "FORMAL_WARNING", scopes: [], days: null, ...basis },
        },
      },
    ]);
  });

  it("says why this admin can't review it", async () => {
    show(
      userSanctions({
        items: [
          adminSanction({
            appeal: APPEAL,
            appeal_conflict: "You issued this sanction, so another admin reviews it.",
          }),
        ],
      }),
    );
    expect(await screen.findByText(/You issued this sanction/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /appeal/i })).toBeNull();
  });
});

describe("senior admins", () => {
  it("are named by a senior admin only", async () => {
    const user = userEvent.setup();
    const sent = show(userSanctions({ can_change_senior: true }));
    await user.click(await screen.findByRole("button", { name: "Make senior admin" }));
    await user.click(screen.getByRole("textbox", { name: /Reason/ }));
    await user.paste("Reviews the appeals from January on.");
    await user.click(screen.getByRole("button", { name: "Make senior admin" }));
    expect(await screen.findByText("Senior admin added")).toBeInTheDocument();
    expect(sent[0]).toEqual({
      path: "/users/u1/senior",
      body: { senior: true, reason: "Reviews the appeals from January on." },
    });
  });

  it("shows nothing about it for someone who isn't an admin", async () => {
    show(userSanctions());
    expect(await screen.findByText("None so far.")).toBeInTheDocument();
    expect(screen.queryByText("Senior admin")).toBeNull();
  });
});

describe("the list of appeals", () => {
  const list = (items: unknown[]) => {
    server.use(http.get(`${API}/admin/sanction-appeals`, () => HttpResponse.json({ items })));
    renderRoutes([{ path: "/", element: <SanctionAppealList /> }], "/");
  };
  it("links the person and says who can't review it", async () => {
    list([
      {
        id: "a1",
        sanction_id: "s1",
        user_id: "u1",
        appellant: "Arif Hossain",
        kind: "BAN",
        status: "FILED",
        reviewer: null,
        conflict: "This needs a senior admin.",
        created_at: "2026-12-15T06:00:00Z",
      },
    ]);
    expect(
      await screen.findByRole("link", { name: "Open the appeal by Arif Hossain" }),
    ).toHaveAttribute("href", "/admin/users/u1#sanctions");
    expect(screen.getByText("Waiting for a senior admin")).toBeInTheDocument();
    expect(screen.getByText("This needs a senior admin.")).toBeInTheDocument();
  });
  it("has an empty state", async () => {
    list([]);
    expect(await screen.findByText("No appeals waiting")).toBeInTheDocument();
  });
});
