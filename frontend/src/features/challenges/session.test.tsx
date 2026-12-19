/** Scored coding sessions (§13.5 screen 14; D326, D331): the rules first, then one window with the
 * server's clock, autosave, leaves and blocked paste, one submission, and the result. */
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  CodingAttempt,
  CodingOverview,
  CodingSessionContent,
  CodingSessionResult,
  SkillCoding,
} from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { typeCode } from "@/test/editor";
import { Probe, renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { CodingSection } from "./CodingSection";
import { forgetToken } from "./sessionApi";
import SessionPage from "./SessionPage";
import { AUTOSAVE_MS } from "./SessionRunner";

const API = "https://testserver/api/v1";
const SLOW = { timeout: 5000 };
const minutes = (n: number) => new Date(Date.now() + n * 60_000).toISOString();

const content = (over: Partial<CodingSessionContent> = {}): CodingSessionContent => ({
  challenge_id: "c9",
  title: "Balanced brackets",
  statement_md: "Say whether they balance.",
  language_id: 71,
  starter_code: "# start\n",
  source: "# saved\n",
  time_limit_ms: 2000,
  memory_limit_kb: 131072,
  tests_total: 9,
  samples: [{ ordinal: 1, stdin: "()\n", expected_stdout: "yes\n" }],
  deadline_at: minutes(40),
  server_now: minutes(0),
  focus_leaves: 0,
  leave_limit: 3,
  ...over,
});
const base: CodingAttempt = {
  id: "s1",
  skill: "FastAPI",
  scored: true,
  status: "IN_PROGRESS",
  custom_input: false,
  results: [],
  passed: null,
  total: null,
  compile_output: null,
  message: null,
  submitted_at: null,
  judged_at: null,
};
const result = (over: Partial<CodingSessionResult> = {}): CodingSessionResult => ({
  score: "0.778",
  hidden_passed: 5,
  hidden_total: 7,
  ended_by: "SUBMITTED",
  voided: false,
  next_allowed_at: "2027-01-19T06:00:00Z",
  ...over,
});
const finished = (over: Partial<CodingAttempt> = {}): CodingAttempt => ({
  ...base,
  status: "FAILED",
  passed: 7,
  total: 9,
  results: [
    {
      ordinal: 1,
      verdict: "PASSED",
      time_ms: 20,
      memory_kb: 9000,
      stdout: "yes\n",
      stderr: "",
      truncated: false,
    },
  ],
  session: result(),
  ...over,
});
const refuse = (status: number, code: string, message: string, extra = {}) =>
  HttpResponse.json({ error: { code, message, request_id: "req_x", ...extra } }, { status });
const pulse = (leaves: number, status: string) =>
  HttpResponse.json({
    status,
    focus_leaves: leaves,
    leave_limit: 3,
    deadline_at: minutes(40),
    server_now: minutes(0),
  });

let attempt: CodingAttempt;
let log: { what: string; body: unknown; token: string | null }[];
const sent = (what: string) => log.filter((c) => c.what === what);

function width(wide: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: wide && query.includes("min-width"),
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
}

beforeEach(() => {
  attempt = { ...base, content: content() };
  log = [];
  window.sessionStorage.clear();
  window.localStorage.clear();
  forgetToken("s1");
  width(true);
  const record =
    (what: string, reply: () => Response) =>
    async ({ request }: { request: Request }) => {
      const text = await request.text();
      log.push({
        what,
        body: text ? (JSON.parse(text) as unknown) : null,
        token: request.headers.get("X-Attempt-Token"),
      });
      return reply();
    };
  const opened = () =>
    HttpResponse.json({ attempt_id: "s1", token: "tok-1", deadline_at: minutes(40) });
  server.use(
    http.get(
      `${API}/auth/csrf`,
      () => new HttpResponse(null, { headers: { "X-CSRF-Token": "t.s" } }),
    ),
    http.get(`${API}/coding-attempts/s1`, () => HttpResponse.json(attempt)),
    http.post(`${API}/coding-assessments`, record("start", opened)),
    http.post(`${API}/coding-attempts/s1/resume`, record("resume", opened)),
    http.put(
      `${API}/coding-attempts/s1/autosave`,
      record("save", () => HttpResponse.json({ saved_at: minutes(0) })),
    ),
    http.post(
      `${API}/coding-attempts/s1/heartbeat`,
      record("beat", () => pulse(0, "OPEN")),
    ),
    http.post(
      `${API}/coding-attempts/s1/focus-events`,
      record("leave", () => pulse(1, "WARNING")),
    ),
    http.post(
      `${API}/coding-challenges/c9/runs`,
      record("run", () => HttpResponse.json({ attempt_id: "r1", job_id: "j" }, { status: 202 })),
    ),
    http.post(
      `${API}/coding-challenges/c9/submissions`,
      record("submit", () => {
        attempt = finished();
        return HttpResponse.json({ attempt_id: "s1", job_id: "j" }, { status: 202 });
      }),
    ),
  );
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const page = () =>
  renderRoutes(
    [
      {
        path: "/dev/challenges/code/attempt/:attemptId",
        element: (
          <>
            <SessionPage />
            <Toaster />
          </>
        ),
      },
      { path: "/dev/challenges", element: <Probe label="challenge list" /> },
    ],
    "/dev/challenges/code/attempt/s1",
  );

async function enter() {
  const user = userEvent.setup({
    advanceTimers: (ms) => {
      if (vi.isFakeTimers()) vi.advanceTimersByTime(ms);
    },
  });
  const view = page();
  await user.click(await screen.findByRole("button", { name: "Continue session" }));
  const editor = await screen.findByRole("textbox", { name: "Your code" }, SLOW);
  return { user, editor, ...view };
}

describe("the list", () => {
  const skill = (name: string, over: Partial<SkillCoding> = {}): SkillCoding => ({
    skill_id: name,
    skill: name,
    available: true,
    next_allowed_at: null,
    last_score: null,
    last_at: null,
    ...over,
  });
  const overview = (over: Partial<CodingOverview> = {}) => {
    server.use(
      http.get(`${API}/coding-challenges`, () =>
        HttpResponse.json({
          skills: [
            skill("Docker", { available: false }),
            skill("FastAPI"),
            skill("React", {
              next_allowed_at: "2027-01-19T06:00:00Z",
              last_score: "0.780",
              last_at: "2026-12-20T06:00:00Z",
            }),
          ],
          practice: [],
          open_session: null,
          rules_version: 1,
          ...over,
        }),
      ),
    );
    return renderRoutes(
      [
        { path: "/dev/challenges", element: <CodingSection /> },
        { path: "/dev/challenges/code/attempt/:id", element: <Probe label="session" /> },
        { path: "/dev/challenges/test/:id", element: <Probe label="timed test" /> },
      ],
      "/dev/challenges",
    );
  };

  it("offers a start only where one is possible", async () => {
    overview();
    expect(
      await screen.findByRole("button", { name: "Start the FastAPI coding assessment" }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Start the/ })).toHaveLength(1);
    expect(screen.getByText("No scored coding assessment for this skill yet.")).toBeInTheDocument();
    expect(screen.getByText(/Available again 19 Jan 2027\. Last score/)).toBeInTheDocument();
  });

  it("needs the rules accepted, then starts and opens the session", async () => {
    overview();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^Start the FastAPI/ }));
    expect(screen.getByText(/never use your camera or microphone/)).toBeInTheDocument();
    expect(screen.getByText(/compared with other developers/)).toBeInTheDocument();
    const start = screen.getByRole("button", { name: "Start assessment" });
    expect(start).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: "I understand and agree" }));
    await user.click(start);
    expect(await screen.findByText("session")).toBeInTheDocument();
    expect(sent("start")[0]?.body).toEqual({
      skill_id: "FastAPI",
      accept_rules: true,
      rules_version: 1,
    });
  });

  it("leads to the assessment that is already open", async () => {
    server.use(
      http.post(`${API}/coding-assessments`, () =>
        refuse(409, "ATTEMPT_OPEN", "Finish your open assessment first.", {
          attempt_id: "t7",
          kind: "PRACTICE",
        }),
      ),
    );
    overview();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^Start the FastAPI/ }));
    await user.click(screen.getByRole("checkbox", { name: "I understand and agree" }));
    await user.click(screen.getByRole("button", { name: "Start assessment" }));
    expect(await screen.findByText("Finish your open assessment first.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Open the one that’s running" }));
    expect(await screen.findByText("timed test")).toBeInTheDocument();
  });

  it("links an open session and starts nothing else", async () => {
    overview({ open_session: { attempt_id: "s1", skill: "FastAPI", deadline_at: minutes(9) } });
    expect(await screen.findByRole("link", { name: "Continue session" })).toHaveAttribute(
      "href",
      "/dev/challenges/code/attempt/s1",
    );
    expect(screen.queryByRole("button", { name: /^Start the/ })).toBeNull();
  });

  it("asks for a computer on a narrow screen", async () => {
    width(false);
    overview();
    expect(
      await screen.findByText(/Scored coding assessments need a computer with a keyboard/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Start the/ })).toBeNull();
  });
});

describe("the session", () => {
  it("shows only the time left on a narrow screen", async () => {
    width(false);
    page();
    expect(
      await screen.findByText("Continue on a computer: your timer is running."),
    ).toBeInTheDocument();
    expect(screen.getByRole("timer")).toBeInTheDocument();
    expect(screen.queryByText(/whether they balance/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Continue session" })).toBeNull();
  });

  it("continues with the saved code, submits once and shows the result", async () => {
    const { user, editor } = await enter();
    expect(editor).toHaveTextContent("# saved");
    expect(screen.getByText("Leaves: 0 of 3")).toBeInTheDocument();
    typeCode(editor, "print('yes')");
    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(
      await screen.findByText(
        "You can submit once. Your code runs against 9 tests, including hidden ones.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Submit solution" }));
    expect(await screen.findByText("7 of 9 tests passed", {}, SLOW)).toBeInTheDocument();
    expect(screen.getByText("Hidden tests: 5 of 7 passed")).toBeInTheDocument();
    expect(screen.getByText(/Added to your profile/)).toBeInTheDocument();
    expect(screen.getByText(/next FastAPI assessment from 19 Jan 2027/)).toBeInTheDocument();
    expect(sent("submit")).toEqual([
      { what: "submit", body: { attempt_id: "s1", source: "print('yes')" }, token: "tok-1" },
    ]);
    expect(sent("save")).toEqual([]); // leaving the closed session sends nothing
  });

  it("runs against the samples with the window's token", async () => {
    server.use(
      http.get(`${API}/coding-attempts/r1`, () =>
        HttpResponse.json(finished({ id: "r1", scored: false, status: "PASSED", session: null })),
      ),
    );
    const { user } = await enter();
    await user.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("All tests passed", {}, SLOW)).toBeInTheDocument();
    expect(sent("run")[0]).toEqual({
      what: "run",
      body: { source: "# saved\n", session_id: "s1" },
      token: "tok-1",
    });
  });

  it("saves changed code every 30 seconds, with the counters, and on leaving the page", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { editor, unmount } = await enter();
    await act(() => vi.advanceTimersByTimeAsync(AUTOSAVE_MS));
    expect(sent("save")).toEqual([]); // nothing changed
    expect(sent("beat").length).toBeGreaterThan(0);
    typeCode(editor, "a = 1");
    fireEvent.paste(editor, { clipboardData: { getData: () => "from a website" } });
    expect(await screen.findByText("Paste blocked")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(AUTOSAVE_MS));
    await waitFor(() => {
      expect(sent("save").map((c) => c.body)).toEqual([
        { source: "a = 1", paste_blocked: 1, large_inserts: 0 },
      ]);
    });
    typeCode(editor, "a = 2");
    act(() => {
      window.dispatchEvent(new Event("pagehide"));
    });
    await waitFor(() => {
      expect(sent("save")).toHaveLength(2);
    });
    typeCode(editor, "a = 3");
    unmount();
    await waitFor(() => {
      expect(sent("save")).toHaveLength(3);
    });
  });

  it("says when saving fails, and keeps the code", async () => {
    server.use(http.put(`${API}/coding-attempts/s1/autosave`, () => HttpResponse.error()));
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { editor } = await enter();
    typeCode(editor, "a = 1");
    await act(() => vi.advanceTimersByTimeAsync(AUTOSAVE_MS));
    expect(await screen.findByText("Reconnecting…")).toBeInTheDocument();
    expect(editor).toHaveTextContent("a = 1");
  });

  it("stops when another window took over", async () => {
    server.use(
      http.post(`${API}/coding-attempts/s1/heartbeat`, () =>
        refuse(403, "ATTEMPT_MOVED", "This session continued in another window."),
      ),
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { user, router } = await enter();
    await act(() => vi.advanceTimersByTimeAsync(15_000));
    expect(
      await screen.findByText("This session continued in another window."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Your code" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(router.state.location.pathname).toBe("/dev/challenges");
  });

  it("warns after a leave and ends after the last one", async () => {
    const hide = (state: string) => {
      Object.defineProperty(document, "visibilityState", { configurable: true, value: state });
      act(() => {
        document.dispatchEvent(new Event("visibilitychange"));
      });
    };
    const { user } = await enter();
    hide("hidden");
    hide("visible");
    expect(await screen.findByText(/This is warning 1 of 2/)).toBeInTheDocument();
    expect(screen.getByText("Leaves: 1 of 3")).toBeInTheDocument();
    const back = screen.getByRole("button", { name: "Continue without full screen" });
    expect(back).toHaveFocus();
    await user.click(back);
    expect(screen.queryByText(/This is warning 1 of 2/)).toBeNull();
    server.use(
      http.post(`${API}/coding-attempts/s1/focus-events`, () => {
        attempt = finished({ session: result({ ended_by: "FOCUS_LIMIT" }) });
        return pulse(3, "ENDED");
      }),
    );
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 6000); // past the 5 s that count as one
    hide("hidden");
    hide("visible");
    expect(
      await screen.findByText(/ended because you left it three times/, {}, SLOW),
    ).toBeInTheDocument();
  });

  it("stays open when a submission fails", async () => {
    server.use(
      http.post(`${API}/coding-challenges/c9/submissions`, () =>
        refuse(429, "RATE_LIMITED", "Too many submissions."),
      ),
    );
    const { user } = await enter();
    await user.click(screen.getByRole("button", { name: "Submit" }));
    await user.click(await screen.findByRole("button", { name: "Submit solution" }));
    expect(await screen.findByText("Not submitted")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Your code", hidden: true })).toBeInTheDocument();
  });

  it("ends by itself when the time runs out", async () => {
    attempt = { ...base, content: content({ deadline_at: minutes(0.02) }) };
    server.use(
      http.put(`${API}/coding-attempts/s1/autosave`, () => {
        attempt = finished({ session: result({ ended_by: "EXPIRED" }) });
        return refuse(409, "DEADLINE_PASSED", "Time’s up.");
      }),
    );
    page();
    expect(await screen.findByText("Ending the session…", {}, SLOW)).toBeInTheDocument();
    attempt = finished({ session: result({ ended_by: "EXPIRED" }) });
    expect(
      await screen.findByText("Time’s up. Your last saved code was submitted.", {}, SLOW),
    ).toBeInTheDocument();
  });

  it("explains a resume that was refused", async () => {
    server.use(
      http.post(`${API}/coding-attempts/s1/resume`, () =>
        refuse(409, "ATTEMPT_CLOSED", "This session has ended."),
      ),
    );
    const user = userEvent.setup();
    page();
    const go = await screen.findByRole("button", { name: "Continue session" });
    await user.click(go);
    expect(await screen.findByText("This session has ended.")).toBeInTheDocument();
  });
});

describe("the result", () => {
  it.each([
    ["a voided session", { session: result({ voided: true, next_allowed_at: null }) }, [
      "Voided by an admin", "You can take another FastAPI assessment now.",
    ]],
    ["code that didn’t compile", {
      status: "COMPILE_ERROR", compile_output: "line 3: oops", results: [], passed: 0,
      session: result({ score: "0.000", hidden_passed: null, hidden_total: null }),
    }, ["Your code didn’t compile", "line 3: oops"]],
    ["our own error", {
      status: "ERROR", results: [], passed: null, total: null,
      session: result({ score: null, hidden_passed: null, hidden_total: null }),
    }, ["We couldn’t run your code. This attempt doesn’t count; try again."]],
  ] as [string, Partial<CodingAttempt>, string[]][])("shows %s", async (_name, over, texts) => {
    attempt = finished(over);
    page();
    for (const text of texts) expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByText(/Hidden tests/) === null).toBe(over.status !== undefined);
  }); // prettier-ignore

  it.each([
    [404, "We couldn’t find this assessment"],
    [500, "The assessment didn’t open"],
  ])("explains a %i", async (status, title) => {
    server.use(http.get(`${API}/coding-attempts/s1`, () => refuse(status, "X", "x")));
    page();
    expect(await screen.findByText(title)).toBeInTheDocument();
  });
});
