/**
 * Phase 13 end to end (spec §17 Phase 13; D330, D331): every test makes its own people, skill and
 * challenges, and the judging jobs run through a test route because the test stack has no worker.
 * 1. a developer practises, then takes a scored session: the rules are accepted first, one leave
 *    warns, text from outside isn't pasted, one submission; the result counts the hidden tests and
 *    the score is on the public profile;
 * 2. an admin finds a session that ended after three leaves, replays how the code was written and
 *    marks it reviewed;
 * 3. the team lead tries a hostile repository address, links a public one and syncs it.
 * Layout at three widths, axe and the strict CSP are checked on each screen, the editor included.
 */
import type { Page } from "@playwright/test";
import { codingWorld, finishedSession, judgePending, leavePage, typeInEditor } from "./coding";
import { apiSignIn, csrfHeaders, watchPage } from "./fixtures";
import { problems } from "./screen-problems";
import { signInAsBidder, startedProject } from "./stateful-screens";
import { expect, test } from "./test";

const LOAD = { timeout: 20_000 };

async function pasteFromOutside(page: Page): Promise<void> {
  await page.evaluate(() => {
    const clipboardData = new DataTransfer();
    clipboardData.setData("text/plain", "copied from elsewhere");
    document
      .querySelector(".cm-content")
      ?.dispatchEvent(
        new ClipboardEvent("paste", { clipboardData, bubbles: true, cancelable: true }),
      );
  });
}

test("Phase 13: practice, then a scored coding session that counts on the profile @e2e", async ({
  page,
  baseURL,
  browser,
}) => {
  test.setTimeout(180_000);
  const base = baseURL ?? "";
  // The focus layout, as in role-assessment: leaving full screen would be a leave of its own.
  await page.addInitScript(() => {
    (Element.prototype as { requestFullscreen?: unknown }).requestFullscreen = undefined;
  });
  const w = await codingWorld(browser, base);
  const watch = await watchPage(page, new URL(base).origin);
  await page.setViewportSize({ width: 1440, height: 900 });
  const dev = await apiSignIn(page, base, "DEVELOPER", "Nadia Rahman");
  const editor = page.getByRole("textbox", { name: "Your code" });

  await page.goto("/dev/challenges");
  await page.getByRole("link", { name: `Practise Balanced brackets ${w.tag}` }).click();
  await expect(editor).toBeVisible(LOAD);
  const ran = page.waitForResponse((r) => r.url().endsWith("/runs") && r.status() === 202);
  await page.getByRole("button", { name: "Run" }).click();
  await ran;
  await judgePending(page.request, base);
  await expect(page.getByText("All tests passed")).toBeVisible(LOAD);
  expect(await problems(page)).toEqual([]);

  await page.goto("/dev/challenges");
  await page.getByRole("button", { name: `Start the ${w.skill} coding assessment` }).click();
  const consent = page.getByRole("dialog", { name: "Before you start" });
  const start = consent.getByRole("button", { name: "Start assessment" });
  await expect(start).toBeDisabled();
  await consent.getByRole("checkbox", { name: "I understand and agree" }).click();
  await start.click();
  await expect(editor).toBeVisible(LOAD);

  await leavePage(page);
  await expect(page.getByText(/This is warning 1 of 2/)).toBeVisible(LOAD);
  await page.getByRole("button", { name: /Return to full screen|Continue without/ }).click();

  await typeInEditor(page, "# devsync-fake: fail 1\nprint('yes')\n");
  await pasteFromOutside(page);
  await expect(
    page.getByText("Paste from outside the editor is turned off in scored sessions.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(editor).not.toContainText("copied from elsewhere");

  await page.getByRole("button", { name: "Submit", exact: true }).click();
  const sent = page.waitForResponse((r) => r.url().endsWith("/submissions"));
  await page.getByRole("button", { name: "Submit solution" }).click();
  expect((await sent).status()).toBe(202);
  await judgePending(page.request, base);
  await expect(page.getByRole("heading", { name: "5 of 6 tests passed" })).toBeVisible(LOAD);
  await expect(page.getByText(/Hidden tests: \d of 4 passed/)).toBeVisible();
  await expect(page.getByText("Added to your profile.")).toBeVisible();
  expect(await problems(page)).toEqual([]);

  await page.goto(`/d/${dev.userId}`);
  await expect(page.getByLabel(`${w.skill} test score`)).toBeVisible(LOAD);
  expect(await watch.violations()).toEqual([]);
  expect(watch.consoleErrors).toEqual([]);
  expect(watch.foreign).toEqual([]);
});

test("Phase 13: an admin reviews a session that ended after three leaves @e2e", async ({
  page,
  baseURL,
  browser,
}) => {
  test.setTimeout(120_000);
  const base = baseURL ?? "";
  const w = await codingWorld(browser, base);
  await apiSignIn(page, base, "DEVELOPER", "Tanvir Ahmed");
  const source = "def balanced(text):\n    return True\n\n\nprint('yes')\n";
  const id = await finishedSession(page, base, w.skillId, { leaves: 3, source });

  const watch = await watchPage(page, new URL(base).origin);
  await apiSignIn(page, base, "ADMIN", "Review Admin");
  await page.goto("/admin/assessments?kind=coding");
  const row = page.getByRole("listitem").filter({ hasText: w.skill });
  await expect(row).toContainText("left the page 3 times", LOAD);
  await row.getByRole("link", { name: /^Open/ }).click();
  await page.waitForURL(`**/admin/assessments/coding/${id}`);
  await expect(page.getByRole("heading", { name: "How the code was written" })).toBeVisible(LOAD);
  await expect(page.getByText("window blur")).toHaveCount(3);
  const version = page.getByRole("slider", { name: "Saved version" });
  await expect(page.getByText("print('yes')")).toBeVisible(LOAD);
  await version.focus();
  await page.keyboard.press("Home");
  await expect(page.getByText("print('yes')")).toHaveCount(0);
  await expect(page.getByText(/def balanced/)).toBeVisible(LOAD);
  expect(await problems(page)).toEqual([]);
  await page.getByRole("button", { name: "Mark reviewed" }).click();
  await expect(page.getByRole("button", { name: "Reviewed", exact: true })).toBeDisabled(LOAD);
  expect(await watch.violations()).toEqual([]);
  expect(watch.consoleErrors).toEqual([]);
});

test("Phase 13: the lead links a repository and the team's GitHub work shows @e2e", async ({
  page,
  baseURL,
  browser,
}) => {
  test.setTimeout(180_000);
  const base = baseURL ?? "";
  const { projectId, bidders, lead } = await startedProject(page, base);
  const context = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: base });
  const leader = await context.newPage();
  await signInAsBidder(leader, base, bidders, lead);
  const named = await leader.request.patch("/api/v1/me/developer-profile", {
    data: { github_username: "nadia-dev" },
    headers: await csrfHeaders(leader.request, base),
  });
  expect(named.status()).toBe(200);
  const watch = await watchPage(leader, new URL(base).origin);
  await leader.goto(`/w/${projectId}/evidence`);
  const address = leader.getByLabel("GitHub repository");
  await expect(address).toBeVisible(LOAD);
  await address.fill("https://github.com@evil.com/a/b");
  await leader.getByRole("button", { name: "Link repository" }).click();
  await expect(leader.getByText(/Enter a GitHub repository address like/)).toBeVisible();
  await address.fill("https://github.com/devsync-fixtures/inventory-board");
  await leader.getByRole("button", { name: "Link repository" }).click();
  await expect(leader.getByText("Not synced yet")).toBeVisible(LOAD);
  const synced = await leader.request.post(`/api/v1/__test__/github/sync/${projectId}`, {
    headers: await csrfHeaders(leader.request, base),
  });
  expect(await synced.json()).toEqual({ status: "OK" });
  await leader.reload();
  await expect(leader.getByText("Not linked to a team member")).toBeVisible(LOAD);
  const mine = leader.getByRole("row").filter({ hasText: "@nadia-dev" });
  await expect(mine.getByRole("cell").first()).toHaveText("2"); // merged pull requests
  expect(await problems(leader)).toEqual([]);
  expect(await watch.violations()).toEqual([]);
  // The one error a browser logs is the refused address's 422.
  expect(watch.consoleErrors.filter((e) => !e.includes("status of 422"))).toEqual([]);
  expect(watch.foreign).toEqual([]);
  await context.close();
});
