/** Reviewing scored coding sessions (D331): the queue's second kind, one session with its signals,
 * verdicts, replay and matches, mark reviewed, and void with an authenticator code. */
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import type { AdminCodingItem, AdminCodingSession } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { AssessmentQueue } from "./AssessmentsAdmin";
import { codingOutcome } from "./codingOutcome";
import { CodingSessionPage } from "./CodingSessionPage";

const API = "https://testserver/api/v1";
const ONE = `${API}/admin/coding-attempts/s1`;
const row: AdminCodingItem = {
  attempt_id: "s1",
  candidate_id: "u1",
  candidate_name: "Nadia Rahman",
  skill: "FastAPI",
  challenge: "Balanced brackets",
  status: "FAILED",
  started_at: "2026-12-20T06:00:00Z",
  submitted_at: "2026-12-20T06:30:00Z",
  score: "0.833",
  ended_by: "SUBMITTED",
  flagged: true,
  focus_leaves: 1,
  offline_seconds: 130,
  large_inserts: 2,
  reviewed_at: null,
  voided: false,
};
const session = (over: Partial<AdminCodingSession> = {}): AdminCodingSession => ({
  ...row,
  language_id: 71,
  deadline_at: "2026-12-20T06:45:00Z",
  extra_time_seconds: 0,
  passed: 5,
  total: 6,
  focus_events: [{ seq: 1, type: "WINDOW_BLUR", server_at: "2026-12-20T06:12:00Z" }],
  connection_gaps: 2,
  paste_blocked: 3,
  source: "final = 3",
  compile_output: null,
  tests: [
    { ordinal: 1, hidden: false, verdict: "PASSED", time_ms: 12, memory_kb: 9000 },
    { ordinal: 2, hidden: true, verdict: "WRONG_ANSWER", time_ms: null, memory_kb: null },
  ],
  snapshots: [
    { seq: 1, at: "2026-12-20T06:05:00Z" },
    { seq: 4, at: "2026-12-20T06:29:00Z" },
  ],
  matches: [
    {
      flag_id: "f1",
      status: "OPEN",
      similarity: "0.9310",
      reference: false,
      other_attempt_id: "s2",
      other_name: "Arif Hasan",
      other_submitted_at: "2026-12-19T06:00:00Z",
      other_source: "theirs = 1",
    },
  ],
  void_reason: null,
  can_void: true,
  ...over,
});
const error = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "req_x" } }, { status });

let current: AdminCodingSession;
beforeEach(() => {
  current = session();
  server.use(
    http.get(
      `${API}/auth/csrf`,
      () => new HttpResponse(null, { headers: { "X-CSRF-Token": "t.s" } }),
    ),
    http.get(ONE, () => HttpResponse.json(current)),
    http.get(`${ONE}/snapshots/:seq`, ({ params }) =>
      HttpResponse.json({
        seq: Number(params.seq),
        at: "2026-12-20T06:05:00Z",
        source: `version ${String(params.seq)}`,
      }),
    ),
  );
});

const page = () =>
  renderRoutes(
    [
      {
        path: "/admin/assessments/coding/:attemptId",
        element: (
          <>
            <CodingSessionPage />
            <Toaster />
          </>
        ),
      },
    ],
    "/admin/assessments/coding/s1",
  );

describe("the queue", () => {
  it("switches from role assessments to coding sessions, flagged first", async () => {
    const asked: string[] = [];
    server.use(
      http.get(`${API}/admin/assessments`, () => HttpResponse.json([])),
      http.get(`${API}/admin/coding-attempts`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json(asked.length === 1 ? [row] : []);
      }),
    );
    const user = userEvent.setup();
    const { router } = renderRoutes(
      [{ path: "/admin/assessments", element: <AssessmentQueue /> }],
      "/admin/assessments",
    );
    expect(await screen.findByText("Nothing flagged")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Coding" }));
    expect(router.state.location.search).toBe("?kind=coding");
    expect(
      await screen.findByRole("link", { name: "Open Nadia Rahman’s session" }),
    ).toHaveAttribute("href", "/admin/assessments/coding/s1");
    expect(screen.getByText("FastAPI: Balanced brackets")).toBeInTheDocument();
    expect(screen.getByText("83")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "All" }));
    expect(await screen.findByText("No coding sessions yet")).toBeInTheDocument();
    expect(asked).toEqual(["?flagged=true", ""]);
  });

  it("offers a retry on an error", async () => {
    server.use(http.get(`${API}/admin/coding-attempts`, () => error(500, "X", "x")));
    renderRoutes(
      [{ path: "/admin/assessments", element: <AssessmentQueue /> }],
      "/admin/assessments?kind=coding",
    );
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it.each([
    [{ voided: true }, "Voided"],
    [{ status: "ERROR" }, "Couldn’t be judged"],
    [{ ended_by: "FOCUS_LIMIT" }, "Ended (left three times)"],
    [{ ended_by: "EXPIRED" }, "Time ran out"],
    [{ ended_by: null }, "In progress"],
  ] as [Partial<AdminCodingItem>, string][])("says how %o ended", (over, label) => {
    expect(codingOutcome({ ...row, ...over }).label).toBe(label);
  });
});

describe("one session", () => {
  it("shows the signals, every verdict and the match side by side", async () => {
    page();
    expect(await screen.findByText("130 s in 2 gaps")).toBeInTheDocument();
    expect(screen.getByText("Test 2: Wrong output")).toBeInTheDocument();
    expect(screen.getByText("hidden")).toBeInTheDocument();
    expect(screen.getByText("window blur")).toBeInTheDocument();
    expect(screen.getByText("Resembles Arif Hasan’s solution")).toBeInTheDocument();
    expect(screen.getByText(/^93% alike/)).toBeInTheDocument();
    expect(screen.getByText("final = 3")).toBeInTheDocument();
    expect(screen.getByText("theirs = 1")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Decide this flag" })).toHaveAttribute(
      "href",
      "/admin/flags/f1",
    );
  });

  it("plays the saved versions back", async () => {
    page();
    expect(await screen.findByText("version 4")).toBeInTheDocument(); // the last one first
    fireEvent.keyDown(screen.getByRole("slider", { name: "Saved version" }), { key: "Home" });
    expect(await screen.findByText("version 1")).toBeInTheDocument();
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
  });

  it("shows what is left once versions, matches and the other session are gone", async () => {
    current = session({
      snapshots: [],
      tests: [],
      focus_events: [],
      compile_output: "line 3: oops",
      total: null,
      void_reason: "Copied from another developer.",
      matches: [
        {
          flag_id: "f1",
          status: "CONFIRMED",
          similarity: "0.9",
          reference: true,
          other_attempt_id: null,
          other_name: null,
          other_submitted_at: null,
          other_source: null,
        },
      ],
      can_void: false,
    });
    page();
    expect(await screen.findByText("Resembles the reference solution")).toBeInTheDocument();
    expect(screen.getByText("Submitted code")).toBeInTheDocument();
    expect(screen.getByText("The other session no longer exists.")).toBeInTheDocument();
    expect(screen.getByText("line 3: oops")).toBeInTheDocument();
    expect(screen.getByText(/Copied from another developer/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Void session" })).toBeNull();
  });

  it("marks a session reviewed", async () => {
    server.use(
      http.post(`${ONE}/review`, () => {
        current = session({ reviewed_at: "2026-12-21T06:00:00Z" });
        return HttpResponse.json(current);
      }),
    );
    const user = userEvent.setup();
    page();
    await user.click(await screen.findByRole("button", { name: "Mark reviewed" }));
    expect(await screen.findByRole("button", { name: "Reviewed" })).toBeDisabled();
  });

  it("voids with a reason after an authenticator code", async () => {
    let steppedUp = false;
    const sent: unknown[] = [];
    server.use(
      http.post(`${API}/auth/step-up`, () => {
        steppedUp = true;
        return new HttpResponse(null, { status: 204 });
      }),
      http.post(`${ONE}/void`, async ({ request }) => {
        if (!steppedUp) return error(403, "STEP_UP_REQUIRED", "Enter a code.");
        sent.push(await request.json());
        current = session({ voided: true, can_void: false });
        return HttpResponse.json(current);
      }),
    );
    const user = userEvent.setup();
    page();
    await user.click(await screen.findByRole("button", { name: "Void session" }));
    const dialog = within(await screen.findByRole("dialog"));
    const reason = "The same solution as another developer.";
    await user.type(dialog.getByRole("textbox", { name: /^Reason/ }), reason);
    await user.click(dialog.getByRole("button", { name: "Void session" }));
    const go = await screen.findByRole("button", { name: "Confirm and continue" });
    await user.keyboard("123456"); // the code field takes the focus
    await user.click(go);
    expect(await screen.findByText("Session voided")).toBeInTheDocument();
    expect(sent).toEqual([{ reason }]);
    await waitFor(() => {
      expect(screen.getByText("Voided")).toBeInTheDocument();
    });
  });

  it("offers a retry when it can’t load", async () => {
    server.use(http.get(ONE, () => error(500, "X", "x")));
    page();
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
