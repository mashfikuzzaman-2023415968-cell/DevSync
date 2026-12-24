/** Client profile (screen 56, §25.3.6): the record in plain words, too few answers, hidden and
 * checked reviews, the client's one response, the four states and accessibility. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { ClientRecord, ClientReview } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import ClientProfilePage from "./ClientProfilePage";
import { againWords, RECORD_NOTES, RECORD_STATUS, reliabilityWords, starsSentence } from "./labels";

const API = "https://testserver/api/v1";
const ID = "5b7c9d1e-2f3a-4b5c-8d6e-7f8a9b0c1d2e";

const profile = (over: Partial<ClientRecord> = {}): ClientRecord => ({
  client_id: ID, name: "Dhaka Bites Ltd", member_since: "2026-01-04T06:00:00Z", new_client: false,
  stars: "4.32", review_count: 6, completed_projects: 3, payment_reliability_percent: 80,
  payments: { on_time: 4, late: 1, pending: 2, disputed: 0, resolved: 1 },
  open_payment_disputes: 0, would_work_again_percent: 67, would_work_again_answers: 3,
  categories: { fairness: { average: "4.50", n: 6 }, communication: { average: "3.20", n: 2 } },
  updated_at: "2026-12-01T06:00:00Z", is_you: false, ...over,
}); // prettier-ignore

const review = (over: Partial<ClientReview> = {}): ClientReview => ({
  id: "r1", reviewer: { id: "d1", name: "Arif Hossain" }, project_title: "Ordering system",
  submitted_at: "2026-12-01T06:00:00Z", overall: 4, scores: { fairness: 5, payment_reliability: 3 },
  comment: "Clear briefs, slow answers.", hidden_reason: null, being_checked: false,
  response: null, can_respond: false, ...over,
}); // prettier-ignore

function show(p: ClientRecord, reviews: ClientReview[], records: unknown[] = []) {
  server.use(
    http.get("*/api/v1/auth/csrf", () => {
      document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
      return new HttpResponse(null, { status: 204 });
    }),
    http.get(`${API}/clients/${ID}/profile`, () => HttpResponse.json(p)),
    http.get(`${API}/clients/${ID}/reviews`, () =>
      HttpResponse.json({ items: reviews, next_cursor: null }),
    ),
    http.get(`${API}/clients/${ID}/payment-records`, () =>
      HttpResponse.json({ items: records, next_cursor: null }),
    ),
    http.get(`${API}/clients/${ID}/reputation/history`, () =>
      HttpResponse.json(
        p.new_client
          ? { points: [], changes: [] }
          : {
              points: [
                { month: "2026-11-01", stars: null, completed_projects: 0, on_time: 0, late: 0,
                  open_payment_disputes: 0, would_work_again_percent: null },
                { month: "2026-12-01", stars: "4.32", completed_projects: 3, on_time: 4, late: 1,
                  open_payment_disputes: 0, would_work_again_percent: 67 },
              ],
              changes: [{ at: "2026-12-01T06:00:00Z", reason: "Payment released late" }],
            }, // prettier-ignore
      ),
    ),
  );
  return page();
}

const page = () =>
  renderRoutes(
    [
      {
        path: "/clients/:clientId",
        element: (
          <>
            <ClientProfilePage />
            <Toaster />
          </>
        ),
      },
    ],
    `/clients/${ID}`,
  );

describe("client trust words", () => {
  it("never shows a rate made from too few records or answers", () => {
    expect(reliabilityWords({ payment_reliability_percent: null })).toBe("Not enough records yet");
    expect(againWords({ would_work_again_percent: null, would_work_again_answers: 2 })).toBe(
      "Not enough answers yet",
    );
    expect(starsSentence({ new_client: true, stars: null, review_count: 0 })).toBe("New client");
    expect(starsSentence({ new_client: false, stars: null, review_count: 0 })).toBe(
      "No reviews yet",
    );
    expect(starsSentence({ new_client: false, stars: "5.00", review_count: 1 })).toBe(
      "5.0 out of 5 from 1 review",
    );
    expect(Object.keys(RECORD_STATUS)).toHaveLength(5);
    expect(Object.keys(RECORD_NOTES)).toHaveLength(4);
  });
});

describe("ClientProfilePage", () => {
  it("shows the record, categories, history and payment records", async () => {
    show(
      profile(),
      [review()],
      [
        {
          project_id: "p1", project_title: "Ordering system", completed_at: "2026-11-20T06:00:00Z",
          records: [
            { milestone_name: "Design", kind: "RELEASE", status: "LATE", note: "AUTO_RELEASED",
              due_at: "2026-11-10T06:00:00Z", done_at: "2026-11-11T06:00:00Z" },
          ],
        },
      ], // prettier-ignore
    );
    expect(await screen.findByRole("heading", { level: 1, name: "Dhaka Bites Ltd" })).toBeVisible();
    expect(screen.getByText("4.3 out of 5 from 6 reviews")).toBeInTheDocument();
    expect(screen.getByText("80% on time")).toBeInTheDocument();
    expect(screen.getByText("67% of 3 developers")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Fairness, out of 5" })).toBeInTheDocument();
    expect(await screen.findByText("Payment: Design")).toBeInTheDocument();
    expect(screen.getByText(/Released automatically/)).toBeInTheDocument();
    expect(await screen.findByText("Payment released late")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("radio", { name: "View as table" }));
    const table = screen.getByRole("table", { name: "Rating by month" });
    expect(within(table).getByRole("columnheader", { name: "Month" })).toBeInTheDocument();
    expect(within(table).getByText("4.3")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Respond" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "How these numbers are made" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Amounts are never shown");
  });

  it("shows a new client without numbers that would mislead", async () => {
    show(
      profile({
        new_client: true, stars: null, review_count: 0, completed_projects: 0, categories: {},
        payment_reliability_percent: null, would_work_again_percent: null,
        would_work_again_answers: 0,
      }),
      [],
    ); // prettier-ignore
    expect(await screen.findByText("New client")).toBeInTheDocument();
    expect(await screen.findByText("No reviews yet")).toBeInTheDocument();
    expect(await screen.findByText("No records yet")).toBeInTheDocument();
    expect(await screen.findByText(/Nothing has changed/)).toBeInTheDocument();
  });

  it("says when a comment is hidden or a review is being checked", async () => {
    show(profile(), [
      review({ comment: null, hidden_reason: "Private information", being_checked: true }),
    ]);
    expect(
      await screen.findByText("Hidden by an administrator: Private information"),
    ).toBeInTheDocument();
    expect(screen.getByText("Being checked")).toBeInTheDocument();
  });

  it("lets the client respond once, and says what to remove", async () => {
    const user = userEvent.setup();
    let calls = 0;
    show(profile({ is_you: true }), [review({ can_respond: true })]);
    server.use(
      http.post(`${API}/reviews/r1/response`, () => {
        calls += 1;
        return calls === 1
          ? HttpResponse.json(
              { error: { code: "CONTENT_REJECTED", message: "Remove the email address.",
                         fields: { body: "Remove the email address." }, request_id: "r" } },
              { status: 422 },
            )
          : HttpResponse.json(
              { id: "x", body: "ok", hidden_reason: null, created_at: "2026-12-02T06:00:00Z" },
              { status: 201 },
            ); // prettier-ignore
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Respond" }));
    const sheet = await screen.findByRole("dialog");
    const box = within(sheet).getByRole("textbox", { name: /Your response/ });
    await user.type(box, "Sorry.");
    await user.click(within(sheet).getByRole("button", { name: "Publish response" }));
    expect(within(sheet).getByText("Write at least 20 characters.")).toBeInTheDocument();
    expect(calls).toBe(0);
    await user.type(box, " The late answers were our fault.");
    await user.click(within(sheet).getByRole("button", { name: "Publish response" }));
    expect(await within(sheet).findByText("Remove the email address.")).toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "Publish response" }));
    expect(await screen.findByText("Response published")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it.each([
    [404, "Client not found"],
    [500, "Try again"],
  ])("answers a %i", async (status, text) => {
    server.use(
      http.get(`${API}/clients/${ID}/profile`, () =>
        HttpResponse.json({ error: { code: "X", message: "x", request_id: "req_1" } }, { status }),
      ),
    );
    page();
    expect(
      (await screen.findAllByText((content) => content.includes(text)))[0],
    ).toBeInTheDocument();
  });
});
