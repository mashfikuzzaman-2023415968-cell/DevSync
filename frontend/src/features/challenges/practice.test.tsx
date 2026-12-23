/** Practising a coding challenge (§13.5 screen 14; D312, D326): the list, the task as plain text,
 * running against the samples or your own input, every way a run can end, the reset, and the
 * keyboard separator. */
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import type { CodingAttempt, CodingTestResult, PracticeChallenge } from "@/api/types";
import { editorOf, typeCode } from "@/test/editor";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { CodingSection } from "./CodingSection";
import PracticePage from "./PracticePage";

const API = "https://testserver/api/v1";
const challenge: PracticeChallenge = {
  id: "c1",
  title: "Sum of a list",
  skill: "FastAPI",
  language_id: 71,
  statement_md: "Print the sum.\n```\n<b>not html</b>\n```",
  starter_code: "# start\n",
  time_limit_ms: 2000,
  memory_limit_kb: 131072,
  samples: [
    { ordinal: 1, stdin: "1 2\n", expected_stdout: "3\n" },
    { ordinal: 2, stdin: "", expected_stdout: "0\n" },
  ],
};
const line = (ordinal: number, over: Partial<CodingTestResult> = {}): CodingTestResult => ({
  ordinal,
  verdict: "PASSED",
  time_ms: 20,
  memory_kb: 9000,
  stdout: "3\n",
  stderr: "",
  truncated: false,
  ...over,
});
const passed: CodingAttempt = {
  id: "a1",
  skill: "FastAPI",
  scored: false,
  status: "PASSED",
  custom_input: false,
  results: [line(1), line(2, { stdout: "0\n" })],
  passed: 2,
  total: 2,
  compile_output: null,
  message: null,
  submitted_at: "2026-12-20T06:00:00Z",
  judged_at: "2026-12-20T06:00:02Z",
};
const fail = (status: number, message: string) =>
  HttpResponse.json({ error: { code: "X", message, request_id: "req_x" } }, { status });

let outcome: CodingAttempt;
let sent: unknown[];
beforeEach(() => {
  outcome = passed;
  sent = [];
  window.localStorage.clear();
  server.use(
    http.get(
      `${API}/auth/csrf`,
      () => new HttpResponse(null, { headers: { "X-CSRF-Token": "t.s" } }),
    ),
    http.get(`${API}/coding-challenges/c1`, () => HttpResponse.json(challenge)),
    http.post(`${API}/coding-challenges/c1/runs`, async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json({ attempt_id: "a1", job_id: "j1" }, { status: 202 });
    }),
    http.get(`${API}/coding-attempts/a1`, () => HttpResponse.json(outcome)),
  );
});

async function open() {
  const user = userEvent.setup();
  renderRoutes(
    [{ path: "/dev/challenges/code/:challengeId", element: <PracticePage /> }],
    "/dev/challenges/code/c1",
  );
  const editor = await screen.findByRole("textbox", { name: "Your code" });
  return { user, editor };
}

describe("the task and the editor", () => {
  it("shows the statement as text, the limits and the samples", async () => {
    await open();
    expect(screen.getByRole("heading", { level: 1, name: "Sum of a list" })).toBeInTheDocument();
    expect(screen.getByText("<b>not html</b>").tagName).toBe("PRE");
    expect(screen.getByText(/Python 3.8, 2 s, 128 MB per test/)).toBeInTheDocument();
    const task = within(screen.getByRole("region", { name: "Task" }));
    expect(task.getAllByText("Expected output")).toHaveLength(2);
    expect(task.getByText("(nothing)")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Submit/ })).toBeNull(); // practice has none
  });

  it("resets to the starter code after asking", async () => {
    const { user, editor } = await open();
    typeCode(editor, "print(1)");
    await user.click(screen.getByRole("button", { name: "Reset to starter code" }));
    await user.click(await screen.findByRole("button", { name: "Reset code" }));
    await waitFor(() => {
      expect(editorOf(editor).state.doc.toString()).toBe("# start\n");
    });
  });

  it("moves the separator with the keyboard and remembers it", async () => {
    await open();
    const bar = screen.getByRole("separator");
    expect(bar).toHaveAttribute("aria-valuenow", "40");
    for (const key of ["ArrowRight", "ArrowRight", "ArrowLeft", "x"])
      fireEvent.keyDown(bar, { key });
    expect(bar).toHaveAttribute("aria-valuenow", "42");
    fireEvent.keyDown(bar, { key: "End" });
    expect(window.localStorage.getItem("devsync:code-split")).toBe("65");
    fireEvent.keyDown(bar, { key: "Home" });
    expect(bar).toHaveAttribute("aria-valuenow", "25");
  });
});

describe("running code", () => {
  it("runs against the samples and shows each verdict", async () => {
    const { user, editor } = await open();
    typeCode(editor, "print(3)");
    await user.click(screen.getByRole("button", { name: "Run" }));
    expect(screen.getByText("Running your code…")).toBeInTheDocument();
    expect(await screen.findByText("All tests passed", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText("Sample 2: Passed")).toBeInTheDocument();
    expect(sent).toEqual([{ source: "print(3)" }]);
  });

  it("shows a wrong output line by line", async () => {
    outcome = {
      ...passed,
      status: "FAILED",
      passed: 1,
      results: [line(1, { verdict: "WRONG_ANSWER", stdout: "4\nextra", stderr: "warn" }), line(2)],
    };
    const { user } = await open();
    await user.click(screen.getByRole("button", { name: "Run" }));
    expect(
      await screen.findByText("1 of 2 tests passed", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Sample 1: Wrong output")).toBeInTheDocument();
    expect(screen.getAllByText("Different")).toHaveLength(2);
    expect(screen.getByText("(no line)")).toBeInTheDocument();
    expect(screen.getByText("warn")).toBeInTheDocument();
  });

  it("runs on your own input", async () => {
    outcome = {
      ...passed,
      custom_input: true,
      passed: null,
      total: null,
      results: [line(0, { stdout: "mine", truncated: true })],
    };
    const { user } = await open();
    await user.click(screen.getByRole("tab", { name: "Custom input" }));
    await user.click(screen.getByRole("switch", { name: /Run my code on this input/ }));
    await user.type(screen.getByLabelText("Your input"), "5 6");
    await user.click(screen.getByRole("button", { name: "Run on my input" }));
    expect(
      await screen.findByText("Your code ran on your input.", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("mine")).toBeInTheDocument();
    expect(screen.getByText("Cut off after 64 KB.")).toBeInTheDocument();
    expect(sent).toEqual([{ source: "# start\n", stdin: "5 6" }]);
  });

  it("shows the compiler's output and a judge that couldn't run", async () => {
    outcome = { ...passed, status: "COMPILE_ERROR", results: [], compile_output: "line 3: oops" };
    const { user } = await open();
    await user.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("line 3: oops", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText("Your code didn’t compile")).toBeInTheDocument();
    outcome = { ...passed, status: "ERROR", results: [], message: "The code runner is busy." };
    await user.click(screen.getByRole("button", { name: "Run" }));
    expect(
      await screen.findByText("The code runner is busy.", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
  });

  it("keeps waiting through a lost connection", async () => {
    let first = true;
    server.use(
      http.get(`${API}/coding-attempts/a1`, () => {
        if (!first) return HttpResponse.json(passed);
        first = false;
        return HttpResponse.error();
      }),
    );
    const { user } = await open();
    await user.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("All tests passed", {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("says why a run was refused, and checks the code before sending", async () => {
    server.use(
      http.post(`${API}/coding-challenges/c1/runs`, () => {
        sent.push("refused");
        return fail(409, "Your last run is still going.");
      }),
    );
    const { user, editor } = await open();
    await user.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("Your last run is still going.")).toBeInTheDocument();
    typeCode(editor, "  ");
    await user.click(screen.getByRole("button", { name: "Run" }));
    typeCode(editor, "x".repeat(70_000));
    await user.click(screen.getByRole("button", { name: "Run" }));
    expect(sent).toEqual(["refused"]);
  });
});

describe("the list and failures", () => {
  const list = () =>
    renderRoutes([{ path: "/dev/challenges", element: <CodingSection /> }], "/dev/challenges");

  it("links each practice challenge", async () => {
    server.use(
      http.get(`${API}/coding-challenges`, () =>
        HttpResponse.json({
          skills: [],
          practice: [{ id: "c1", title: "Sum of a list", skill: "FastAPI", language_id: 71 }],
        }),
      ),
    );
    list();
    expect(await screen.findByRole("link", { name: "Practise Sum of a list" })).toHaveAttribute(
      "href",
      "/dev/challenges/code/c1",
    );
    expect(screen.getByText("FastAPI, Python 3.8")).toBeInTheDocument();
  });

  it("says when there are none, and offers a retry on an error", async () => {
    let broken = true;
    server.use(
      http.get(`${API}/coding-challenges`, () =>
        broken ? fail(500, "x") : HttpResponse.json({ skills: [], practice: [] }),
      ),
    );
    const user = userEvent.setup();
    list();
    const retry = await screen.findByRole("button", { name: "Try again" });
    broken = false;
    await user.click(retry);
    expect(await screen.findByText("No coding challenges yet")).toBeInTheDocument();
  });

  it.each([
    [404, "This challenge isn’t available"],
    [500, "The challenge didn’t load"],
  ])("explains a %i", async (status, title) => {
    server.use(http.get(`${API}/coding-challenges/c1`, () => fail(status, "x")));
    renderRoutes(
      [{ path: "/dev/challenges/code/:challengeId", element: <PracticePage /> }],
      "/dev/challenges/code/c1",
    );
    expect(await screen.findByText(title)).toBeInTheDocument();
    expect(Boolean(screen.queryByRole("button", { name: "Try again" }))).toBe(status === 500);
  });
});
