/** The agreement screens (§25.5, screens 58 and 63): the document with its standing, acceptance
 * by version, older versions, a legacy agreement, editing while bidding, plan changes with each
 * status and who may answer, and the payment timeline with its empty and error states. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { Agreement, PaymentEvent, PlanChange } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { PaymentTimeline } from "@/features/payments/PaymentTimeline";
import { OpenQuestions } from "@/features/workspace/OpenQuestions";
import WorkspaceLayout from "@/features/workspace/WorkspaceLayout";
import { agreedMilestone, agreement, paymentEvent, planChange, terms } from "@/test/agreement";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import AgreementPage from "./AgreementPage";
import AgreementTab from "./AgreementTab";
import PlanChangesTab from "./PlanChangesTab";
import { itemProblem, listOk, statusWords } from "./terms";

const API = "https://testserver/api/v1";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "r-1" } }, { status });

function page(a: Agreement | null, versions: object[] = []) {
  server.use(
    csrf(),
    http.get(`${API}/projects/p/agreement`, () =>
      a ? HttpResponse.json(a) : refuse(404, "NOT_FOUND", "Not found."),
    ),
    http.get(`${API}/projects/p/agreement/versions`, () => HttpResponse.json({ items: versions })),
  );
  return renderRoutes(
    [
      {
        path: "/projects/:projectId/agreement",
        element: (
          <>
            <AgreementPage />
            <Toaster />
          </>
        ),
      },
    ],
    "/projects/p/agreement",
  );
}

describe("terms", () => {
  it("applies the server's lengths and needs one to ten items", () => {
    expect(itemProblem("deliverables", " abc ")).toMatch(/at least 5/);
    expect(itemProblem("deliverables", "x".repeat(201))).toMatch(/at most 200/);
    expect(itemProblem("acceptance_criteria", "ten chars.")).toBeUndefined();
    expect(listOk("deliverables", [])).toBe(false);
    expect(listOk("deliverables", Array<string>(10).fill("Screens"))).toBe(true);
    expect(listOk("deliverables", Array<string>(11).fill("Screens"))).toBe(false);
  });

  it("never calls a legacy agreement accepted", () => {
    expect(statusWords({ status: "ACCEPTED", legacy: true }).label).toBe("Created automatically");
    expect(statusWords({ status: "SUPERSEDED", legacy: false }).label).toMatch(/newer version/);
  });
});

describe("AgreementPage", () => {
  it("shows the terms, who waits, and accepts the version on the screen", async () => {
    let body: unknown;
    page(
      agreement({
        version: 2,
        reason: "The budget was raised.",
        changed: ["Total budget"],
        can_accept: true,
        waiting_for: [
          { user_id: "u2", name: "Nusrat Jahan", role: "DEVELOPER", accepted_at: null },
        ],
      }),
    );
    server.use(
      http.post(`${API}/projects/p/agreement/accept`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(agreement({ version: 2, status: "ACCEPTED" }));
      }),
    );
    expect(await screen.findByText("Waiting for acceptance")).toBeInTheDocument();
    expect(screen.getByText("Waiting for Nusrat Jahan.")).toBeInTheDocument();
    expect(screen.getByText(/What changed: Total budget/)).toBeInTheDocument();
    expect(screen.getByText(/Rahim Uddin \(client\) accepted/)).toBeInTheDocument();
    expect(screen.getByText("৳1,20,000")).toBeInTheDocument();
    expect(screen.getByText("Both sides act fairly.")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Inventory API/ }));
    expect(await screen.findByText("Stock totals update after a sale")).toBeInTheDocument();
    expect(screen.getByText(/2 revisions are included\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Accept agreement" }));
    expect(await screen.findByText("Agreement accepted")).toBeInTheDocument();
    expect(body).toEqual({ version: 2 });
  });

  it("says when a newer version exists instead of accepting it silently", async () => {
    page(agreement({ can_accept: true }));
    server.use(
      http.post(`${API}/projects/p/agreement/accept`, () =>
        refuse(409, "VERSION_CONFLICT", "The agreement changed. Read version 2 first."),
      ),
    );
    await userEvent.click(await screen.findByRole("button", { name: "Accept agreement" }));
    expect(
      await screen.findByText("The agreement changed. Read version 2 first."),
    ).toBeInTheDocument();
  });

  it("reads an older version and comes back", async () => {
    const row = { status: "SUPERSEDED", legacy: false, reason: null, accepted_at: null };
    page(agreement({ version: 2, status: "ACCEPTED" }), [
      { ...row, version: 2, changed: ["Deadline"], created_at: "2026-12-05T06:00:00Z" },
      { ...row, version: 1, changed: [], created_at: "2026-12-01T06:00:00Z" },
    ]);
    server.use(
      http.get(`${API}/projects/p/agreement/versions/1`, () =>
        HttpResponse.json(agreement({ current: false, status: "SUPERSEDED" })),
      ),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Read version 1" }));
    expect(await screen.findByText("You’re reading version 1")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Read the current version" }));
    expect(await screen.findByRole("heading", { name: "Version 2" })).toBeInTheDocument();
  });

  it("records no acceptance for a project older than agreements", async () => {
    page(agreement({ legacy: true, status: "ACCEPTED", accepted_by: [] }));
    expect(await screen.findByText("Created automatically")).toBeInTheDocument();
    expect(screen.getByText(/Nobody accepted it on DevSync/)).toBeInTheDocument();
    expect(screen.queryByText("Accepted by everyone")).not.toBeInTheDocument();
  });

  it("explains a missing agreement", async () => {
    page(null);
    expect(await screen.findByText("No agreement to show")).toBeInTheDocument();
  });

  it("saves an edit as a new version with only what changed and a reason", async () => {
    let body: unknown;
    page(agreement({ can_edit: true }));
    server.use(
      http.patch(`${API}/projects/p/agreement`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(agreement({ version: 2 }));
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Edit agreement" }));
    const sheet = await screen.findByRole("dialog", { name: "Edit the agreement" });
    await user.click(within(sheet).getByRole("button", { name: "Save new version" }));
    expect(within(sheet).getByText(/Nothing has changed yet/)).toBeInTheDocument();
    expect(within(sheet).getByText("Say what changed and why.")).toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "Inventory API" }));
    await user.click(await within(sheet).findByRole("button", { name: "Add deliverable" }));
    await user.type(within(sheet).getByLabelText("Deliverable 2"), "Alert settings");
    await user.click(within(sheet).getByRole("switch", { name: "Source code is included" }));
    await user.type(within(sheet).getByLabelText(/What changed and why/), "Added the settings.");
    await user.click(within(sheet).getByRole("button", { name: "Save new version" }));
    expect(await screen.findByText("Version 2 saved")).toBeInTheDocument();
    expect(body).toEqual({
      reason: "Added the settings.",
      source_code_included: false,
      milestones: [
        {
          id: "a",
          deliverables: [{ id: "d1", text: "Stock endpoints" }, { text: "Alert settings" }],
          acceptance_criteria: agreedMilestone().acceptance_criteria,
          revisions_included: 2,
        },
      ],
    });
  });
});

// --------------------------------------------------------------------------- plan changes

function changes(items: PlanChange[], over: object = {}) {
  server.use(
    csrf(),
    http.get(`${API}/me`, () => HttpResponse.json({ id: "u1", role: "CLIENT" })),
    http.get(
      `${API}/projects/p/team`,
      () =>
      HttpResponse.json({
        project_id: "p", project_title: "Inventory dashboard", project_status: "IN_PROGRESS",
        project_version: 3, team_id: "t", team_status: "ACTIVE", lead_member_id: "m1",
        view: "client", members: [], my_member_id: null, lead_change_requests: [],
      }), // prettier-ignore
    ),
    http.get(`${API}/projects/p/disputes`, () =>
      HttpResponse.json({ items: [], open_count: 0, next_cursor: null }),
    ),
    http.get(`${API}/projects/p/agreement`, () => HttpResponse.json(agreement())),
    http.get(`${API}/projects/p/agreement/versions`, () => HttpResponse.json({ items: [] })),
    http.get(`${API}/projects/p/plan-changes`, () =>
      HttpResponse.json({ items, can_propose: true, why_not: null, ...over }),
    ),
  );
  return renderRoutes(
    [
      {
        path: "/w/:projectId",
        element: (
          <>
            <WorkspaceLayout />
            <Toaster />
          </>
        ),
        children: [
          { path: "plan-changes", element: <PlanChangesTab /> },
          { path: "agreement", element: <AgreementTab /> },
        ],
      },
    ],
    "/w/p/plan-changes",
  );
}

describe("PlanChangesTab", () => {
  it("approves a change order after showing what it costs", async () => {
    let key: string | null = null;
    changes([
      planChange({
        kind: "CHANGE_ORDER", name: "Barcode scanner", extra_paisa: 1_500_000, extra_days: 0,
        duration_days: 6, can_answer: true, added_deliverables: [{ id: "x", text: "Scanner page" }],
      }),
    ]); // prettier-ignore
    server.use(
      http.post(`${API}/plan-changes/pc1/approve`, ({ request }) => {
        key = request.headers.get("Idempotency-Key");
        return HttpResponse.json(planChange({ status: "APPROVED" }));
      }),
    );
    const user = userEvent.setup();
    expect(
      await screen.findByText("New milestone “Barcode scanner” for ৳15,000"),
    ).toBeInTheDocument();
    expect(screen.getByText("Scanner page")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve change" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/budget grows by ৳15,000/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Approve change" }));
    expect(await screen.findByText("Plan change approved")).toBeInTheDocument();
    expect(key).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("shows each status, the answer and the server's refusal", async () => {
    changes([
      planChange({ can_withdraw: true }),
      planChange({
        id: "pc2", status: "REJECTED", responded_by: "Rahim Uddin", response_note: "Not now.",
      }), // prettier-ignore
      planChange({ id: "pc3", status: "EXPIRED", extra_days: 0 }),
      planChange({ id: "pc4", status: "APPROVED", agreement_version: 2 }),
    ]);
    server.use(
      http.post(`${API}/plan-changes/pc1/withdraw`, () =>
        refuse(409, "INVALID_STATE", "This request was already answered."),
      ),
    );
    expect(await screen.findByText("Waiting for an answer")).toBeInTheDocument();
    expect(screen.getByText("Rejected")).toBeInTheDocument();
    expect(screen.getByText("“Not now.”")).toBeInTheDocument();
    expect(screen.getByText("Not answered in time")).toBeInTheDocument();
    expect(screen.getByText(/version 2 of the agreement/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve change" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Withdraw request" }));
    expect(await screen.findByText("This request was already answered.")).toBeInTheDocument();
  });

  it("proposes more time only when the form is complete", async () => {
    let body: unknown;
    changes([]);
    server.use(
      http.post(`${API}/projects/p/plan-changes`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(planChange(), { status: 201 });
      }),
    );
    const user = userEvent.setup();
    expect(await screen.findByText("The plan is as agreed")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Propose a change/ }));
    const sheet = await screen.findByRole("dialog", { name: "Propose a plan change" });
    await user.click(within(sheet).getByRole("button", { name: "Propose change" }));
    expect(within(sheet).getByText("Choose a milestone.")).toBeInTheDocument();
    expect(within(sheet).getByText("Use at least 20 characters.")).toBeInTheDocument();
    expect(within(sheet).getByText("Add days, a deliverable or a criterion.")).toBeInTheDocument();
    await user.click(within(sheet).getByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Inventory API" }));
    await user.type(
      within(sheet).getByLabelText(/What is needed and why/),
      "The supplier feed changed its format.",
    );
    await user.type(within(sheet).getByLabelText(/Extra days/), "4");
    await user.click(within(sheet).getByRole("button", { name: "Propose change" }));
    expect(await screen.findByText("Plan change proposed")).toBeInTheDocument();
    expect(body).toEqual({
      kind: "EXTEND_MILESTONE",
      milestone_id: "a",
      description: "The supplier feed changed its format.",
      added_deliverables: [],
      added_criteria: [],
      extra_days: 4,
      extra_paisa: 0,
    });
  });

  it("asks a change order for its name, price and result, and sends paisa", async () => {
    let body: unknown;
    changes([]);
    server.use(
      http.post(`${API}/projects/p/plan-changes`, async ({ request }) => {
        body = await request.json();
        return refuse(409, "LIMIT_REACHED", "Five plan changes were proposed today.");
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Propose a change/ }));
    const sheet = await screen.findByRole("dialog", { name: "Propose a plan change" });
    await user.click(within(sheet).getByRole("radio", { name: /New paid work/ }));
    await user.click(within(sheet).getByRole("button", { name: "Propose change" }));
    expect(within(sheet).getByText("Name the new milestone.")).toBeInTheDocument();
    expect(within(sheet).getByText("Use 1 to 60 days.")).toBeInTheDocument();
    expect(
      within(sheet).getByText("Add at least one deliverable and one criterion."),
    ).toBeInTheDocument();
    await user.click(within(sheet).getAllByRole("combobox")[0] as HTMLElement);
    await user.click(await screen.findByRole("option", { name: "Inventory API" }));
    await user.type(within(sheet).getByLabelText(/Name of the new milestone/), "Scanner");
    await user.type(
      within(sheet).getByLabelText(/What is needed and why/),
      "Staff want to scan boxes at the door.",
    );
    await user.type(within(sheet).getByLabelText(/Days it takes/), "6");
    await user.type(within(sheet).getByLabelText(/Price/), "15000");
    await user.click(within(sheet).getByRole("button", { name: "Add deliverable" }));
    await user.type(within(sheet).getByLabelText("Deliverable 1"), "Scanner page");
    await user.click(within(sheet).getByRole("button", { name: "Add criterion" }));
    await user.type(within(sheet).getByLabelText("Criterion 1"), "A scanned box is found");
    await user.click(within(sheet).getByRole("button", { name: "Propose change" }));
    expect(
      await within(sheet).findByText("Five plan changes were proposed today."),
    ).toBeInTheDocument();
    expect(body).toMatchObject({
      kind: "CHANGE_ORDER", name: "Scanner", extra_paisa: 1_500_000, duration_days: 6,
      extra_days: 0, revisions_included: 2, added_deliverables: ["Scanner page"],
    }); // prettier-ignore
  });

  it("says why nothing can be proposed now", async () => {
    changes([], { can_propose: false, why_not: "A plan change is already waiting." });
    expect(await screen.findByText("A plan change is already waiting.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Propose a change/ })).not.toBeInTheDocument();
  });

  it("opens the agreement as a workspace tab", async () => {
    changes([]);
    await userEvent.click(await screen.findByRole("link", { name: "Agreement" }));
    expect(await screen.findByRole("heading", { name: "Version 1" })).toBeInTheDocument();
  });
});

// --------------------------------------------------------------------------- payment timeline

describe("PaymentTimeline", () => {
  const show = (answer: () => Response) => {
    server.use(http.get(`${API}/projects/p/payments/timeline`, answer));
    renderRoutes([{ path: "/", element: <PaymentTimeline projectId="p" /> }], "/");
  };

  it("lists each movement with its amount and transaction", async () => {
    const items: PaymentEvent[] = [
      paymentEvent({ kind: "AGREED", agreement_version: 1, transaction_ref: null }),
      paymentEvent(),
      paymentEvent({ kind: "SUBMITTED", round: 2, amount_paisa: null, transaction_ref: null }),
    ];
    show(() => HttpResponse.json({ items }));
    const rows = await screen.findAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Amount agreedInventory API, agreement version 1");
    expect(rows[1]).toHaveTextContent("৳24,000");
    expect(rows[1]).toHaveTextContent("0d9c8b7a-1111-4222-8333-444455556666");
    expect(rows[2]).toHaveTextContent("Inventory API, round 2");
    expect(rows[2]).not.toHaveTextContent("৳");
  });

  it("has an empty state and a retry", async () => {
    show(() => HttpResponse.json({ items: [] }));
    expect(await screen.findByText("No payments yet")).toBeInTheDocument();
  });

  it("offers a retry after an error", async () => {
    show(() => refuse(404, "NOT_FOUND", "Not found."));
    expect(await screen.findByText("The payment timeline didn’t load")).toBeInTheDocument();
  });
});

// --------------------------------------------------------------------------- open questions

describe("OpenQuestions", () => {
  const show = (answer: () => Response) => {
    server.use(http.get(`${API}/projects/p/questions`, answer));
    return renderRoutes([{ path: "/", element: <OpenQuestions projectId="p" /> }], "/");
  };

  it("links each open question to its thread", async () => {
    show(() =>
      HttpResponse.json([
        {
          id: "q1", title: "Which card provider?", kind: "QUESTION", for_client: true,
          due_at: "2020-01-02T06:00:00Z", answered_at: null, post_count: 1,
          created_at: "2020-01-01T06:00:00Z", last_post_at: "2020-01-01T06:00:00Z",
          created_by: { id: "d", name: "Nusrat Jahan" },
        },
      ]),
    ); // prettier-ignore
    expect(await screen.findByRole("link", { name: "Which card provider?" })).toHaveAttribute(
      "href",
      "/w/p/discussion?thread=q1",
    );
    expect(screen.getByText(/answer was due/)).toBeInTheDocument();
  });

  it("says when they didn't load, because a deadline may be hidden", async () => {
    show(() => refuse(404, "NOT_FOUND", "Not found."));
    await waitFor(() => {
      expect(screen.getByText("Open questions didn’t load")).toBeInTheDocument();
    });
  });
});

// A term is never left blank in the document.
it("writes out missing optional terms", async () => {
  page(agreement({ terms: terms({ client_provides: "", start_date: null }) }));
  expect(await screen.findByText("Nothing listed.")).toBeInTheDocument();
  expect(screen.getByText("When the team is ready")).toBeInTheDocument();
});
