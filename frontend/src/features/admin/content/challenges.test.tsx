/** Coding challenges in Content (§13.5 screen 53; D313, D327, D345): adding and editing with the
 * purpose and duration, the tests checked as a set, a background refresh keeping what is typed,
 * verifying through a job, going live and back, and locked challenges being read-only. */
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { AdminSkill, ChallengeSolution, ChallengeTest, CodingChallenge } from "@/api/types";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";

import AdminContent from "./AdminContent";

const API = "https://testserver/api/v1";
const ONE = `${API}/admin/coding-challenges/c1`;
const skill: AdminSkill = {
  id: "s1",
  name: "FastAPI",
  domain: "BACKEND",
  active: true,
  questions: 40,
  developers: 12,
};
const draft: CodingChallenge = {
  id: "c1",
  title: "Two sums",
  statement_md: "Return the indices of two numbers that add up to the target.",
  skill: "FastAPI",
  skill_id: "s1",
  language_id: 71,
  time_limit_ms: 2000,
  memory_limit_kb: 128000,
  starter_code: "",
  purpose: "ASSESSMENT",
  duration_minutes: 30,
  active: false,
  samples: 0,
  hidden: 0,
  has_solution: false,
  verified: false,
  locked: false,
  updated_at: "2026-12-05T06:00:00Z",
};
const ready: CodingChallenge = { ...draft, samples: 1, hidden: 3, has_solution: true };
const four: ChallengeTest[] = [1, 2, 3, 4].map((n) => ({
  position: n,
  stdin: `in ${String(n)}`,
  expected_stdout: `out ${String(n)}`,
  hidden: n > 1,
}));
const unsolved: ChallengeSolution = {
  source: "",
  verified: false,
  verified_at: null,
  last_check: null,
};
const fail = (status: number, message: string) =>
  HttpResponse.json({ error: { code: "INVALID_STATE", message, request_id: "req_x" } }, { status });

let list: CodingChallenge[];
let tests: ChallengeTest[];
let solution: ChallengeSolution;

beforeEach(() => {
  list = [];
  tests = [];
  solution = unsolved;
  server.use(
    http.get(
      `${API}/auth/csrf`,
      () => new HttpResponse(null, { headers: { "X-CSRF-Token": "t.s" } }),
    ),
    http.get(`${API}/admin/skills`, () => HttpResponse.json([skill])),
    http.get(`${API}/admin/coding-challenges`, () => HttpResponse.json(list)),
    http.get(`${ONE}/tests`, () => HttpResponse.json(tests)),
    http.get(`${ONE}/solution`, () => HttpResponse.json(solution)),
  );
});

async function show() {
  const user = userEvent.setup();
  const view = renderRoutes(
    [{ path: "/admin/content", element: <AdminContent /> }],
    "/admin/content",
  );
  await user.click(screen.getByRole("tab", { name: "Coding challenges" }));
  return { user, view };
}

async function openTests() {
  const { user, view } = await show();
  await user.click(await screen.findByRole("button", { name: "Tests and solution for Two sums" }));
  const dialog = within(await screen.findByRole("dialog"));
  await dialog.findByRole("heading", { name: "Tests" });
  return { user, view, dialog };
}

describe("the list and the description", () => {
  it("adds a challenge, then edits it and says why a change was refused", async () => {
    const sent: unknown[] = [];
    server.use(
      http.post(`${API}/admin/coding-challenges`, async ({ request }) => {
        sent.push(await request.json());
        list = [draft];
        return HttpResponse.json(draft, { status: 201 });
      }),
      http.patch(ONE, async ({ request }) => {
        sent.push(await request.json());
        return sent.length === 2
          ? fail(422, "The time limit is too long.")
          : HttpResponse.json(draft);
      }),
    );
    const { user } = await show();
    expect(await screen.findByText("No challenges yet")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Add challenge" }));
    let dialog = within(await screen.findByRole("dialog"));
    const save = dialog.getByRole("button", { name: "Add challenge" });
    await user.type(dialog.getByLabelText("Title"), "Two sums");
    expect(save).toBeDisabled(); // the statement needs 20 characters
    await user.type(dialog.getByLabelText("Statement"), draft.statement_md);
    await user.click(dialog.getByRole("radio", { name: /Scored/ }));
    await user.clear(dialog.getByLabelText("Session length (minutes)"));
    await user.type(dialog.getByLabelText("Session length (minutes)"), "30");
    await user.click(save);
    expect(await screen.findByText("Two sums")).toBeInTheDocument();
    expect(sent[0]).toEqual({
      title: "Two sums",
      statement_md: draft.statement_md,
      starter_code: "",
      language_id: 71,
      time_limit_ms: 2000,
      memory_limit_kb: 128000,
      purpose: "ASSESSMENT",
      duration_minutes: 30,
      skill_id: "s1",
    });
    expect(
      screen.getByText("Scored for FastAPI, Python 3.8, 30 minutes, 0 sample and 0 hidden tests"),
    ).toBeInTheDocument();
    expect(screen.getByText("Draft")).toBeInTheDocument();
    expect(screen.getByText("Needs its tests.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Edit Two sums" }));
    dialog = within(await screen.findByRole("dialog", { name: "Edit “Two sums”" }));
    expect(dialog.queryByLabelText("Skill")).toBeNull(); // the skill is fixed once added
    const time = dialog.getByLabelText("Time limit (ms)");
    await user.clear(time);
    await user.type(time, "90000");
    await user.click(dialog.getByRole("button", { name: "Save challenge" }));
    expect(await dialog.findByText("The time limit is too long.")).toBeInTheDocument();
    await user.clear(time);
    await user.type(time, "1500");
    await user.click(dialog.getByRole("button", { name: "Save challenge" }));
    await expect.poll(() => screen.queryByRole("dialog")).toBeNull();
    expect(sent[2]).toMatchObject({ time_limit_ms: 1500 });
  });

  it("sends only the title and duration of a locked challenge", async () => {
    list = [{ ...ready, verified: true, active: true, locked: true }];
    const sent: unknown[] = [];
    server.use(
      http.patch(ONE, async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json(list[0]);
      }),
    );
    const { user } = await show();
    await user.click(await screen.findByRole("button", { name: "Edit Two sums" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("Only the title and duration can change now")).toBeInTheDocument();
    expect(dialog.getByLabelText("Statement")).toBeDisabled();
    await user.type(dialog.getByLabelText("Title"), " again");
    await user.click(dialog.getByRole("button", { name: "Save challenge" }));
    await expect.poll(() => sent).toEqual([{ title: "Two sums again", duration_minutes: 30 }]);
  });

  it("goes live once verified, and back; a refusal leaves it as it was", async () => {
    list = [{ ...ready, verified: true }];
    let refuse = true;
    server.use(
      http.post(`${ONE}/activate`, () => {
        if (refuse) return fail(409, "Its skill is inactive.");
        list = [{ ...ready, verified: true, active: true, locked: true }];
        return HttpResponse.json(list[0]);
      }),
      http.post(`${ONE}/deactivate`, () => {
        list = [{ ...ready, verified: true }];
        return HttpResponse.json(list[0]);
      }),
    );
    const { user } = await show();
    const activate = await screen.findByRole("button", { name: "Activate Two sums" });
    await user.click(activate);
    expect(screen.getByText("Verified")).toBeInTheDocument();
    refuse = false;
    await user.click(await screen.findByRole("button", { name: "Activate Two sums" }));
    expect(await screen.findByText("Active")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Deactivate Two sums" }));
    expect(await screen.findByText("Verified")).toBeInTheDocument();
  });

  it("says what a draft still needs, and hides activation until it is verified", async () => {
    list = [
      { ...ready, id: "c2", title: "B", has_solution: false, purpose: "PRACTICE" },
      { ...ready, id: "c3", title: "C" },
    ];
    await show();
    expect(await screen.findByText("Needs a reference solution.")).toBeInTheDocument();
    expect(
      screen.getByText("Its solution isn’t verified against the current tests."),
    ).toBeInTheDocument();
    expect(screen.getByText(/^Practice for FastAPI, Python 3.8, 1 sample/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Activate/ })).toBeNull();
  });

  it("offers a retry when the challenges fail to load, and no adding without a skill", async () => {
    server.use(
      http.get(`${API}/admin/skills`, () => HttpResponse.json([])),
      http.get(`${API}/admin/coding-challenges`, () => fail(500, "x")),
    );
    await show();
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add challenge" })).toBeNull();
  });
});

describe("tests and the reference solution", () => {
  it("checks the tests as a set before sending the whole list", async () => {
    list = [draft];
    let sent: unknown;
    server.use(
      http.put(`${ONE}/tests`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(four);
      }),
    );
    const { user, dialog } = await openTests();
    const add = dialog.getByRole("button", { name: "Add test" });
    for (let i = 0; i < 4; i += 1) await user.click(add); // two samples, two hidden
    await user.click(dialog.getByRole("button", { name: "Save tests" }));
    expect(await dialog.findByText(/^Use 4 to 10 tests/)).toBeInTheDocument();
    expect(sent).toBeUndefined();
    await user.click(dialog.getByRole("switch", { name: "Test 2 is hidden" }));
    await user.type(dialog.getAllByLabelText("Input")[0] as HTMLElement, "  1 2 ");
    await user.click(dialog.getByRole("button", { name: "Save tests" }));
    await expect.poll(() => sent).toBeDefined();
    expect((sent as { tests: unknown[] }).tests).toEqual([
      { stdin: "  1 2 ", expected_stdout: "", hidden: false }, // spaces are data
      { stdin: "", expected_stdout: "", hidden: true },
      { stdin: "", expected_stdout: "", hidden: true },
      { stdin: "", expected_stdout: "", hidden: true },
    ]);
  });

  it("keeps what is typed when the list is refreshed in the background", async () => {
    list = [ready];
    tests = four;
    solution = { ...unsolved, source: "print(1)" };
    const { user, view, dialog } = await openTests();
    const input = dialog.getAllByLabelText("Input")[0] as HTMLElement;
    const code = dialog.getByLabelText("Solution code");
    await user.type(input, " mine");
    await user.type(code, " # mine");
    tests = four.map((t) => ({ ...t, stdin: `new ${String(t.position)}` }));
    solution = { ...unsolved, source: "print(2)" };
    await act(() => view.client.invalidateQueries());
    await expect.poll(() => dialog.getAllByLabelText("Input")[1]).toHaveValue("new 2");
    expect(dialog.getAllByLabelText("Input")[0]).toHaveValue("in 1 mine");
    expect(code).toHaveValue("print(1) # mine");
  });

  it("removes a test and shows why a save was refused", async () => {
    list = [ready];
    tests = [...four, { ...(four[3] as ChallengeTest), position: 5 }];
    server.use(http.put(`${ONE}/tests`, () => fail(409, "Deactivate this challenge first.")));
    const { user, dialog } = await openTests();
    await user.click(dialog.getByRole("button", { name: "Remove test 5" }));
    expect(dialog.getAllByLabelText("Input")).toHaveLength(4);
    await user.click(dialog.getByRole("button", { name: "Save tests" }));
    expect(await dialog.findByText("Deactivate this challenge first.")).toBeInTheDocument();
  });

  it("saves the solution, verifies it in a job and shows each test", async () => {
    list = [{ ...ready, has_solution: false }];
    tests = four;
    let polls = 0;
    server.use(
      http.put(`${ONE}/solution`, async ({ request }) => {
        solution = { ...unsolved, ...((await request.json()) as { source: string }) };
        list = [ready];
        return HttpResponse.json(solution);
      }),
      http.post(`${ONE}/verify`, () => HttpResponse.json({ job_id: "j1" }, { status: 202 })),
      http.get(`${API}/jobs/j1`, () => {
        polls += 1;
        const done = polls > 1;
        if (done)
          solution = {
            ...solution,
            last_check: {
              status: "FAILED",
              at: "2026-12-20T06:00:00Z",
              compile_output: null,
              tests: [
                { position: 1, verdict: "PASSED", time_ms: 12, memory_kb: 9000 },
                { position: 2, verdict: "TIME_LIMIT", time_ms: null, memory_kb: null },
              ],
            },
          };
        return HttpResponse.json({
          id: "j1",
          type: "coding.verify",
          status: done ? "SUCCEEDED" : "RUNNING",
          progress: 0,
          error_code: null,
          created_at: "2026-12-20T06:00:00Z",
          started_at: null,
          finished_at: null,
        });
      }),
    );
    const { user, dialog } = await openTests();
    const verify = dialog.getByRole("button", { name: "Verify solution" });
    expect(verify).toBeDisabled();
    await user.type(dialog.getByLabelText("Solution code"), "print(1)");
    expect(verify).toBeDisabled(); // only what is saved is verified
    await user.click(dialog.getByRole("button", { name: "Save solution" }));
    await expect.poll(() => verify).toBeEnabled();
    await user.click(verify);
    expect(await dialog.findByText("Running the solution against every test…")).toBeInTheDocument();
    expect(
      await dialog.findByText("The solution failed some tests", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(dialog.getByText("Test 1: Passed, 12 ms, 9000 KB")).toBeInTheDocument();
    expect(dialog.getByText("Test 2: Too slow (over 2 s)")).toBeInTheDocument();
  });

  it("says when a check can't start or didn't finish, and shows compiler output", async () => {
    list = [ready];
    tests = four;
    solution = {
      ...unsolved,
      source: "x",
      last_check: {
        status: "COMPILE_ERROR",
        at: "2026-12-20T06:00:00Z",
        compile_output: "line 1: oops",
        tests: [],
      },
    };
    let refuse = true;
    server.use(
      http.post(`${ONE}/verify`, () =>
        refuse ? fail(409, "Add the tests first.") : HttpResponse.json({ job_id: "j1" }),
      ),
      http.get(`${API}/jobs/j1`, () => HttpResponse.json({ id: "j1", status: "FAILED" })),
    );
    const { user, dialog } = await openTests();
    expect(dialog.getByText("line 1: oops")).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Verify solution" }));
    expect(await dialog.findByText("Add the tests first.")).toBeInTheDocument();
    refuse = false;
    await user.click(dialog.getByRole("button", { name: "Verify solution" }));
    expect(await dialog.findByText("The check didn’t finish. Verify again.")).toBeInTheDocument();
  });

  it("is read-only while the challenge is live", async () => {
    list = [{ ...ready, verified: true, active: true, locked: true }];
    tests = four;
    solution = { ...unsolved, source: "x", verified: true };
    const { dialog } = await openTests();
    expect(dialog.getByText("Read-only for now")).toBeInTheDocument();
    expect(dialog.getAllByLabelText("Input")[0]).toBeDisabled();
    expect(dialog.getByLabelText("Solution code")).toBeDisabled();
    for (const name of ["Add test", "Save tests", "Save solution"])
      expect(dialog.queryByRole("button", { name })).toBeNull();
  });

  it("offers a retry when the tests fail to load", async () => {
    list = [ready];
    server.use(http.get(`${ONE}/tests`, () => fail(500, "x")));
    const { user } = await show();
    await user.click(
      await screen.findByRole("button", { name: "Tests and solution for Two sums" }),
    );
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
