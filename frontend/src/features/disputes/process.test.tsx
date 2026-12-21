/** A case in the five stages (§25.6.3; D380–D385), for a party: where it is and who acts next,
 * messages with cited terms, an admin's question, offers (make, stale preview, accept, decline,
 * withdraw), the formal case, the decision record with the legal boundary, accepting it and
 * appealing it once. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import type { DisputeView } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { agreement } from "@/test/agreement";
import { CASE, PREVIEW, appeal, decision, offer, partyCase, partyProcess } from "@/test/disputes";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import DisputePage from "./DisputePage";

const API = "https://testserver/api/v1";
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "r" } }, { status });

beforeEach(() => {
  server.use(
    http.get("*/api/v1/auth/csrf", () => {
      document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
      return new HttpResponse(null, { status: 204 });
    }),
    http.get(`${API}/projects/p/files`, () => HttpResponse.json({ items: [], next_cursor: null })),
    http.get(`${API}/projects/p/agreement`, () => HttpResponse.json(agreement())),
  );
});

/** `sent` collects each write: its path, body and key. */
function show(view: DisputeView, answers: Record<string, () => Response> = {}) {
  const sent: { path: string; body: unknown; key: string | null }[] = [];
  server.use(
    http.get(`${API}/disputes/${CASE}`, () => HttpResponse.json(view)),
    http.post(`${API}/*`, async ({ request }) => {
      const path = new URL(request.url).pathname.replace("/api/v1", "");
      const text = await request.text();
      sent.push({
        path,
        body: text ? JSON.parse(text) : null,
        key: request.headers.get("Idempotency-Key"),
      });
      return answers[path]?.() ?? HttpResponse.json(view);
    }),
  );
  renderRoutes(
    [
      {
        path: "/disputes/:disputeId",
        element: (
          <>
            <DisputePage />
            <Toaster />
          </>
        ),
      },
    ],
    `/disputes/${CASE}`,
  );
  return sent;
}

describe("the stage line", () => {
  it("marks the stage, its target date and who acts next", async () => {
    show(partyCase());
    const line = await screen.findByRole("region", { name: "Stage of the case" });
    const steps = within(line).getAllByRole("listitem");
    expect(steps).toHaveLength(5);
    expect(steps[0]).toHaveAttribute("aria-current", "step");
    expect(within(line).getByText(/Either one can offer a settlement/)).toBeInTheDocument();
    expect(within(line).getByText(/It becomes a formal case on 24 Dec 2026/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ask for a formal case" })).toBeNull();
  });

  it("says when direct resolution was not needed", async () => {
    show(partyCase({ category: "MISCONDUCT", milestone_name: null, status: "EVIDENCE" }));
    const line = await screen.findByRole("region", { name: "Stage of the case" });
    expect(within(line).getByText(/\(not needed here\)/)).toBeInTheDocument();
    expect(within(line).getByText(/We aim to finish this stage by/)).toBeInTheDocument();
  });
});

describe("messages, questions and the formal case", () => {
  it("sends a message that cites a term of the agreement", async () => {
    const user = userEvent.setup();
    const sent = show(partyCase());
    await user.type(await screen.findByRole("textbox", { name: /Your message/ }), "Four screens.");
    await user.click(await screen.findByRole("combobox", { name: /Agreement terms/ }));
    await user.click(await screen.findByRole("option", { name: "Inventory API: Stock endpoints" }));
    expect(
      screen.getByRole("button", { name: "Remove Inventory API: Stock endpoints" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByText("Message sent")).toBeInTheDocument();
    expect(sent[0]).toMatchObject({
      path: `/disputes/${CASE}/statements`,
      body: { body: "Four screens.", file_ids: [], terms: ["m1.d1"] },
    });
  });

  it("answers an admin’s question, and shows the ones that lapsed", async () => {
    const user = userEvent.setup();
    const q = {
      id: "q1", question: "When was the third screen delivered?", addressed_to: "c",
      addressed_name: "Rahim Uddin", due_at: "2026-12-24T04:00:00Z", status: "OPEN" as const,
      answered_statement_id: null, created_at: "2026-12-21T04:00:00Z",
    }; // prettier-ignore
    const sent = show(
      partyCase({
        status: "UNDER_REVIEW",
        can_post_statement: false,
        process: partyProcess({
          questions: [q, { ...q, id: "q2", question: "Who approved it?", status: "LAPSED" }],
        }),
      }),
    );
    expect(await screen.findByText("Not answered in time")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: /Your answer/ }), "On 12 December.");
    await user.click(screen.getByRole("button", { name: "Send answer" }));
    await waitFor(() => {
      expect(sent[0]?.body).toEqual({
        body: "On 12 December.",
        file_ids: [],
        kind: "INFO_ANSWER",
        info_request_id: "q1",
      });
    });
  });

  it("asks for a formal case after a confirmation, and shows a refusal", async () => {
    const user = userEvent.setup();
    const sent = show(partyCase({ process: partyProcess({ can_escalate: true }) }), {
      [`/disputes/${CASE}/escalate`]: () => refuse(409, "INVALID_STATE", "It is already formal."),
    });
    await user.click(await screen.findByRole("button", { name: "Ask for a formal case" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Ask for a formal case" }));
    expect(await screen.findByText("It is already formal.")).toBeInTheDocument();
    expect(sent[0]?.key).toBeTruthy();
  });
});

describe("settlement offers", () => {
  it("previews an offer before sending it, and asks again when the preview is stale", async () => {
    const user = userEvent.setup();
    let stale = true;
    const at = `/disputes/${CASE}/offers`;
    const sent = show(partyCase({ process: partyProcess({ can_offer: true }) }), {
      [`${at}/preview`]: () => HttpResponse.json(PREVIEW),
      [at]: () => {
        if (!stale) return HttpResponse.json(partyCase());
        stale = false;
        return refuse(409, "PREVIEW_STALE", "x");
      },
    });
    expect(await screen.findByText("No offers yet.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Offer a settlement" }));
    const form = within(await screen.findByRole("dialog"));
    const send = form.getByRole("button", { name: "Send offer" });
    expect(send).toBeDisabled();
    await user.click(form.getByRole("button", { name: "Preview the effect" }));
    expect(await form.findByText("Escrow of “Inventory API”")).toBeInTheDocument();
    await user.click(send);
    expect(await form.findByText(/Preview the offer again/)).toBeInTheDocument();
    expect(send).toBeDisabled();
    await user.click(form.getByRole("button", { name: "Preview the effect" }));
    await form.findByText("Escrow of “Inventory API”");
    await user.click(send);
    expect(await screen.findByText("Offer sent")).toBeInTheDocument();
    expect(sent.at(-1)?.body).toEqual({
      outcome: { kind: "PARTIAL", release_bp: 5000 },
      message: "",
      preview_hash: PREVIEW.preview_hash,
    });
  });

  it("needs words for an offer that changes nothing", async () => {
    const user = userEvent.setup();
    show(partyCase({ process: partyProcess({ can_offer: true }) }));
    await user.click(await screen.findByRole("button", { name: "Offer a settlement" }));
    const form = within(await screen.findByRole("dialog"));
    await user.click(form.getByRole("radio", { name: "No action" }));
    const preview = form.getByRole("button", { name: "Preview the effect" });
    expect(preview).toBeDisabled();
    await user.type(
      form.getByRole("textbox", { name: /What you both agree on/ }),
      "We meet every Sunday from now on.",
    );
    expect(preview).toBeEnabled();
  });

  it("accepts the other side’s offer after a confirmation", async () => {
    const user = userEvent.setup();
    const sent = show(partyCase({ process: partyProcess({ offers: [offer()] }) }));
    expect(await screen.findByText("60 % released to the team.")).toBeInTheDocument();
    expect(screen.getByText("৳13,680 to the team.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Withdraw offer" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/Neither side can appeal it/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Accept offer" }));
    expect(await screen.findByText("Offer accepted; the dispute is settled")).toBeInTheDocument();
    expect(sent[0]?.path).toBe("/offers/o1/accept");
    expect(sent[0]?.key).toBeTruthy();
  });

  it("declines one, withdraws one’s own, and shows why a step failed", async () => {
    const user = userEvent.setup();
    const sent = show(
      partyCase({ process: partyProcess({ offers: [offer(), offer({ id: "o2", mine: true })] }) }),
      { "/offers/o1/decline": () => refuse(409, "INVALID_STATE", "The offer was withdrawn.") },
    );
    await user.click(await screen.findByRole("button", { name: "Decline offer" }));
    expect(await screen.findByText("The offer was withdrawn.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Withdraw offer" }));
    expect(await screen.findByText("Offer withdrawn")).toBeInTheDocument();
    expect(sent.map((s) => s.path)).toEqual(["/offers/o1/decline", "/offers/o2/withdraw"]);
  });

  it("keeps past offers readable once the stage is over", async () => {
    show(partyCase({ status: "EVIDENCE", process: partyProcess({ offers: [offer({ status: "LAPSED" })] }) })); // prettier-ignore
    expect(await screen.findByText("Ended with the stage")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept offer" })).toBeNull();
  });
});

describe("the decision and the appeal", () => {
  const decided = (over = {}) =>
    partyCase({
      status: "APPEAL_WINDOW",
      can_withdraw: false,
      can_post_statement: false,
      stage_deadline: "2026-12-28T04:00:00Z",
      process: partyProcess({
        decisions: [decision()],
        can_accept: true,
        can_appeal: true,
        waiting_to_run: true,
        ...over,
      }),
    });

  it("shows what was found, on what it rests, and the legal boundary", async () => {
    show(decided());
    expect(await screen.findByText("Decision: Release part, refund the rest")).toBeInTheDocument();
    expect(screen.getByText("The developer: Arif Hossain")).toBeInTheDocument();
    expect(screen.getByText("Submissions and files, 1 statement")).toBeInTheDocument();
    expect(screen.getByText("Milestone 1, deliverable 1")).toBeInTheDocument();
    expect(screen.getByText("6.3, 9.4")).toBeInTheDocument();
    expect(screen.getByText(/They are not courts/)).toBeInTheDocument();
    expect(screen.getByText(/carried out once the time to appeal has passed/)).toBeInTheDocument();
    expect(screen.getByText(/Appeals close on 28 Dec 2026/)).toBeInTheDocument();
  });

  it("accepts the decision after a confirmation", async () => {
    const user = userEvent.setup();
    const sent = show(decided());
    await user.click(await screen.findByRole("button", { name: "Accept the decision" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/You give up your appeal/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Accept the decision" }));
    expect(await screen.findByText("Decision accepted")).toBeInTheDocument();
    expect(sent[0]?.path).toBe(`/disputes/${CASE}/accept-decision`);
  });

  it("files an appeal with its grounds, and says when the time has passed", async () => {
    const user = userEvent.setup();
    let late = true;
    const sent = show(decided(), {
      [`/disputes/${CASE}/appeals`]: () => {
        if (!late) return HttpResponse.json(decided());
        late = false;
        return refuse(409, "APPEAL_WINDOW_CLOSED", "The time to appeal has passed.");
      },
    });
    await user.click(await screen.findByRole("button", { name: "Appeal the decision" }));
    const form = within(await screen.findByRole("dialog"));
    const file = form.getByRole("button", { name: "File appeal" });
    await user.click(form.getByRole("checkbox", { name: "The outcome" }));
    await user.type(form.getByRole("textbox", { name: /Why the decision/ }), "Too short.");
    expect(file).toBeDisabled();
    await user.type(
      form.getByRole("textbox", { name: /Why the decision/ }),
      " The third screen was delivered on 12 December.",
    );
    await user.type(form.getByRole("textbox", { name: /overlooked/ }), "Round 2.");
    await user.click(file);
    expect(await form.findByText("The time to appeal has passed.")).toBeInTheDocument();
    await user.click(file);
    expect(await screen.findByText("Appeal filed")).toBeInTheDocument();
    expect(sent.at(-1)?.body).toEqual({
      parts: ["OUTCOME"],
      grounds: "Too short. The third screen was delivered on 12 December.",
      overlooked_evidence: "Round 2.",
      procedural_issue: null,
      file_ids: [],
    });
  });

  it("withdraws one’s own appeal and shows a decided one", async () => {
    const user = userEvent.setup();
    const sent = show(
      decided({
        can_accept: false,
        can_appeal: false,
        accepted_by: ["Arif Hossain"],
        appeals: [
          appeal(),
          appeal({ id: "ap2", mine: false, appellant: "Arif Hossain", status: "DECIDED", result: "CONFIRMED" }),
        ],
      }),
    ); // prettier-ignore
    expect(await screen.findByText("Accepted by Arif Hossain.")).toBeInTheDocument();
    expect(screen.getByText("Appeal by Arif Hossain")).toBeInTheDocument();
    expect(screen.getByText("Confirmed")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Withdraw appeal" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Withdraw appeal" }));
    expect(await screen.findByText("Appeal withdrawn")).toBeInTheDocument();
    expect(sent[0]?.path).toBe("/appeals/ap1/withdraw");
  });

  it("shows the closing note, and no action on a closed case", async () => {
    show(
      partyCase({
        status: "CLOSED",
        can_withdraw: false,
        can_post_statement: false,
        process: partyProcess({
          decisions: [decision()],
          closed_at: "2026-12-30T04:00:00Z",
          closing_note: "Carried out in full.",
        }),
      }),
    );
    expect(await screen.findByText("Carried out in full.")).toBeInTheDocument();
    for (const name of ["Accept the decision", "Appeal the decision", "Withdraw dispute"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
  });
});
