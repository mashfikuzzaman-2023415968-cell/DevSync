/**
 * Phase 12 end to end (spec §17 Phase 12 "E2E"; D266–D271, D286, D288): on a started project —
 * 1. the lead proposes a split of the first milestone and a member objects: a dispute opens in
 *    EVIDENCE with its snapshot; the client approves the work meanwhile (the payment is held);
 * 2. the objector reads the case at /disputes/:id and adds a statement; the lead answers; the case
 *    goes to an admin;
 * 3. an admin the test made signs in with TOTP, finds the case in the queue by the project's
 *    title, reads the evidence tabs, sets the new split, previews the postings and decides: the
 *    server asks for a step-up, the code is entered and the decision retried once;
 * 4. the payment is released (the payments overview shows the milestone paid).
 * A second test withdraws a quality dispute and sees the milestone back in review, and the
 * step-up dialog appears again after the step-up window is ended (the test route, no sleep).
 * A third has an admin read an R3 circle flag (the picture and its table) and confirm it with a
 * step-up (D272). A fourth opens every other new admin screen (dashboard, users, a user,
 * verifications, contests, projects, a project) and checks layout at three widths and axe on each.
 * Each request is awaited (D178); queue rows are found by this run's project title (the gate
 * runs this 12 times on one database); layout and axe run on the new screens.
 */
import AxeBuilder from "@axe-core/playwright";
import type { Browser, BrowserContext, Page } from "@playwright/test";
import { openSplitCaseFromWorkspace } from "./disputeFlow";
import { apiSignIn, csrfHeaders, seedUser, watchPage } from "./fixtures";
import { layoutProblems } from "./layout-checks";
import { type Bidder, signInAsBidder, startedProject } from "./stateful-screens";
import { expect, test } from "./test";

const LOAD = { timeout: 20_000 };
const STEP_UP_403 =
  /^Failed to load resource: the server responded with a status of 403 \((Forbidden)?\)$/;

/** The console errors without the one step-up 403 a browser may log (Firefox logs none). */
function withoutStepUp(errors: string[]): string[] {
  const at = errors.findIndex((e) => STEP_UP_403.test(e));
  return at === -1 ? errors : errors.filter((_, i) => i !== at);
}
const FIRST = "Requirements & design";

async function settled(page: Page): Promise<void> {
  await page.waitForFunction(() =>
    document
      .getAnimations()
      .every(
        (a) => a.playState !== "running" || a.effect?.getComputedTiming().iterations === Infinity,
      ),
  );
}

async function problems(page: Page): Promise<string[]> {
  const found: string[] = [];
  await settled(page);
  for (const [width, height, touch] of [
    [375, 667, true],
    [768, 1024, true],
    [1440, 900, false],
  ] as const) {
    await page.setViewportSize({ width, height });
    found.push(...(await page.evaluate(layoutProblems, { touch })).map((p) => `${String(width)}: ${p}`));
  } // prettier-ignore
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  found.push(
    ...axe.violations
      .filter((v) => v.impact === "serious" || v.impact === "critical")
      .map((v) => `axe: ${v.id} ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  return found;
}

async function person(
  browser: Browser,
  baseURL: string,
  bidders: Map<string, Bidder>,
  name: string,
): Promise<{ ctx: BrowserContext; page: Page }> {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL });
  const page = await ctx.newPage();
  await signInAsBidder(page, baseURL, bidders, name);
  return { ctx, page };
}

async function act(page: Page, path: RegExp, click: () => Promise<void>): Promise<number> {
  const done = page.waitForResponse((r) => path.test(r.url()) && r.request().method() === "POST");
  await click();
  return (await done).status();
}

interface Money {
  milestones: { milestone_id: string; name: string; status: string; payment_stage: string;
                submission: { id: string } | null }[];
} // prettier-ignore

async function money(page: Page, projectId: string): Promise<Money> {
  return (await (await page.request.get(`/api/v1/projects/${projectId}/payments`)).json()) as Money;
}

async function api(page: Page, base: string, path: string, data?: unknown, key = false) {
  const headers = {
    ...(await csrfHeaders(page.request, base)),
    ...(key ? { "Idempotency-Key": crypto.randomUUID() } : {}),
  };
  const r = await page.request.post(path, { headers, data });
  if (!r.ok()) throw new Error(`${path} → ${String(r.status())} ${await r.text()}`);
  return r.status() === 204 ? null : ((await r.json()) as Record<string, unknown>);
}

/** A TOTP code for the step after the last one used (a code is single use, §14.4, D288): poll
 * the helper until the next step's code differs from `used`, never a fixed sleep. */
async function freshCode(page: Page, secret: string, used: string | null): Promise<string> {
  let code = "";
  await expect(async () => {
    const r = await page.request.get(`/api/v1/__test__/totp?secret=${secret}&offset=1`);
    code = ((await r.json()) as { code: string }).code;
    expect(code).not.toBe(used);
  }).toPass({ timeout: 45_000, intervals: [1_000] });
  return code;
}

async function projectTitle(page: Page, projectId: string): Promise<string> {
  const team = (await (await page.request.get(`/api/v1/projects/${projectId}/team`)).json()) as {
    project_title: string;
  };
  return team.project_title;
}

test("Phase 12: a split objection, statements, the admin's new split with step-up, payouts @e2e", async ({
  page,
  baseURL,
  browser,
}) => {
  test.setTimeout(600_000);
  const base = baseURL ?? "";
  const origin = new URL(base).origin;
  const { projectId, bidders, lead, members } = await startedProject(page, base);
  const title = await projectTitle(page, projectId);
  const leader = await person(browser, base, bidders, lead);
  const first = (await money(page, projectId)).milestones.find((m) => m.name === FIRST);
  const mid = first?.milestone_id ?? "";

  // 1. The lead proposes the suggested split; the other member objects on screen.
  await leader.page.goto(`/w/${projectId}/payments`);
  const panel = leader.page.locator("[id^='payments-']").filter({ has: leader.page.getByRole("heading", { name: FIRST }) }); // prettier-ignore
  await panel.getByRole("button", { name: "Propose split" }).click(LOAD);
  const editor = leader.page.getByRole("dialog");
  await editor.getByRole("button", { name: "Use the suggestion" }).click();
  expect(
    await act(leader.page, /\/split$/, () =>
      editor.getByRole("button", { name: "Propose split" }).click(),
    ),
  ).toBe(200);
  const split = (await (await leader.page.request.get(`/api/v1/milestones/${mid}/split`)).json()) as {
    members: { name: string; is_lead: boolean }[];
  }; // prettier-ignore
  const objectorName =
    split.members.find((m) => !m.is_lead)?.name ?? members.find((m) => m !== lead) ?? "";
  const objector = await person(browser, base, bidders, objectorName);
  const watch = await watchPage(objector.page, origin);
  await objector.page.goto(`/w/${projectId}/payments`);
  const mine = objector.page.locator("[id^='payments-']").filter({ has: objector.page.getByRole("heading", { name: FIRST }) }); // prettier-ignore
  await mine.getByRole("button", { name: "Object to split" }).click(LOAD);
  const objection = objector.page.getByRole("dialog");
  await objection
    .getByRole("textbox")
    .fill("I wrote most of the requirements; this split gives me too little.");
  expect(
    await act(objector.page, /\/object$/, () =>
      objection.getByRole("button", { name: "Object to split" }).click(),
    ),
  ).toBe(200);

  // The work goes on: the lead submits, the client approves with 5 stars; nothing is released.
  await api(leader.page, base, `/api/v1/milestones/${mid}/submissions`, { description: "Done." });
  const sub = (await money(page, projectId)).milestones.find((m) => m.name === FIRST)?.submission;
  await api(page, base, `/api/v1/submissions/${sub?.id ?? ""}/approve`, { rating: 5 }, true);
  expect((await money(page, projectId)).milestones.find((m) => m.name === FIRST)?.payment_stage).toBe("FROZEN"); // prettier-ignore

  // 2. The objector opens the case from the workspace's Disputes tab and adds a statement.
  await objector.page.bringToFront();
  await openSplitCaseFromWorkspace(objector.page);
  await expect(objector.page.getByRole("heading", { name: `Payment split: ${FIRST}` })).toBeVisible(LOAD); // prettier-ignore
  await expect(objector.page.getByText(/Evidence closes in/)).toBeVisible();
  expect(await problems(objector.page)).toEqual([]);
  const disputeUrl = objector.page.url();
  const disputeId = disputeUrl.split("/disputes/")[1] ?? "";
  await objector.page
    .getByRole("textbox", { name: /Your statement/ })
    .fill("The requirements document and the two workshops were mine; the board shows it.");
  expect(
    await act(objector.page, /\/statements$/, () =>
      objector.page.getByRole("button", { name: "Add statement" }).click(),
    ),
  ).toBe(201);
  await expect(objector.page.getByText("Statement added").first()).toBeVisible(LOAD);
  // The lead answers through the API: both parties have spoken, the case goes to an admin.
  await api(leader.page, base, `/api/v1/disputes/${disputeId}/statements`, {
    body: "The split follows the hours on the board.",
    file_ids: [],
  });
  await objector.page.bringToFront();
  await objector.page.reload();
  await expect(objector.page.getByText("With an admin").first()).toBeVisible(LOAD);

  // 3. An admin finds the case by this run's project title, reads the evidence, decides.
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: base });
  const admin = await ctx.newPage();
  const adminUser = await apiSignIn(admin, base, "ADMIN", "Tahmid Admin");
  const adminWatch = await watchPage(admin, origin);
  await admin.bringToFront();
  await admin.goto(`/admin/disputes?q=${encodeURIComponent(title)}`);
  await expect(
    admin.getByRole("link", { name: `Open the payment split dispute on ${title}` }).first(),
  ).toBeVisible(LOAD);
  // The shared test database holds earlier runs' cases with this title (oldest first, 25 a
  // page): open this run's one by its link, as the admins' notification does.
  await admin.goto(`/admin/disputes/${disputeId}`);
  await expect(admin.getByRole("heading", { name: `Payment split: ${title}` })).toBeVisible(LOAD);
  expect(await problems(admin)).toEqual([]);
  await admin.getByRole("tab", { name: "Evidence" }).click();
  await expect(admin.getByRole("tab", { name: /^Split/ })).toBeVisible(LOAD);
  const splitEvidence = admin.waitForResponse((r) => r.url().endsWith("/evidence/SPLIT"));
  await admin.getByRole("tab", { name: /^Split/ }).click();
  expect((await splitEvidence).status()).toBe(200);
  await expect(admin.getByText(/Captured .*, when the dispute opened/)).toBeVisible(LOAD);

  const decision = admin.locator("section, div").filter({ has: admin.getByRole("heading", { name: "Decision" }) }).last(); // prettier-ignore
  await decision.getByRole("button", { name: "Use these shares" }).click();
  await decision
    .getByRole("textbox", { name: /Reason/ })
    .fill("The board shows the objector wrote the requirements; their share rises to match.");
  expect(
    await act(admin, /\/preview$/, () =>
      decision.getByRole("button", { name: "Preview the effect" }).click(),
    ),
  ).toBe(200);
  await expect(decision.getByText(new RegExp(`Escrow of “${FIRST}”`))).toBeVisible(LOAD);
  // The sign-in used the current step's code; the step-up asks for the next one (D288).
  expect(
    await act(admin, /\/resolve$/, () => decision.getByRole("button", { name: "Decide" }).click()),
  ).toBe(403);
  const code = await freshCode(admin, adminUser.totpSecret ?? "", null);
  await admin
    .getByRole("textbox", { name: /Digit 1|Authenticator code/ })
    .first()
    .click();
  await admin.keyboard.type(code);
  expect(
    await act(admin, /\/resolve$/, () =>
      decision.getByRole("button", { name: "Confirm and decide" }).click(),
    ),
  ).toBe(200);
  await expect(admin.getByText("Dispute decided").first()).toBeVisible(LOAD);

  // 4. The payment is released on the new split; the parties read the decision.
  const paid = (await money(page, projectId)).milestones.find((m) => m.name === FIRST);
  expect([paid?.status, paid?.payment_stage]).toEqual(["PAID", "PAID"]);
  await objector.page.bringToFront();
  await objector.page.reload();
  await expect(objector.page.getByText("Decided: Set a new split")).toBeVisible(LOAD);
  expect(await problems(objector.page)).toEqual([]);

  // The admin's page logs at most the step-up challenge asked for above (Chromium and WebKit
  // log the 403 they answered, in their own words; Firefox logs nothing).
  expect(withoutStepUp(adminWatch.consoleErrors)).toEqual([]);
  expect(watch.consoleErrors).toEqual([]);
  for (const w of [watch, adminWatch]) {
    expect(w.foreign).toEqual([]);
    expect(await w.violations()).toEqual([]);
  }
  await ctx.close();
  await leader.ctx.close();
  await objector.ctx.close();
});

test("Phase 12: a client withdraws a quality dispute; an ended step-up asks again @e2e", async ({
  page,
  baseURL,
  browser,
}) => {
  test.setTimeout(600_000);
  const base = baseURL ?? "";
  const { projectId, bidders, lead } = await startedProject(page, base);
  const leader = await person(browser, base, bidders, lead);
  const mid = (await money(page, projectId)).milestones.find((m) => m.name === FIRST)?.milestone_id ?? ""; // prettier-ignore
  await api(leader.page, base, `/api/v1/milestones/${mid}/submissions`, { description: "Done." });

  // The client disputes the work, then withdraws it from the case page.
  const opened = await api(page, base, "/api/v1/disputes", {
    category: "MILESTONE_QUALITY",
    milestone_id: mid,
    claim: "The wireframes are missing the checkout flow entirely.",
    requested_outcome: "Rework",
  });
  const id = (opened?.id as string | undefined) ?? "";
  await page.goto(`/disputes/${id}`);
  await page.getByRole("button", { name: "Withdraw dispute" }).click(LOAD);
  const confirm = page.getByRole("alertdialog");
  expect(
    await act(page, /\/withdraw$/, () =>
      confirm.getByRole("button", { name: "Withdraw dispute" }).click(),
    ),
  ).toBe(200);
  await expect(page.getByText("Withdrawn by the person who opened it.").first()).toBeVisible(LOAD);
  const back = (await money(page, projectId)).milestones.find((m) => m.name === FIRST);
  expect([back?.status, back?.payment_stage]).toEqual(["SUBMITTED", "IN_REVIEW"]);

  // A second case goes to an admin; their step-up ends (test route) and the dialog asks again.
  const again = await api(page, base, "/api/v1/disputes", {
    category: "MILESTONE_QUALITY",
    milestone_id: mid,
    claim: "Second look: the checkout flow is still not in the wireframes.",
    requested_outcome: "Rework",
  });
  const second = (again?.id as string | undefined) ?? "";
  await api(page, base, `/api/v1/disputes/${second}/statements`, { body: "As claimed.", file_ids: [] }); // prettier-ignore
  await api(leader.page, base, `/api/v1/disputes/${second}/statements`, { body: "It is there.", file_ids: [] }); // prettier-ignore
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: base });
  const admin = await ctx.newPage();
  const user = await apiSignIn(admin, base, "ADMIN", "Tahmid Admin");
  const firstCode = await freshCode(admin, user.totpSecret ?? "", null);
  await api(admin, base, "/api/v1/auth/step-up", { code: firstCode });
  await api(admin, base, "/api/v1/__test__/step-up/expire", { user_id: user.userId });
  await admin.bringToFront();
  await admin.goto(`/admin/disputes/${second}`);
  const decision = admin.locator("section, div").filter({ has: admin.getByRole("heading", { name: "Decision" }) }).last(); // prettier-ignore
  await decision.getByText("Revision requested by an admin").click(LOAD);
  await decision
    .getByRole("textbox", { name: /Reason/ })
    .fill("The checkout flow is missing; the team revises the wireframes.");
  await act(admin, /\/preview$/, () =>
    decision.getByRole("button", { name: "Preview the effect" }).click(),
  );
  expect(
    await act(admin, /\/resolve$/, () => decision.getByRole("button", { name: "Decide" }).click()),
  ).toBe(403);
  await expect(admin.getByText(/Confirm with the six-digit code/)).toBeVisible(LOAD);
  const code = await freshCode(admin, user.totpSecret ?? "", firstCode);
  await admin
    .getByRole("textbox", { name: /Digit 1|Authenticator code/ })
    .first()
    .click();
  await admin.keyboard.type(code);
  expect(
    await act(admin, /\/resolve$/, () =>
      decision.getByRole("button", { name: "Confirm and decide" }).click(),
    ),
  ).toBe(200);
  const revised = (await money(page, projectId)).milestones.find((m) => m.name === FIRST);
  expect(revised?.status).toBe("ACTIVE");
  await ctx.close();
  await leader.ctx.close();
});

test("Phase 12: an admin reads a rating circle and confirms the flag with step-up @e2e", async ({
  page,
  baseURL,
}) => {
  test.setTimeout(240_000);
  const base = baseURL ?? "";
  const origin = new URL(base).origin;
  const circle = ["Arif Hossain", "Imran Kabir", "Nadia Rahman"];
  const ids: string[] = [];
  for (const name of circle)
    ids.push((await seedUser(page.request, base, "DEVELOPER", name)).userId);
  const admin = await apiSignIn(page, base, "ADMIN", "Tahmid Admin");
  const flag = await api(page, base, "/api/v1/__test__/integrity/flags", { rule: "R3", user_ids: ids }); // prettier-ignore
  const watch = await watchPage(page, origin);

  await page.goto(`/admin/flags/${String(flag?.id)}`);
  await expect(page.getByRole("heading", { name: "A circle of accounts rating each other highly" })).toBeVisible(LOAD); // prettier-ignore
  await expect(page.getByText("Accounts in the circle")).toBeVisible();
  expect(await problems(page)).toEqual([]);
  await page.getByRole("button", { name: "View as a table" }).click();
  const ring = page.getByRole("table", { name: "Who rated whom highly" });
  await expect(ring.getByRole("row")).toHaveCount(1 + circle.length);

  await page.getByRole("button", { name: "Confirm flag" }).click();
  const dialog = page.getByRole("dialog");
  await dialog
    .getByRole("textbox", { name: /Reason/ })
    .fill("Three accounts of one agency rating each other on every project.");
  expect(await act(page, /\/confirm$/, () => dialog.getByRole("button", { name: "Confirm flag" }).click())).toBe(403); // prettier-ignore
  await expect(dialog.getByText(/Confirm with the six-digit code/)).toBeVisible(LOAD);
  const code = await freshCode(page, admin.totpSecret ?? "", null);
  await dialog
    .getByRole("textbox", { name: /Digit 1|Authenticator code/ })
    .first()
    .click();
  await page.keyboard.type(code);
  expect(await act(page, /\/confirm$/, () => dialog.getByRole("button", { name: "Confirm and continue" }).click())).toBe(200); // prettier-ignore
  await expect(page.getByText("Confirmed by Tahmid Admin")).toBeVisible(LOAD);

  // Back to the queue in the app: confirmed circles.
  await page.getByRole("link", { name: "Integrity flags" }).last().click();
  await page.getByRole("radio", { name: "Confirmed" }).click(LOAD);
  await page.getByRole("combobox", { name: "Rule" }).click();
  await page
    .getByRole("option", { name: /^A circle of accounts rating each other highly/ })
    .click();
  await expect(page).toHaveURL(/status=CONFIRMED.*rule=R3|rule=R3.*status=CONFIRMED/);
  // This run's flag by its link (names come in id order; earlier runs left look-alikes).
  await expect(page.locator(`a[href="/admin/flags/${String(flag?.id)}"]`).filter({ visible: true })).toBeVisible(LOAD); // prettier-ignore
  expect(await problems(page)).toEqual([]);
  // The step-up challenge is the only console message (a browser may log the 403 it answered).
  expect(withoutStepUp(watch.consoleErrors)).toEqual([]);
  expect(await watch.violations()).toEqual([]);
  expect(watch.foreign).toEqual([]);
});

test("Phase 12: the admin console's screens lay out and pass axe @e2e", async ({
  page,
  baseURL,
}) => {
  test.setTimeout(720_000); // sixteen screens, each at three widths with axe
  const base = baseURL ?? "";
  const person = await seedUser(page.request, base, "DEVELOPER", "Arif Hossain");
  await apiSignIn(page, base, "ADMIN", "Tahmid Admin");
  const screens: [string, string][] = [
    ["/admin", "Dashboard"],
    ["/admin/users", "Users"],
    [`/admin/users/${person.userId}`, "Arif Hossain"],
    ["/admin/users/verifications", "Users"],
    ["/admin/contests", "Integrity flags"],
    ["/admin/projects", "Projects"],
    ["/admin/alerts", "Platform alerts"],
    ["/admin/settings", "Platform settings"],
    ["/admin/audit", "Audit log"],
    ["/admin/reputation", "Reputation"],
    ["/admin/payments", "Payments"],
    ["/admin/formation-runs", "Team formation runs"],
    ["/admin/fairness", "Fairness analytics"],
    ["/admin/content", "Content"],
  ];
  for (const [path, heading] of screens) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible(LOAD);
    await expect(page.locator(".skeleton")).toHaveCount(0, LOAD);
    expect(await problems(page), path).toEqual([]);
  }
  // A project, read-only, with its cancel card: the newest one in the table.
  await page.goto("/admin/projects");
  await page.locator('a[href^="/admin/projects/"]').filter({ visible: true }).first().click();
  await expect(page.getByRole("heading", { level: 2, name: "Milestones" })).toBeVisible(LOAD);
  expect(await problems(page), "a project").toEqual([]);
});
