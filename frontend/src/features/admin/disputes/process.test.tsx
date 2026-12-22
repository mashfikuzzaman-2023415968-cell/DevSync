/** An admin's work on a case in the five stages (§25.6.3, §25.6.7; D382, D383, D385, D391):
 * taking it with the no-conflict statement, stepping back, a question, a referral, a misconduct
 * case, assigning, notes, closing; the decision record with all nine checks, a template that only
 * fills in text, a preview and a step-up; an appeal's record; the overview and the appeals. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import type { AdminDisputeDetail } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { agreement } from "@/test/agreement";
import {
  CASE,
  NO_APPEALS,
  OVERVIEW,
  PREVIEW,
  adminCase,
  adminProcess,
  appeal,
  decision,
  offer,
} from "@/test/disputes";
import { renderRoutes } from "@/test/render";
import { FACTORS } from "@/features/sanctions/labels";
import { server } from "@/test/server";
import { DisputeCasePage, DisputeQueue } from "./AdminDisputes";

const API = "https://testserver/api/v1";
const AT = `/admin/disputes/${CASE}`;
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "r" } }, { status });
const TEMPLATE = {
  key: "work_fails_requirements",
  situation: "The work doesn’t meet the agreement",
  finding: "The submitted work does not meet the acceptance criteria.",
  decision: "The developer makes the listed revisions.",
  reason: "The agreement makes acceptance depend on these criteria, word for word.",
};

beforeEach(() => {
  server.use(
    http.get("*/api/v1/auth/csrf", () => {
      document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
      return new HttpResponse(null, { status: 204 });
    }),
    http.get(`${API}/admin/decision-templates`, () => HttpResponse.json({ items: [TEMPLATE] })),
    http.get(`${API}/projects/p/agreement`, () => HttpResponse.json(agreement())),
  );
});

function show(c: AdminDisputeDetail, answers: Record<string, () => Response> = {}) {
  const sent: { path: string; body: Record<string, unknown>; key: string | null }[] = [];
  server.use(
    http.get(`${API}${AT}`, () => HttpResponse.json(c)),
    http.post(`${API}/*`, async ({ request }) => {
      const path = new URL(request.url).pathname.replace("/api/v1", "");
      const text = await request.text();
      sent.push({
        path,
        body: JSON.parse(text || "{}") as Record<string, unknown>,
        key: request.headers.get("Idempotency-Key"),
      });
      return answers[path]?.() ?? HttpResponse.json(c);
    }),
  );
  renderRoutes(
    [
      {
        path: "/admin/disputes/:disputeId",
        element: (
          <>
            <DisputeCasePage />
            <Toaster />
          </>
        ),
      },
    ],
    AT,
  );
  return sent;
}
type User = ReturnType<typeof userEvent.setup>;
async function choose(user: User, box: HTMLElement, option: RegExp | string) {
  await user.click(box);
  await user.click(await screen.findByRole("option", { name: option }));
}

describe("handling a case", () => {
  const free = (over = {}) =>
    adminCase({
      can_decide: false,
      cannot_decide_reason: "Take the case before you decide it.",
      process: adminProcess({
        assigned_to: null, assigned_to_me: false, can_claim: true, can_investigate: false,
        can_decide_now: false, ...over,
      }),
    }); // prettier-ignore

  it("takes a case only with the no-conflict statement", async () => {
    const user = userEvent.setup();
    const sent = show(free(), {
      [`${AT}/claim`]: () => refuse(403, "CONFLICT_OF_INTEREST", "You worked on this project."),
    });
    expect(await screen.findByText("Nobody is handling this case yet.")).toBeInTheDocument();
    expect(screen.getByText("Take the case before you decide it.")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Decide" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Take this case" }));
    const form = within(await screen.findByRole("dialog"));
    const take = form.getByRole("button", { name: "Take this case" });
    expect(take).toBeDisabled();
    await user.click(form.getByRole("checkbox", { name: /no personal relationship/ }));
    await user.click(take);
    expect(await form.findByText("You worked on this project.")).toBeInTheDocument();
    expect(sent[0]).toMatchObject({ path: `${AT}/claim`, body: { no_conflict: true } });
  });

  it("says why an admin with a link to the case can’t take it", async () => {
    show(free({ can_claim: false, conflict: "You are part of this dispute." }));
    expect(await screen.findByText("You are part of this dispute.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Take this case" })).toBeNull();
  });

  it("lets a senior admin assign it to someone without a part in it", async () => {
    const user = userEvent.setup();
    const sent = show(
      free({
        can_claim: false,
        can_assign: true,
        eligible_admins: [{ user_id: "ad2", name: "Tareq Aziz", senior: true }],
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Assign the case" }));
    const form = within(await screen.findByRole("dialog"));
    await choose(user, form.getByRole("combobox", { name: /Admin/ }), "Tareq Aziz (senior)");
    await user.click(form.getByRole("button", { name: "Assign case" }));
    expect(await screen.findByText("Case assigned")).toBeInTheDocument();
    expect(sent[0]).toMatchObject({ path: `${AT}/assign`, body: { admin_id: "ad2" } });
  });

  it("asks a question, refers the case and steps back, each with its text", async () => {
    const user = userEvent.setup();
    const sent = show(adminCase());
    await user.click(await screen.findByRole("button", { name: "Ask a question" }));
    let form = within(await screen.findByRole("dialog"));
    await choose(user, form.getByRole("combobox", { name: /To/ }), "Arif Hossain");
    await user.type(form.getByRole("textbox", { name: /Question/ }), "When?");
    expect(form.getByRole("button", { name: "Send question" })).toBeDisabled();
    await user.type(form.getByRole("textbox", { name: /Question/ }), " And in which round was it?");
    await user.click(form.getByRole("button", { name: "Send question" }));
    expect(await screen.findByText("Question sent")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Refer to a senior admin" }));
    form = within(await screen.findByRole("dialog"));
    await user.type(form.getByRole("textbox"), "The amounts are high and the terms unclear.");
    await user.click(form.getByRole("button", { name: "Refer case" }));
    expect(await screen.findByText("Case referred")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Step back from this case" }));
    form = within(await screen.findByRole("dialog"));
    await user.type(form.getByRole("textbox"), "I know one of the parties from work.");
    await user.click(form.getByRole("button", { name: "Step back" }));
    expect(await screen.findByText("You stepped back")).toBeInTheDocument();
    expect(sent.map((s) => [s.path, s.body])).toEqual([
      [`${AT}/info-requests`, { addressed_to: "a", question: "When? And in which round was it?" }],
      [`${AT}/senior-review`, { reason: "The amounts are high and the terms unclear." }],
      [`${AT}/recuse`, { reason: "I know one of the parties from work." }],
    ]);
  });

  it("opens a misconduct case about one item", async () => {
    const user = userEvent.setup();
    const sent = show(adminCase());
    await user.click(await screen.findByRole("button", { name: "Open a misconduct case" }));
    const form = within(await screen.findByRole("dialog"));
    await choose(user, form.getByRole("combobox", { name: /Who submitted it/ }), "Rahim Uddin");
    await choose(user, form.getByRole("combobox", { name: /Item/ }), /Submissions and files/);
    await user.type(
      form.getByRole("textbox", { name: /What makes it doubtful/ }),
      "The file’s date is after the submission it is said to prove.",
    );
    await user.click(form.getByRole("button", { name: "Open misconduct case" }));
    expect(await screen.findByText("Misconduct case opened")).toBeInTheDocument();
    expect(sent[0]).toMatchObject({
      path: `${AT}/escalate-misconduct`,
      body: { respondent_id: "c", item: { kind: "SNAPSHOT", ref: "SUBMISSIONS", note: "" } },
    });
  });

  it("asks no question before the investigation, and writes private notes", async () => {
    const user = userEvent.setup();
    const sent = show(
      adminCase({
        status: "EVIDENCE",
        process: adminProcess({
          can_decide_now: false,
          notes: [{ id: "n1", author: "Farhana Islam", body: "Check round 2.", created_at: "2026-12-21T04:00:00Z" }],
          assignments: [{ admin: "Farhana Islam", action: "CLAIMED", reason: null, at: "2026-12-21T04:00:00Z" }],
        }),
      }),
    ); // prettier-ignore
    await user.click(await screen.findByRole("tab", { name: "Notes (1)" }));
    expect(screen.queryByRole("button", { name: "Ask a question" })).toBeNull();
    expect(screen.getByText("Check round 2.")).toBeInTheDocument();
    expect(screen.getByText(/took the case/)).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "New note" }), "Compare the dates.");
    await user.click(screen.getByRole("button", { name: "Add note" }));
    expect(await screen.findByText("Note added")).toBeInTheDocument();
    expect(sent[0]).toMatchObject({ path: `${AT}/notes`, body: { body: "Compare the dates." } });
  });

  it("says when a decision will be carried out and what stops the case from closing", async () => {
    show(
      adminCase({
        status: "APPEAL_WINDOW",
        can_decide: false,
        process: adminProcess({
          can_decide_now: false, can_investigate: false, waiting_to_run: true,
          held_until: "2026-12-28T04:00:00Z", closing_blocked_by: ["the time to appeal"],
          decisions: [decision({ decided_by: "Farhana Islam" })], linked_cases: ["l1"],
          offers: [offer({ status: "DECLINED" })],
        }),
      }),
    ); // prettier-ignore
    const user = userEvent.setup();
    expect(await screen.findByText(/carried out on 28 Dec 2026/)).toBeInTheDocument();
    expect(screen.getByText("Can’t be closed yet: the time to appeal.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the linked case" })).toHaveAttribute(
      "href",
      "/admin/disputes/l1",
    );
    await user.click(screen.getByRole("tab", { name: "Decisions (1)" }));
    expect(screen.getByText(/by Farhana Islam/)).toBeInTheDocument();
    expect(screen.getByText("Inventory API: The stock screens")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Offers and questions (1)" }));
    expect(screen.getByText("Release part, refund the rest, declined")).toBeInTheDocument();
    expect(screen.getByText("No questions were asked.")).toBeInTheDocument();
  });

  it("closes a finished case with a note", async () => {
    const user = userEvent.setup();
    const sent = show(
      adminCase({
        status: "RESOLVED",
        can_decide: false,
        process: adminProcess({ can_decide_now: false, can_investigate: false, can_close: true }),
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Close the case" }));
    const form = within(await screen.findByRole("dialog"));
    await user.type(form.getByRole("textbox"), "Carried out.");
    await user.click(form.getByRole("button", { name: "Close case" }));
    expect(await screen.findByText("Case closed")).toBeInTheDocument();
    expect(sent[0]).toMatchObject({ path: `${AT}/close`, body: { note: "Carried out." } });
  });
});

/** Everything the record needs except its outcome. */
async function fillRecord(user: User) {
  for (const box of within(screen.getByRole("group", { name: "I have reviewed" })).getAllByRole("checkbox")) await user.click(box); // prettier-ignore
  await choose(
    user,
    screen.getByRole("combobox", { name: /Records this rests on/ }),
    /Submissions/,
  );
  await choose(
    user,
    screen.getByRole("combobox", { name: /Policy sections/ }),
    "6.3 Partial delivery",
  );
  await choose(user, screen.getByRole("combobox", { name: /template/ }), TEMPLATE.situation);
  await user.click(screen.getByRole("radio", { name: "The developer" }));
}
const RECORD = {
  template_key: TEMPLATE.key,
  summary: TEMPLATE.decision,
  findings: TEMPLATE.finding,
  explanation: TEMPLATE.reason,
  terms_cited: [],
  evidence_considered: [{ kind: "SNAPSHOT", ref: "SUBMISSIONS", note: "" }],
  policy_sections: ["6.3"],
  finding_against: "DEVELOPER",
  finding_subjects: ["a"],
};

const MEASURE = {
  id: "s1",
  name: "Arif Hossain",
  kind: "SUSPENSION" as const,
  scopes: [],
  ends_at: "2026-12-28T06:00:00Z",
  status: "ACTIVE" as const,
  protective: false,
};

describe("sanctions in a decision (D386)", () => {
  it("are given to the person the finding is about, and sent with the record", async () => {
    const user = userEvent.setup();
    const sent = show(adminCase(), {
      [`${AT}/decision/preview`]: () => HttpResponse.json(PREVIEW),
    });
    await user.click(await screen.findByRole("button", { name: "Write the decision" }));
    await user.click(screen.getByRole("radio", { name: "Release part, refund the rest" }));
    await screen.findByRole("combobox", { name: /template/ });
    expect(screen.queryByRole("checkbox", { name: /Issue a sanction/ })).toBeNull();
    await fillRecord(user);
    await user.click(screen.getByRole("checkbox", { name: "Issue a sanction for Arif Hossain" }));
    expect(screen.queryByRole("radio", { name: /^Ban/ })).toBeNull(); // not a senior admin
    expect(screen.getByText(/Still needed: Arif Hossain’s sanction/)).toBeInTheDocument();
    const reason = screen.getByRole("textbox", { name: /Reason for the sanction/ });
    await user.click(reason);
    await user.paste("Two threats in the project chat on 14 December, after a warning.");
    await choose(
      user,
      screen.getByRole("combobox", { name: /Policy sections it rests on/ }),
      "9.4 Decisions",
    );
    for (const label of FACTORS.map(([, words]) => words)) {
      await user.click(screen.getByRole("textbox", { name: label }));
      await user.paste("Weighed");
    }
    await user.click(screen.getByRole("button", { name: "Preview the effect" }));
    await screen.findByText("Escrow of “Inventory API”");
    await user.click(screen.getByRole("button", { name: "Decide" }));
    expect(await screen.findByText("Dispute decided")).toBeInTheDocument();
    expect(sent.at(-1)?.body.sanctions).toEqual([
      {
        user_id: "a",
        kind: "FORMAL_WARNING",
        scopes: [],
        days: null,
        reason: "Two threats in the project chat on 14 December, after a warning.",
        policy_sections: ["9.4"],
        factors: Object.fromEntries(FACTORS.map(([k]) => [k, "Weighed"])),
      },
    ]);
  });

  it("can be all that an appeal changes", async () => {
    const user = userEvent.setup();
    const sent = show(
      adminCase({
        status: "APPEALED",
        process: adminProcess({
          decisions: [decision({ sanctions: [MEASURE], decided_by: "Farhana Islam" })],
          sanctions: [MEASURE],
          appeals: [appeal({ id: "ap1", status: "UNDER_REVIEW" })],
          can_decide_now: false,
          can_investigate: false,
          can_decide_appeal: true,
        }),
      }),
    );
    expect(await screen.findByText(/Sanction for Arif Hossain: Suspension/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Decide the appeal" }));
    expect(screen.getByText("The sanctions of the decision stay.")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Changed" }));
    await screen.findByRole("combobox", { name: /template/ });
    await fillRecord(user);
    await user.click(screen.getByRole("checkbox", { name: /Keep the outcome/ }));
    expect(screen.getByText(/the sanction that changes/)).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "End Arif Hossain’s suspension" }));
    await user.click(screen.getByRole("button", { name: "Decide appeal" }));
    expect(await screen.findByText("Appeal decided")).toBeInTheDocument();
    const body = sent.at(-1)?.body;
    expect(body).toMatchObject({ result: "MODIFIED", overturn_sanctions: ["s1"], sanctions: [] });
    expect(body).not.toHaveProperty("outcome");
  });
});

describe("the decision record", () => {
  it("needs every part, keeps the draft between tabs, and decides after a step-up", async () => {
    const user = userEvent.setup();
    let calls = 0;
    const sent = show(adminCase(), {
      [`${AT}/decision/preview`]: () => HttpResponse.json(PREVIEW),
      [`${AT}/decision`]: () => {
        calls += 1;
        if (calls === 1) return refuse(409, "PREVIEW_STALE", "x");
        if (calls === 2) return refuse(403, "STEP_UP_REQUIRED", "x");
        return HttpResponse.json(adminCase());
      },
      "/auth/step-up": () => new HttpResponse(null, { status: 204 }),
    });
    await user.click(await screen.findByRole("button", { name: "Write the decision" }));
    expect(screen.getByText(/Still needed: all nine checks, the records/)).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Release part, refund the rest" }));
    expect(screen.getByText("৳11,400 to the team, ৳11,400 back to the client.")).toBeVisible();
    await screen.findByRole("combobox", { name: /template/ });
    await fillRecord(user);
    // A template fills in the three texts and nothing else.
    expect(screen.getByRole("textbox", { name: /Findings/ })).toHaveValue(TEMPLATE.finding);
    expect(screen.queryByText(/Still needed/)).toBeNull();
    const decide = () => screen.getByRole("button", { name: "Decide" });
    expect(decide()).toBeDisabled(); // not previewed yet
    await user.click(screen.getByRole("tab", { name: "Evidence" }));
    await user.click(screen.getByRole("tab", { name: "Decide" }));
    expect(screen.getByRole("textbox", { name: /Findings/ })).toHaveValue(TEMPLATE.finding);

    await user.click(screen.getByRole("button", { name: "Preview the effect" }));
    await screen.findByText("Escrow of “Inventory API”");
    await user.click(decide());
    expect(await screen.findByText(/Preview it again before confirming/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Preview the effect" }));
    await screen.findByText("Escrow of “Inventory API”");
    await user.click(decide());
    const confirm = await screen.findByRole("button", { name: "Confirm and decide" });
    expect(confirm).toBeDisabled();
    await user.click(screen.getByRole("textbox", { name: /Authenticator code|Digit 1/ }));
    await user.keyboard("123456");
    await user.click(confirm);
    expect(await screen.findByText("Dispute decided")).toBeInTheDocument();
    const decisions = sent.filter((s) => s.path === `${AT}/decision`);
    expect(decisions[2]?.body).toMatchObject({
      ...RECORD,
      outcome: { kind: "PARTIAL", release_bp: 5000 },
      preview_hash: PREVIEW.preview_hash,
      checklist: { agreement: true, reasoning: true },
    });
    expect(Object.keys(decisions[2]?.body.checklist as object)).toHaveLength(9);
    expect(decisions[1]?.key).toBe(decisions[2]?.key);
  }, 20_000);

  it("shows the server’s refusal", async () => {
    const user = userEvent.setup();
    show(adminCase({ allowed_outcomes: ["REFUND"] }), {
      [`${AT}/decision/preview`]: () => HttpResponse.json({ ...PREVIEW, postings: [] }),
      [`${AT}/decision`]: () => refuse(403, "CONFLICT_OF_INTEREST", "Another admin handles it."),
    });
    await user.click(await screen.findByRole("button", { name: "Write the decision" }));
    await fillRecord(user);
    await user.click(screen.getByRole("button", { name: "Preview the effect" }));
    expect(await screen.findByText("No money moves.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Decide" }));
    expect(await screen.findByText("Another admin handles it.")).toBeInTheDocument();
  }, 20_000);
});

describe("deciding an appeal", () => {
  const appealed = (over = {}) =>
    adminCase({
      status: "APPEALED",
      can_decide: false,
      process: adminProcess({
        can_decide_now: false, can_investigate: false, you_are_senior: true,
        decisions: [decision()], ...over,
      }),
    }); // prettier-ignore

  it("takes an appeal with the same statement", async () => {
    const user = userEvent.setup();
    const sent = show(appealed({ can_claim_appeal: true, appeals: [appeal({ mine: false })] }));
    await user.click(await screen.findByRole("button", { name: "Take this appeal" }));
    const form = within(await screen.findByRole("dialog"));
    await user.click(form.getByRole("checkbox"));
    await user.click(form.getByRole("button", { name: "Take this appeal" }));
    expect(await screen.findByText("You are handling this appeal")).toBeInTheDocument();
    expect(sent[0]?.path).toBe("/admin/appeals/ap1/claim");
  });

  it("confirms without an outcome, and asks for one to change the decision", async () => {
    const user = userEvent.setup();
    const sent = show(
      appealed({
        can_decide_appeal: true,
        appeals: [appeal({ mine: false, status: "UNDER_REVIEW" })],
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Decide the appeal" }));
    expect(screen.queryByRole("button", { name: "Preview the effect" })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Changed" }));
    expect(screen.getByRole("group", { name: "New outcome" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Preview the effect" })).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Confirmed" }));
    await fillRecord(user);
    await user.click(screen.getByRole("button", { name: "Decide appeal" }));
    expect(await screen.findByText("Appeal decided")).toBeInTheDocument();
    const body = sent.at(-1)?.body;
    expect(sent.at(-1)?.path).toBe("/admin/appeals/ap1/decision");
    expect(body).toMatchObject({ ...RECORD, result: "CONFIRMED" });
    expect(body).not.toHaveProperty("outcome");
  }, 20_000);

  it("can’t send a case back twice", async () => {
    const user = userEvent.setup();
    show(
      appealed({
        can_decide_appeal: true,
        final_decision: true,
        appeals: [appeal({ status: "UNDER_REVIEW" })],
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Decide the appeal" }));
    expect(screen.queryByRole("radio", { name: /Sent back/ })).toBeNull();
  });
});

describe("the dispute dashboard", () => {
  const queue = () =>
    renderRoutes([{ path: "/admin/disputes", element: <DisputeQueue /> }], "/admin/disputes");
  const cases = http.get(`${API}/admin/disputes`, () =>
    HttpResponse.json({ items: [], total: 0, next_cursor: null }),
  );

  it("counts what waits, each count opening its queue, and lists the appeals", async () => {
    server.use(
      cases,
      http.get(`${API}/admin/retention/upcoming`, () => HttpResponse.json({ years: 5, items: [] })),
      http.get(`${API}/admin/disputes/overview`, () => HttpResponse.json(OVERVIEW)),
      http.get(`${API}/admin/retention/upcoming`, () => HttpResponse.json({ years: 5, items: [] })),
      http.get(`${API}/admin/appeals`, () =>
        HttpResponse.json({
          items: [
            { id: "ap1", dispute_id: CASE, project_title: "Inventory dashboard", category: "SCOPE",
              appellant: "Rahim Uddin", status: "FILED", reviewer: null, amount_paisa: 2_280_000,
              conflict: "You decided this case.", created_at: "2026-12-21T04:00:00Z" },
          ],
          next_cursor: null, total: 1,
        }),
      ),
    ); // prettier-ignore
    queue();
    expect(await screen.findByRole("link", { name: "Overdue: 1" })).toHaveAttribute(
      "href",
      "/admin/disputes?show=OVERDUE",
    );
    expect(screen.getByText(/average 6.3 days, median No data yet/)).toBeInTheDocument();
    const row = await screen.findByRole("link", {
      name: "Open the appeal by Rahim Uddin on Inventory dashboard",
    });
    expect(row).toHaveAttribute("href", AT);
    expect(within(row).getByText("You decided this case.")).toBeInTheDocument();
    expect(within(row).getByText("Nobody yet")).toBeInTheDocument();
  });

  it("retries each part on its own", async () => {
    const user = userEvent.setup();
    let broken = true;
    server.use(
      cases,
      http.get(`${API}/admin/retention/upcoming`, () => HttpResponse.json({ years: 5, items: [] })),
      http.get(`${API}/admin/disputes/overview`, () =>
        broken ? refuse(500, "INTERNAL_ERROR", "x") : HttpResponse.json(OVERVIEW),
      ),
      http.get(`${API}/admin/appeals`, () =>
        broken ? refuse(500, "INTERNAL_ERROR", "x") : HttpResponse.json(NO_APPEALS),
      ),
    );
    queue();
    expect(await screen.findByText("The appeals didn’t load")).toBeInTheDocument();
    expect(await screen.findByText("No disputes")).toBeInTheDocument();
    broken = false;
    for (const b of screen.getAllByRole("button", { name: "Try again" })) await user.click(b);
    expect(await screen.findByRole("link", { name: "Open: 4" })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText("The appeals didn’t load")).toBeNull();
    });
  });
});
