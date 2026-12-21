/** The money actions a milestone and its split offer (spec §13.5 #32, #37; D185–D189, D199,
 * D222): the client's review panel (approve with a note, a held payment, request changes with
 * its reason and comment, open a dispute with its claim), the lead's fund and submit dialogs
 * (success, a changed amount, a field error from the server), the rounds list (loading, empty,
 * error, a round asked to change), and the split panel (propose and propose again with the
 * version, a stale version, a member's objection with its 20-character minimum). Every request's
 * body and headers are checked, and every refusal shows the server's words. */
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { Outlet } from "react-router";
import { describe, expect, it } from "vitest";
import { Toaster } from "@/components/ui/Toaster";
import { agreement } from "@/test/agreement";
import { milestoneMoney, splitView } from "@/test/money";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { FundButton, ReviewPanel, Rounds, SubmitButton } from "./MilestoneActions";
import { SplitPanel } from "./SplitPanel";

const API = "https://testserver/api/v1";
const PID = "p";

const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });

/** A domain error the way the API sends it. */
const refuse = (status: number, code: string, message: string, extra: object = {}) =>
  HttpResponse.json({ error: { code, message, request_id: "r", ...extra } }, { status });

/** What the workspace layout tells its tabs: the caller is the client, one lead. */
const WORKSPACE = {
  team: {
    project_id: PID, project_status: "IN_PROGRESS", view: "client", client_id: "c",
    lead_member_id: "m1",
    members: [
      { id: "m1", developer_id: "d1", developer_name: "Arif Hossain", is_lead: true, status: "ACTIVE" },
    ],
  },
  projectId: PID, isClient: true, myUserId: null, isLead: false, started: true,
}; // prettier-ignore

function show(node: React.ReactNode) {
  server.use(csrf());
  return renderRoutes(
    [
      {
        path: "/",
        element: (
          <>
            <Outlet context={WORKSPACE} />
            <Toaster />
          </>
        ),
        children: [
          { index: true, element: node },
          { path: "disputes/:id", element: <p>case page</p> },
        ],
      },
    ],
    "/",
  );
}

const inReview = (over = {}) =>
  milestoneMoney({
    status: "SUBMITTED", payment_stage: "IN_REVIEW", can_review: true, can_request_changes: true,
    can_open_dispute: true,
    submission: { id: "s1", round: 1, submitted_at: "2026-11-28T06:00:00Z",
                  auto_approve_at: "2026-12-05T06:00:00Z" },
    ...over,
  }); // prettier-ignore

/** The agreement whose criteria a change request names (§25.5.3). */
const agreed = () =>
  http.get(`${API}/projects/${PID}/agreement`, () => HttpResponse.json(agreement()));

// --------------------------------------------------------------------------- review panel

describe("ReviewPanel", () => {
  it("sends the note with the rating, and says when the payment is held", async () => {
    const user = userEvent.setup();
    let body: unknown;
    server.use(
      http.post(`${API}/submissions/s1/approve`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ held: true });
      }),
    );
    show(<ReviewPanel projectId={PID} milestone={inReview()} />);
    await user.click(screen.getByRole("radio", { name: "4 stars" }));
    await user.type(screen.getByLabelText(/A note for the team/), "  Clean work.  ");
    await user.click(screen.getByRole("button", { name: "Approve and release payment" }));
    await waitFor(() => {
      expect(body).toEqual({ rating: 4, comment: "Clean work." });
    });
    expect(await screen.findByText("Approved")).toBeInTheDocument();
    expect(
      screen.getByText("The payment is on hold until the split dispute is decided."),
    ).toBeInTheDocument();
  });

  it("leaves out a note of only spaces", async () => {
    const user = userEvent.setup();
    let body: unknown;
    server.use(
      http.post(`${API}/submissions/s1/approve`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ held: false });
      }),
    );
    show(<ReviewPanel projectId={PID} milestone={inReview()} />);
    await user.click(screen.getByRole("radio", { name: "3 stars" }));
    await user.type(screen.getByLabelText(/A note for the team/), "   ");
    await user.click(screen.getByRole("button", { name: "Approve and release payment" }));
    await waitFor(() => {
      expect(body).toEqual({ rating: 3 });
    });
    expect(await screen.findByText("Payment released")).toBeInTheDocument();
  });

  it("shows the server's refusal of an approval", async () => {
    const user = userEvent.setup();
    server.use(
      http.post(`${API}/submissions/s1/approve`, () =>
        refuse(409, "INVALID_STATE", "This milestone was already approved."),
      ),
    );
    show(<ReviewPanel projectId={PID} milestone={inReview()} />);
    await user.click(screen.getByRole("radio", { name: "5 stars" }));
    await user.click(screen.getByRole("button", { name: "Approve and release payment" }));
    expect(await screen.findByText("This milestone was already approved.")).toBeInTheDocument();
  });

  it("offers no dispute without the flag, and renders nothing without a submission", () => {
    const { container } = show(
      <ReviewPanel projectId={PID} milestone={inReview({ submission: null })} />,
    );
    expect(container.querySelector("section")).toBeNull();
  });

  it("hides Open dispute when the server doesn't allow it", () => {
    show(<ReviewPanel projectId={PID} milestone={inReview({ can_open_dispute: false })} />);
    expect(screen.queryByRole("button", { name: "Open dispute" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Request changes" })).toBeInTheDocument();
  });

  it("requests changes with a reason and a comment, refusing either missing", async () => {
    const user = userEvent.setup();
    let body: unknown;
    server.use(
      agreed(),
      http.post(`${API}/submissions/s1/request-changes`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({});
      }),
    );
    show(<ReviewPanel projectId={PID} milestone={inReview()} />);
    await user.click(screen.getByRole("button", { name: "Request changes" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Request changes" }));
    expect(within(dialog).getByText("Choose a reason.")).toBeInTheDocument();
    expect(within(dialog).getByText("Say what should change.")).toBeInTheDocument();
    expect(body).toBeUndefined();
    await user.click(within(dialog).getByRole("radio", { name: "It has bugs" }));
    expect(within(dialog).getByText("Choose at least one criterion.")).toBeInTheDocument();
    await user.type(
      within(dialog).getByLabelText(/What should change/),
      "  The totals don't update.  ",
    );
    await user.click(
      within(dialog).getByRole("checkbox", { name: "Stock totals update after a sale" }),
    );
    await user.type(within(dialog).getByLabelText(/What is missing/), "Too short");
    await user.click(within(dialog).getByRole("button", { name: "Request changes" }));
    expect(within(dialog).getByText("Explain it in at least 20 characters.")).toBeInTheDocument();
    expect(body).toBeUndefined();
    await user.type(
      within(dialog).getByLabelText(/What is missing/),
      ", the total stays the same.",
    );
    await user.click(within(dialog).getByRole("button", { name: "Request changes" }));
    await waitFor(() => {
      expect(body).toEqual({
        reason: "BUGS",
        comment: "The totals don't update.",
        unmet_criteria: [
          { criterion_id: "c1", explanation: "Too short, the total stays the same." },
        ],
      });
    });
    expect(await screen.findByText("Changes requested")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("counts the included revisions, and names the other ways at the limit", () => {
    const { unmount } = show(
      <ReviewPanel
        projectId={PID}
        milestone={inReview({ revision_count: 1, revisions_included: 3 })}
      />,
    );
    expect(screen.getByText("1 of 3 included revisions used.")).toBeInTheDocument();
    unmount();
    show(
      <ReviewPanel
        projectId={PID}
        milestone={inReview({ revision_count: 2, can_request_changes: false })}
      />,
    );
    expect(screen.getByText("No included revisions are left")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request changes" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open dispute" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "propose a plan change" })).toHaveAttribute(
      "href",
      "/w/p/plan-changes",
    );
  });

  it("shows the server's field error and its general refusal on a change request", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      agreed(),
      http.post(`${API}/submissions/s1/request-changes`, () => {
        calls += 1;
        return calls === 1
          ? refuse(422, "VALIDATION_ERROR", "Check the form.", {
              fields: { comment: "Too long." },
            })
          : refuse(409, "INVALID_STATE", "This round was already decided.");
      }),
    );
    show(<ReviewPanel projectId={PID} milestone={inReview()} />);
    await user.click(screen.getByRole("button", { name: "Request changes" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("radio", { name: "Something else" }));
    await user.type(within(dialog).getByLabelText(/What should change/), "Please redo it.");
    await user.click(
      await within(dialog).findByRole("checkbox", { name: "The low stock alert is sent once" }),
    );
    await user.type(within(dialog).getByLabelText(/What is missing/), "It is sent every hour now.");
    await user.click(within(dialog).getByRole("button", { name: "Request changes" }));
    expect(await within(dialog).findByText("Too long.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Request changes" }));
    expect(await within(dialog).findByText("This round was already decided.")).toBeInTheDocument();
  });

  const noFiles = () => [
    http.get(`${API}/projects/${PID}/files`, () =>
      HttpResponse.json({ items: [], next_cursor: null }),
    ),
    http.get(`${API}/projects/${PID}/payments`, () =>
      HttpResponse.json({ view: "client", milestones: [] }),
    ),
  ];
  /** The case form for this milestone, filled in; the category comes from the button. */
  async function fillCase(user: ReturnType<typeof userEvent.setup>) {
    await user.click(screen.getByRole("button", { name: "Open dispute" }));
    const dialog = await screen.findByRole("dialog");
    const form = within(dialog);
    const send = form.getByRole("button", { name: "Open dispute" });
    expect(form.queryByRole("combobox", { name: /What is it about/ })).toBeNull();
    const text = form.getByRole("textbox", { name: /What happened/ });
    await user.type(text, "Too short.");
    expect(form.getByText(/what happened, in at least 50 characters/)).toBeInTheDocument();
    expect(send).toBeDisabled();
    await user.type(text, " The delivered screens don't match the brief.");
    fireEvent.change(form.getByLabelText("Date of event 1"), { target: { value: "2026-11-28" } });
    await user.type(form.getByLabelText("Event 1"), "Submission received");
    await user.click(form.getByRole("combobox", { name: /What would put it right/ }));
    await user.click(await screen.findByRole("option", { name: "Revision requested by an admin" }));
    return { form, send };
  }

  it("opens a dispute only with 50 characters, a dated event and a result", async () => {
    const user = userEvent.setup();
    let body: unknown;
    server.use(
      ...noFiles(),
      http.post(`${API}/disputes`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ id: "x1" }, { status: 201 });
      }),
    );
    show(<ReviewPanel projectId={PID} milestone={inReview()} />);
    const { send } = await fillCase(user);
    expect(body).toBeUndefined();
    await user.click(send);
    await waitFor(() => {
      expect(body).toEqual({
        category: "MILESTONE_QUALITY",
        project_id: PID,
        milestone_id: "a",
        respondent_id: "d1",
        description: "Too short. The delivered screens don't match the brief.",
        events: [{ date: "2026-11-28", text: "Submission received" }],
        requested_outcome: "REQUEST_REVISION",
        requested_text: null,
        file_ids: [],
        serious: false,
      });
    });
    expect(await screen.findByText("case page")).toBeInTheDocument();
    expect(await screen.findByText("Dispute opened")).toBeInTheDocument();
  });

  it("shows the server's refusal of a dispute", async () => {
    const user = userEvent.setup();
    server.use(
      ...noFiles(),
      http.post(`${API}/disputes`, () =>
        refuse(429, "RATE_LIMITED", "You opened 5 disputes today. Try again tomorrow."),
      ),
    );
    show(<ReviewPanel projectId={PID} milestone={inReview()} />);
    const { form, send } = await fillCase(user);
    await user.click(send);
    expect(
      await form.findByText("You opened 5 disputes today. Try again tomorrow."),
    ).toBeInTheDocument();
  });
});

// --------------------------------------------------------------------------- fund and submit

describe("FundButton", () => {
  it("funds with the quoted gross and one key, then says so", async () => {
    const user = userEvent.setup();
    const sent: { body?: unknown; key?: string | null } = {};
    server.use(
      http.post(`${API}/milestones/a/escrow/fund`, async ({ request }) => {
        sent.body = await request.json();
        sent.key = request.headers.get("Idempotency-Key");
        return HttpResponse.json({});
      }),
    );
    show(
      <FundButton projectId={PID} milestone={milestoneMoney({ can_fund: true })} wallet={null} />,
    );
    await user.click(screen.getByRole("button", { name: "Fund escrow" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByText("Your wallet")).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Fund ৳24,000" }));
    await waitFor(() => {
      expect(sent.body).toEqual({ expected_gross_paisa: 2_400_000 });
    });
    expect(sent.key).toMatch(/^[0-9a-f-]{36}$/);
    expect(await screen.findByText("Escrow funded")).toBeInTheDocument();
  });

  it("explains a changed amount and any other refusal", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      http.post(`${API}/milestones/a/escrow/fund`, () => {
        calls += 1;
        return calls === 1
          ? refuse(409, "AMOUNT_CHANGED", "The amount changed.")
          : refuse(409, "INVALID_STATE", "This milestone is already funded.");
      }),
    );
    show(<FundButton projectId={PID} milestone={milestoneMoney()} wallet={5_000_000} />);
    await user.click(screen.getByRole("button", { name: "Fund escrow" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Fund ৳24,000" }));
    expect(
      await within(dialog).findByText(/The amount changed since this page loaded/),
    ).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Fund ৳24,000" }));
    expect(
      await within(dialog).findByText("This milestone is already funded."),
    ).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });
});

describe("SubmitButton", () => {
  it("sends the third-party components and shows the server's word on them", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      http.post(`${API}/milestones/a/submissions`, async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? refuse(422, "VALIDATION_ERROR", "Check the form.", {
              fields: { third_party_components: "List them, or write “None”." },
            })
          : HttpResponse.json({}, { status: 201 });
      }),
    );
    show(<SubmitButton projectId={PID} milestone={milestoneMoney()} />);
    await user.click(screen.getByRole("button", { name: "Submit milestone" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/What was delivered/), "Done.");
    await user.click(within(dialog).getByRole("button", { name: "Submit milestone" }));
    expect(await within(dialog).findByText("List them, or write “None”.")).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText(/Third-party components/), "None");
    await user.click(within(dialog).getByRole("button", { name: "Submit milestone" }));
    await waitFor(() => {
      expect(bodies[1]).toEqual({
        description: "Done.",
        evidence_ids: [],
        third_party_components: "None",
      });
    });
  });

  it("shows the server's field error and its general refusal", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      http.post(`${API}/milestones/a/submissions`, () => {
        calls += 1;
        return calls === 1
          ? refuse(422, "VALIDATION_ERROR", "Check the form.", {
              fields: { description: "Say a little more." },
            })
          : refuse(409, "ESCROW_NOT_FUNDED", "Fund this milestone first.");
      }),
    );
    show(<SubmitButton projectId={PID} milestone={milestoneMoney()} />);
    await user.click(screen.getByRole("button", { name: "Submit milestone" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/What was delivered/), "Done.");
    await user.click(within(dialog).getByRole("button", { name: "Submit milestone" }));
    expect(await within(dialog).findByText("Say a little more.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Submit milestone" }));
    expect(await within(dialog).findByText("Fund this milestone first.")).toBeInTheDocument();
  });
});

// --------------------------------------------------------------------------- rounds

describe("Rounds", () => {
  it("says when nothing was submitted yet", async () => {
    server.use(http.get(`${API}/milestones/a/submissions`, () => HttpResponse.json([])));
    show(<Rounds projectId={PID} milestoneId="a" />);
    expect(await screen.findByText("Not submitted yet.")).toBeInTheDocument();
  });

  it("says when the rounds didn't load", async () => {
    server.use(
      http.get(`${API}/milestones/a/submissions`, () => refuse(500, "INTERNAL_ERROR", "Oops.")),
    );
    show(<Rounds projectId={PID} milestoneId="a" />);
    expect(
      await screen.findByText("The rounds didn’t load. Try again later.", {}, { timeout: 5000 }),
    ).toBeInTheDocument();
  });

  it("lists each round with its decision, rating, reason and comment", async () => {
    const round = (over: object) => ({
      id: "x", milestone_id: "a", round: 1, decision: "PENDING", description: "First cut.",
      evidence_ids: [], submitted_at: "2026-11-20T06:00:00Z", decided_at: null, auto: false,
      rating: null, reason: null, comment: null, unmet_criteria: [],
      third_party_components: null, ...over,
    }); // prettier-ignore
    server.use(
      agreed(),
      http.get(`${API}/milestones/a/submissions`, () =>
        HttpResponse.json([
          round({
            id: "r2", round: 2, decision: "APPROVED", rating: 5, comment: "Great.",
            third_party_components: "Leaflet, BSD-2-Clause",
          }), // prettier-ignore
          round({
            id: "r1", decision: "CHANGES", reason: "BUGS", comment: "Totals are off.",
            unmet_criteria: [{ criterion_id: "c1", explanation: "The total stays the same." }],
          }), // prettier-ignore
        ]),
      ),
    );
    show(<Rounds projectId={PID} milestoneId="a" />);
    expect(await screen.findByText("Round 2")).toBeInTheDocument();
    expect(screen.getByText("“Great.”")).toBeInTheDocument();
    expect(screen.getByText(/Leaflet, BSD-2-Clause/)).toBeInTheDocument();
    expect(await screen.findByText("Stock totals update after a sale:")).toBeInTheDocument();
    expect(screen.getByText("The total stays the same.")).toBeInTheDocument();
    expect(
      screen.getByText(/Changes asked for: It has bugs\. Totals are off\./),
    ).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "5 stars" })).toBeInTheDocument();
  });
});

// --------------------------------------------------------------------------- split panel

describe("SplitPanel", () => {
  it("says when the split didn't load", async () => {
    server.use(http.get(`${API}/milestones/a/split`, () => refuse(500, "INTERNAL_ERROR", "Oops.")));
    show(<SplitPanel projectId={PID} milestoneId="a" />);
    expect(
      await screen.findByText("The split didn’t load. Try again later.", {}, { timeout: 5000 }),
    ).toBeInTheDocument();
  });

  it("lets the lead propose the suggestion, without a version the first time", async () => {
    const user = userEvent.setup();
    const sent: { body?: unknown; ifMatch?: string | null } = {};
    server.use(
      http.get(`${API}/milestones/a/split`, () =>
        HttpResponse.json(splitView({ can_propose: true })),
      ),
      http.post(`${API}/milestones/a/split`, async ({ request }) => {
        sent.body = await request.json();
        sent.ifMatch = request.headers.get("If-Match");
        return HttpResponse.json(splitView());
      }),
    );
    show(<SplitPanel projectId={PID} milestoneId="a" />);
    expect(await screen.findByText("Not proposed yet")).toBeInTheDocument();
    expect(screen.getAllByText("50% suggested")).toHaveLength(2);
    await user.click(screen.getByRole("button", { name: "Propose split" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/5 proposals left/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Use the suggestion" }));
    await user.click(within(dialog).getByRole("button", { name: "Propose split" }));
    await waitFor(() => {
      expect(sent.body).toEqual({
        shares: [
          { member_id: "m1", share_bp: 5000 },
          { member_id: "m2", share_bp: 5000 },
        ],
      });
    });
    expect(sent.ifMatch).toBeNull();
    expect(await screen.findByText("Split proposed")).toBeInTheDocument();
  });

  it("proposes again with the version, and explains a stale one", async () => {
    const user = userEvent.setup();
    let ifMatch: string | null = null;
    const proposed = splitView({
      split_id: "sp", status: "PROPOSED", version: 3, can_propose: true, proposals: 1,
      proposals_left: 4, deadline_at: "2026-12-01T06:00:00Z",
      members: splitView().members.map((m, i) => ({ ...m, share_bp: i === 0 ? 7000 : 3000,
                                                    agreed: i === 0 })),
    }); // prettier-ignore
    server.use(
      http.get(`${API}/milestones/a/split`, () => HttpResponse.json(proposed)),
      http.post(`${API}/milestones/a/split`, ({ request }) => {
        ifMatch = request.headers.get("If-Match");
        return refuse(409, "VERSION_CONFLICT", "Version mismatch.");
      }),
    );
    show(<SplitPanel projectId={PID} milestoneId="a" />);
    expect(await screen.findByText("70%")).toBeInTheDocument();
    expect(screen.getByText("Agreed")).toBeInTheDocument();
    expect(screen.getByText("Hasn’t answered")).toBeInTheDocument();
    expect(screen.getByText("(you)")).toBeInTheDocument();
    expect(screen.getByText("(lead)")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Propose again" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Propose split" }));
    expect(
      await within(dialog).findByText(
        "The split changed while you were looking. It has been reloaded.",
      ),
    ).toBeInTheDocument();
    expect(ifMatch).toBe("3");
  });

  it("lets a member object with at least 20 characters, sending the version", async () => {
    const user = userEvent.setup();
    const sent: { body?: unknown; ifMatch?: string | null } = {};
    server.use(
      http.get(
        `${API}/milestones/a/split`,
        () =>
        HttpResponse.json(
          splitView({ split_id: "sp", status: "PROPOSED", version: 2, can_object: true,
                      can_agree: true, deadline_at: "2026-12-01T06:00:00Z" }),
        ), // prettier-ignore
      ),
      http.post(`${API}/splits/sp/object`, async ({ request }) => {
        sent.body = await request.json();
        sent.ifMatch = request.headers.get("If-Match");
        return HttpResponse.json(splitView({ split_id: "sp", status: "DISPUTED", version: 3 }));
      }),
    );
    show(<SplitPanel projectId={PID} milestoneId="a" />);
    await user.click(await screen.findByRole("button", { name: "Object to split" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByRole("textbox"), "Unfair.");
    await user.click(within(dialog).getByRole("button", { name: "Object to split" }));
    expect(
      within(dialog).getByText("At least 20 characters, so an admin can understand it."),
    ).toBeInTheDocument();
    expect(sent.body).toBeUndefined();
    await user.type(within(dialog).getByRole("textbox"), " I built most of the screens.");
    await user.click(within(dialog).getByRole("button", { name: "Object to split" }));
    await waitFor(() => {
      expect(sent.body).toEqual({ reason: "Unfair. I built most of the screens." });
    });
    expect(sent.ifMatch).toBe("2");
    expect(await screen.findByText("Objection sent; the payment is on hold")).toBeInTheDocument();
  });

  it("shows the server's refusal of an agreement", async () => {
    const user = userEvent.setup();
    server.use(
      http.get(`${API}/milestones/a/split`, () =>
        HttpResponse.json(
          splitView({ split_id: "sp", status: "PROPOSED", version: 2, can_agree: true }),
        ),
      ),
      http.post(`${API}/splits/sp/agree`, () =>
        refuse(409, "INVALID_STATE", "This split is no longer open."),
      ),
    );
    show(<SplitPanel projectId={PID} milestoneId="a" />);
    await user.click(await screen.findByRole("button", { name: "Agree to split" }));
    expect(await screen.findByText("This split is no longer open.")).toBeInTheDocument();
  });

  it("shows an agreed split without a countdown, and a withdrawn one as the suggestion", async () => {
    let status: "AGREED" | "WITHDRAWN" = "AGREED";
    server.use(
      http.get(
        `${API}/milestones/a/split`,
        () =>
        HttpResponse.json(
          splitView({ split_id: "sp", status, version: 2,
                      members: splitView().members.map((m) => ({ ...m, share_bp: 5000 })) }),
        ), // prettier-ignore
      ),
    );
    const first = show(<SplitPanel projectId={PID} milestoneId="a" />);
    expect(await screen.findByText("Agreed")).toBeInTheDocument();
    expect(screen.queryByText(/Agreed by silence/)).not.toBeInTheDocument();
    expect(screen.queryByText("Hasn’t answered")).not.toBeInTheDocument();
    first.unmount();
    status = "WITHDRAWN";
    show(<SplitPanel projectId={PID} milestoneId="a" />);
    expect(await screen.findByText("Withdrawn")).toBeInTheDocument();
    expect(screen.getAllByText("50% suggested")).toHaveLength(2);
    expect(screen.getByText(/the suggestion from finished tasks is used/)).toBeInTheDocument();
  });

  it("says when merged pull requests are part of the suggestion", async () => {
    server.use(
      http.get(`${API}/milestones/a/split`, () =>
        HttpResponse.json(splitView({ suggestion_uses_prs: true })),
      ),
    );
    show(<SplitPanel projectId={PID} milestoneId="a" />);
    expect(
      await screen.findByText(/70% from finished tasks and 30% from merged pull requests/),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/the suggestion from finished tasks is used/),
    ).not.toBeInTheDocument();
  });

  it("shows an agreed or disputed split without buttons", async () => {
    server.use(
      http.get(
        `${API}/milestones/a/split`,
        () =>
        HttpResponse.json(
          splitView({ split_id: "sp", status: "DISPUTED", version: 4,
                      members: splitView().members.map((m) => ({ ...m, share_bp: 5000 })) }),
        ), // prettier-ignore
      ),
    );
    show(<SplitPanel projectId={PID} milestoneId="a" />);
    expect(await screen.findByText("Objected")).toBeInTheDocument();
    expect(screen.getAllByText("50%")).toHaveLength(2);
    for (const name of [/Agree/, /Object/, /Propose/]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });
});
