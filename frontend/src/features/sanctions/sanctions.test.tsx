/** Your sanctions on screen (screen 61, §25.7): what applies and until when, one appeal with its
 * limits, the words of a final ban, restricted mode's frame, and the shared rules of the fields. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import type { MySanctions } from "@/api/types";
import { RoleShell } from "@/app/RoleShell";
import { Toaster } from "@/components/ui/Toaster";
import { nothingAccepted } from "@/test/policies";
import { renderRoutes } from "@/test/render";
import { mySanctions, sanction } from "@/test/sanctions";
import { server } from "@/test/server";
import {
  SANCTION_LABELS,
  SANCTION_STATUS_LABELS,
  sanctionTitle,
  SCOPE_LABELS,
  untilText,
} from "./labels";
import { newSanction, sanctionTodo, toSanction } from "./SanctionFields";
import SanctionsPage from "./SanctionsPage";

const API = "https://testserver/api/v1";
const GROUNDS = "Both messages were quotes from the client’s own text, removed the same day.";

function show(first: MySanctions | null, status = "SUSPENDED", path = "/sanctions") {
  let now = first; // null: the server fails
  server.use(
    http.get("*/api/v1/auth/csrf", () => {
      document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
      return new HttpResponse(null, { status: 204 });
    }),
    http.get(`${API}/me`, () =>
      HttpResponse.json({ id: "u1", display_name: "Arif", role: "DEVELOPER", status }),
    ),
    http.get(`${API}/me/sanctions`, () =>
      HttpResponse.json(now ?? {}, { status: now ? 200 : 500 }),
    ),
    http.get(`${API}/me/disputes`, () =>
      HttpResponse.json({ items: [], total: 0, next_cursor: null }),
    ),
    http.get(`${API}/me/policy-status`, () => HttpResponse.json(nothingAccepted)),
    http.get(`${API}/me/export`, () => HttpResponse.json(null)),
    http.get(`${API}/wallet`, () => HttpResponse.json({ balance_paisa: 0 })),
    http.post(`${API}/me/sanctions/s1/appeal`, async ({ request }) => {
      const body = (await request.json()) as { grounds: string };
      now = mySanctions({
        items: [
          sanction({
            can_appeal: false,
            appeal: {
              id: "a1",
              status: "FILED",
              grounds: body.grounds,
              overlooked_evidence: null,
              procedural_issue: null,
              result: null,
              result_reason: null,
              created_at: "2026-12-15T06:00:00Z",
              decided_at: null,
            },
          }),
        ],
      });
      return HttpResponse.json(now);
    }),
  );
  return renderRoutes(
    [
      {
        element: (
          <>
            <RoleShell />
            <Toaster />
          </>
        ),
        children: [{ path: "/sanctions", element: <SanctionsPage /> }],
      },
    ],
    path,
  );
}

describe("sanction words", () => {
  // They repeat backend/app/core/fair_work_labels.py (D199).
  it("names every kind, scope and state", () => {
    expect(Object.values(SANCTION_LABELS)).toEqual([
      "Informal warning",
      "Formal warning",
      "Restriction",
      "Suspension",
      "Ban",
    ]);
    expect(Object.values(SCOPE_LABELS)).toEqual([
      "Bidding",
      "Publishing projects",
      "Messages",
      "Reviews",
      "Opening disputes",
    ]);
    expect(Object.values(SANCTION_STATUS_LABELS)).toEqual([
      "Active",
      "Ended",
      "Lifted by an admin",
      "Overturned on appeal",
      "Final",
    ]);
    expect(sanctionTitle("RESTRICTION", ["MESSAGING", "REVIEWING"])).toBe(
      "Restriction: messages, reviews",
    );
    expect(untilText(null)).toBe("No end date");
  });
});

describe("what a sanction must say", () => {
  const full = {
    ...newSanction("RESTRICTION"),
    scopes: ["MESSAGING" as const],
    days: "14",
    reason: "x".repeat(50),
    sections: ["10.4"],
    factors: {
      severity: "ab",
      intent: "ab",
      harm: "ab",
      repeat: "ab",
      cooperation: "ab",
      remediation: "ab",
    },
  };
  it("lists what is missing, with every boundary", () => {
    expect(sanctionTodo(newSanction("RESTRICTION"))).toEqual([
      "what it stops",
      "a length of 1 to 90 days",
      "the reason",
      "a policy section",
      "all six factors",
    ]);
    expect(sanctionTodo(full)).toEqual([]);
    for (const days of ["", "0", "91", "1.5", "-3", "1e1"])
      expect(sanctionTodo({ ...full, days })).toHaveLength(1);
    expect(sanctionTodo({ ...full, days: "31" }, 30)).toHaveLength(1);
    for (const days of ["1", "90"]) expect(sanctionTodo({ ...full, days })).toEqual([]);
    expect(sanctionTodo({ ...full, reason: `${"x".repeat(49)}   ` })).toEqual(["the reason"]);
    expect(sanctionTodo({ ...full, factors: { ...full.factors, harm: "a " } })).toEqual([
      "all six factors",
    ]);
  });
  it("sends days and scopes only for the kinds that have them", () => {
    expect(toSanction(full)).toMatchObject({ days: 14, scopes: ["MESSAGING"] });
    expect(toSanction({ ...full, kind: "FORMAL_WARNING" })).toMatchObject({
      days: null,
      scopes: [],
    });
    expect(toSanction({ ...full, kind: "SUSPENSION" })).toMatchObject({ days: 14, scopes: [] });
  });
});

describe("restricted mode", () => {
  beforeEach(() => {
    document.cookie = "__Host-ds_csrf=; path=/; secure; max-age=0";
  });

  it("explains the suspension, keeps data and disputes open, and files one appeal", async () => {
    const user = userEvent.setup();
    show(mySanctions());
    expect(await screen.findByText("Your account is suspended")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Your account" });
    expect(
      within(nav)
        .getAllByRole("link")
        .map((a) => a.textContent),
    ).toEqual(["Your sanctions", "Notifications"]);
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.getByText("Policy sections: 10.4 Proportionality")).toBeInTheDocument();
    expect(screen.getByText("Your data")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete account" })).toBeInTheDocument();
    expect(await screen.findByText("No disputes")).toBeInTheDocument();
    expect(screen.getByText(/not legal judgments/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Appeal this sanction" }));
    const grounds = screen.getByRole("textbox", { name: /Why it should change/ });
    await user.type(grounds, "Too short");
    expect(screen.getByRole("button", { name: "File appeal" })).toBeDisabled();
    await user.clear(grounds);
    await user.click(grounds);
    await user.paste(GROUNDS);
    await user.click(screen.getByRole("button", { name: "File appeal" }));
    expect(await screen.findByText("Appeal: Waiting for a senior admin")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Appeal this sanction" })).toBeNull();
    expect(screen.getByRole("button", { name: "Withdraw appeal" })).toBeInTheDocument();
  });

  it("shows the server's refusal inside the form", async () => {
    const user = userEvent.setup();
    show(mySanctions());
    await user.click(await screen.findByRole("button", { name: "Appeal this sanction" }));
    server.use(
      http.post(`${API}/me/sanctions/s1/appeal`, () =>
        HttpResponse.json(
          { error: { code: "APPEAL_WINDOW_CLOSED", message: "The time to appeal is over." } },
          { status: 409 },
        ),
      ),
    );
    await user.click(screen.getByRole("textbox", { name: /Why it should change/ }));
    await user.paste(GROUNDS);
    await user.click(screen.getByRole("button", { name: "File appeal" }));
    expect(await screen.findByText("The time to appeal is over.")).toBeInTheDocument();
  });

  it("after a final ban offers no link or action that would be refused", async () => {
    show(
      mySanctions({
        final: true,
        items: [
          sanction({
            kind: "BAN",
            status: "FINAL",
            ends_at: null,
            final_at: "2026-12-21T06:00:01Z",
            can_appeal: false,
          }),
        ],
      }),
    );
    expect(await screen.findByText("Your account is banned")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Notifications" })).toBeNull();
    expect(screen.queryByRole("button", { name: /appeal/i })).toBeNull();
    expect(screen.getByRole("button", { name: "Delete account" })).toBeInTheDocument();
  });
});

describe("for an active person", () => {
  it("has its empty state, and none of restricted mode", async () => {
    show(mySanctions({ restricted: false, items: [] }), "ACTIVE");
    expect(await screen.findByText("Nothing on your account")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete account" })).toBeNull();
  });

  it("sends a decision's sanction to the case, and marks the one from the notice", async () => {
    show(
      mySanctions({
        restricted: false,
        items: [
          sanction({
            kind: "RESTRICTION",
            scopes: ["REVIEWING"],
            source: "DISPUTE",
            dispute_id: "d1",
            can_appeal: false,
            appeal_until: null,
            appeal_with_case: true,
          }),
        ],
      }),
      "ACTIVE",
      "/sanctions?sanction=s1",
    );
    expect(await screen.findByText("Restriction: reviews")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the dispute/ })).toHaveAttribute(
      "href",
      "/disputes/d1",
    );
    expect(screen.getByText(/Appeal it with the decision/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Appeal/ })).toBeNull();
  });

  it("offers a retry when the page doesn't load", async () => {
    show(null, "ACTIVE");
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
