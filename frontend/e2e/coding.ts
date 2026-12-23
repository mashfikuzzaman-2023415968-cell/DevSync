/** Coding challenges for the E2E tests: their own skill and challenges, made through the admin
 * API as an admin would, and judged by the test stack's fake (which has no worker). */
import type { APIRequestContext, Browser, Page } from "@playwright/test";
import { apiSignIn, csrfHeaders } from "./fixtures";

export const STATEMENT =
  "Read one line of brackets and print `yes` if every bracket is closed in the right order, " +
  "otherwise `no`.\n\n```\n([]){}  yes\n([)]    no\n```\n\nAn empty line counts as balanced.";
export const STARTER = "def balanced(text):\n    return False\n\n\nprint(balanced(input()))\n";

/** Runs the queued judging jobs, as the worker would. */
export async function judgePending(request: APIRequestContext, baseURL: string): Promise<void> {
  const r = await request.post("/api/v1/__test__/coding/judge-pending", {
    headers: await csrfHeaders(request, baseURL),
  });
  if (!r.ok()) throw new Error(`judging failed: ${String(r.status())} ${await r.text()}`);
}

export interface CodingWorld {
  skill: string;
  skillId: string;
  /** The end of every name this run made. */
  tag: string;
  practice: string;
  scored: string[];
}

/** A skill with one practice and two scored challenges, all verified and active. */
export async function codingWorld(browser: Browser, baseURL: string): Promise<CodingWorld> {
  const context = await browser.newContext({ baseURL, ignoreHTTPSErrors: true });
  const page: Page = await context.newPage();
  try {
    await apiSignIn(page, baseURL, "ADMIN", "Content Admin");
    const send = async (method: "POST" | "PUT", path: string, data?: unknown) => {
      const r = await page.request.fetch(`/api/v1${path}`, {
        method,
        headers: await csrfHeaders(page.request, baseURL),
        ...(data === undefined ? {} : { data }),
      });
      if (!r.ok()) throw new Error(`${method} ${path}: ${String(r.status())} ${await r.text()}`);
      return (await r.json()) as { id: string };
    };
    const tag = String(Date.now()).slice(-7);
    const skill = `Brackets ${tag}`;
    const skillId = (await send("POST", "/admin/skills", { name: skill, domain: "BACKEND" })).id;
    const ids: string[] = [];
    for (const [title, purpose] of [
      ["Balanced brackets", "PRACTICE"],
      ["Longest balanced part", "ASSESSMENT"],
      ["Brackets with a budget", "ASSESSMENT"],
    ]) {
      const { id } = await send("POST", "/admin/coding-challenges", {
        skill_id: skillId,
        title: `${title} ${tag}`,
        statement_md: STATEMENT,
        language_id: 71,
        starter_code: STARTER,
        purpose,
      });
      const path = `/admin/coding-challenges/${id}`;
      await send("PUT", `${path}/tests`, {
        tests: ["([]){}", "([)]", "", "((", "{[()]}", "}{"].map((stdin, i) => ({
          stdin: `${stdin}\n`,
          expected_stdout: ["yes\n", "no\n", "yes\n", "no\n", "yes\n", "no\n"][i],
          hidden: i > 1,
        })),
      });
      await send("PUT", `${path}/solution`, { source: "print('reference')\n" });
      await send("POST", `${path}/verify`);
      ids.push(id);
    }
    await judgePending(page.request, baseURL);
    for (const id of ids) await send("POST", `/admin/coding-challenges/${id}/activate`);
    const [practice = "", ...scored] = ids;
    return { skill, skillId, tag, practice, scored };
  } finally {
    await context.close();
  }
}

/** Leave the page and come back: the signal a tab switch gives the focus guard. */
export async function leavePage(page: Page): Promise<void> {
  await page.evaluate(() => {
    for (const value of ["hidden", "visible"]) {
      Object.defineProperty(document, "visibilityState", { configurable: true, value });
      document.dispatchEvent(new Event("visibilitychange"));
    }
  });
}

/** A scored session finished through the API: started, left `leaves` times, saved twice and (when
 * the leaves didn't end it) submitted, then judged. Returns its id. */
export async function finishedSession(
  page: Page,
  baseURL: string,
  skillId: string,
  { leaves = 0, source = STARTER }: { leaves?: number; source?: string } = {},
): Promise<string> {
  const send = async (method: "POST" | "PUT", path: string, data: unknown, token = "") => {
    const r = await page.request.fetch(`/api/v1${path}`, {
      method,
      data,
      headers: { ...(await csrfHeaders(page.request, baseURL)), "X-Attempt-Token": token },
    });
    if (!r.ok()) throw new Error(`${method} ${path}: ${String(r.status())} ${await r.text()}`);
    return (await r.json()) as Record<string, string>;
  };
  const { attempt_id: id = "", token = "" } = await send("POST", "/coding-assessments", {
    skill_id: skillId,
    accept_rules: true,
    rules_version: 1,
  });
  const attempt = `/coding-attempts/${id}`;
  const open = (await (await page.request.get(`/api/v1${attempt}`)).json()) as {
    content: { challenge_id: string };
  };
  for (const part of [source.slice(0, source.length / 2), source]) {
    const body = { source: part, paste_blocked: 0, large_inserts: 0 };
    await send("PUT", `${attempt}/autosave`, body, token);
  }
  for (let seq = 1; seq <= leaves; seq += 1) {
    await send("POST", `${attempt}/focus-events`, { seq, type: "WINDOW_BLUR" }, token);
  }
  if (leaves < 3) {
    const path = `/coding-challenges/${open.content.challenge_id}/submissions`;
    await send("POST", path, { attempt_id: id, source }, token);
  }
  await judgePending(page.request, baseURL);
  return id;
}

/** Replace the code with real key presses, a line at a time. `insertText` with several lines makes
 * Chrome add an inline style, which the CSP blocks and reports; no keyboard does that. */
export async function typeInEditor(page: Page, text: string): Promise<void> {
  const editor = page.getByRole("textbox", { name: "Your code" });
  await editor.click();
  await page.keyboard.press("Control+a");
  await page.keyboard.press("Delete");
  await page.keyboard.type(text);
}
