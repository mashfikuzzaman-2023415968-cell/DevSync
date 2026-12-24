/**
 * Phase 10 end to end (spec §17 Phase 10 "E2E", the Demo 2 walkthrough §17.0; D197): on a
 * started project (the client added money and started it with the bonus pool) —
 * 1. the client funds two milestones through the Milestones tab;
 * 2. the lead submits "Requirements & design"; the client requests changes; the lead resubmits;
 * 3. the client approves with 5 stars and the payment is released: the client's Payments tab
 *    shows every payout with its policy, a member's shows their own amount and never a
 *    teammate's;
 * 4. "Database" is submitted and approves itself seven days later (the test route's `as_of`);
 * 5. on "Frontend" the lead proposes a split and a member objects: the escrow is Frozen.
 * Every money request's response is awaited before the next step (D178), and layout and axe run
 * on each new screen. The test stack runs no worker: auto-approval runs through the test route.
 */
import AxeBuilder from "@axe-core/playwright";
import type { Browser, BrowserContext, Page } from "@playwright/test";
import { csrfHeaders, watchPage } from "./fixtures";
import { layoutProblems } from "./layout-checks";
import { type Bidder, signInAsBidder, startedProject } from "./stateful-screens";
import { expect, test } from "./test";

const LOAD = { timeout: 20_000 };
const FIRST = "Requirements & design";
const SECOND = "Database";
const THIRD = "Frontend";

/** Finite animations (a dialog closing, a toast arriving) have finished. */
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
  // Measure the page at rest: a dialog still scaling out reads as 43 px buttons.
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

/** The card of one milestone on the Milestones tab. */
function card(page: Page, name: string) {
  return page.locator("[id^='milestone-']").filter({ has: page.getByRole("heading", { name, exact: true }) });
} // prettier-ignore

/** Click `button` and wait for the POST to `path` to come back, returning its status. */
async function act(page: Page, path: RegExp, click: () => Promise<void>): Promise<number> {
  const done = page.waitForResponse((r) => path.test(r.url()) && r.request().method() === "POST");
  await click();
  return (await done).status();
}

async function money(page: Page, projectId: string) {
  return (await (await page.request.get(`/api/v1/projects/${projectId}/payments`)).json()) as {
    milestones: { milestone_id: string; name: string; status: string; payment_stage: string;
                  gross_paisa: number; submission: { auto_approve_at: string | null } | null }[];
  }; // prettier-ignore
}

/** Add `amount` to the signed-in client's wallet (setup, through the real deposit route). */
async function deposit(page: Page, base: string, amount: number): Promise<void> {
  const res = await page.request.post("/api/v1/wallet/deposit", {
    headers: { ...(await csrfHeaders(page.request, base)), "Idempotency-Key": crypto.randomUUID() },
    data: { amount_paisa: amount },
  });
  if (!res.ok()) throw new Error(`deposit → ${String(res.status())} ${await res.text()}`);
}

test("Phase 10: fund, submit, review, pay, auto-approve and object @e2e", async ({
  page,
  baseURL,
  browser,
}) => {
  test.setTimeout(600_000);
  const base = baseURL ?? "";
  const origin = new URL(base).origin;
  const { projectId, bidders, lead, members } = await startedProject(page, base);
  const leader = await person(browser, base, bidders, lead);
  const clientWatch = await watchPage(page, origin);

  // 1. The client funds Database and Frontend (the dialog shows the fee and the total).
  // `startedProject()` added exactly the start quote, so the wallet is empty: add what the two
  // milestones cost first, or the dialog rightly says the wallet is short.
  const quoted = (await money(page, projectId)).milestones
    .filter((m) => m.name === SECOND || m.name === THIRD)
    .reduce((sum, m) => sum + m.gross_paisa, 0);
  await deposit(page, base, quoted);
  await page.goto(`/w/${projectId}/milestones`);
  for (const name of [SECOND, THIRD]) {
    await card(page, name).getByRole("button", { name: "Fund escrow" }).click(LOAD);
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("Platform fee")).toBeVisible();
    const status = await act(page, /\/escrow\/fund$/, () =>
      dialog.getByRole("button", { name: /^Fund ৳/ }).click(),
    );
    expect(status).toBe(200);
    await expect(page.getByText("Escrow funded").first()).toBeVisible(LOAD);
    await expect(dialog).toBeHidden(LOAD);
  }
  expect(await problems(page)).toEqual([]);

  // 2. The lead submits; the client asks for changes; the lead submits again.
  const leadWatch = await watchPage(leader.page, origin);
  const submit = async () => {
    // A page in the background can keep Playwright's locators on its old document (PROGRESS, 5 Dec).
    await leader.page.bringToFront();
    await leader.page.goto(`/w/${projectId}/milestones`);
    await card(leader.page, FIRST).getByRole("button", { name: "Submit milestone" }).click(LOAD);
    const dialog = leader.page.getByRole("dialog");
    await dialog
      .getByLabel("What was delivered")
      .fill("Requirements, wireframes and the menu design.");
    const status = await act(leader.page, /\/submissions$/, () =>
      dialog.getByRole("button", { name: "Submit milestone" }).click(),
    );
    expect(status).toBe(201);
    await expect(leader.page.getByText("Milestone submitted").first()).toBeVisible(LOAD);
    await expect(dialog).toBeHidden(LOAD);
  };
  await submit();
  expect(await problems(leader.page)).toEqual([]);

  await page.bringToFront();
  await page.goto(`/w/${projectId}/milestones`);
  const first = card(page, FIRST);
  await expect(first.getByText(/Approves automatically in 6 days/)).toBeVisible(LOAD);
  await first.getByRole("button", { name: "Request changes" }).click();
  const changes = page.getByRole("dialog");
  await changes.getByRole("radio", { name: "It has bugs" }).check();
  await changes.getByLabel("What should change").fill("The menu totals don't update.");
  await changes.getByRole("checkbox", { name: /every agreed screen and rule works/ }).click();
  await changes.getByLabel("What is missing").fill("The total stays the same after a change.");
  expect(
    await act(page, /\/request-changes$/, () =>
      changes.getByRole("button", { name: "Request changes" }).click(),
    ),
  ).toBe(200);
  await expect(page.getByText("Changes requested").first()).toBeVisible(LOAD);
  await submit();

  // 3. The client approves with 5 stars: the payment is released.
  await page.bringToFront();
  await page.goto(`/w/${projectId}/milestones`);
  const review = card(page, FIRST);
  await review.getByRole("button", { name: "Approve and release payment" }).click(LOAD);
  await expect(review.getByText("Choose a rating from 1 to 5 stars.")).toBeVisible();
  // A person clicks the star (the radio's label); the native radio under it is visually hidden.
  const five = review.getByRole("radio", { name: "5 stars" });
  await review
    .locator("label")
    .filter({ has: page.getByRole("radio", { name: "5 stars" }) })
    .click();
  await expect(five).toBeChecked();
  expect(
    await act(page, /\/approve$/, () =>
      review.getByRole("button", { name: "Approve and release payment" }).click(),
    ),
  ).toBe(200);
  await expect(page.getByText("Payment released").first()).toBeVisible(LOAD);
  await expect(card(page, FIRST).getByText("Paid", { exact: true }).first()).toBeVisible(LOAD);
  expect(await problems(page)).toEqual([]);

  await page.goto(`/w/${projectId}/payments`);
  await expect(page.getByRole("heading", { name: FIRST })).toBeVisible(LOAD);
  await expect(page.getByText("Policy details").first()).toBeVisible();
  expect(await problems(page)).toEqual([]);
  // Opened, the policy's numbers fit the card too, and the reward is an amount, not a raw decimal.
  await page.getByText("Policy details").first().click();
  await expect(page.getByText("Reward u").first()).toBeVisible();
  expect(await problems(page)).toEqual([]);

  // A member sees their own payment in full and a teammate's share and outcome only.
  const memberName = members.find((m) => m !== lead) ?? "";
  const member = await person(browser, base, bidders, memberName);
  const memberWatch = await watchPage(member.page, origin);
  await member.page.goto(`/w/${projectId}/payments`);
  // The rows of the payout list itself (the milestone around it is a list item too).
  const payouts = member.page.getByRole("list", { name: "Payouts" }).getByRole("listitem");
  await expect(payouts.filter({ hasText: "(you)" })).toContainText("৳", LOAD);
  for (const row of await payouts.filter({ hasNotText: "(you)" }).all()) {
    await expect(row).not.toContainText("৳");
  }
  expect(await problems(member.page)).toEqual([]);

  // 4. Database is submitted and approves itself seven days later (as_of; no stored time moves).
  await leader.page.goto(`/w/${projectId}/milestones`);
  await card(leader.page, SECOND).getByRole("button", { name: "Submit milestone" }).click(LOAD);
  const dialog = leader.page.getByRole("dialog");
  await dialog.getByLabel("What was delivered").fill("Schema, migrations and seed data.");
  expect(
    await act(leader.page, /\/submissions$/, () =>
      dialog.getByRole("button", { name: "Submit milestone" }).click(),
    ),
  ).toBe(201);
  const due = (await money(page, projectId)).milestones.find((m) => m.name === SECOND)?.submission
    ?.auto_approve_at;
  expect(due).toBeTruthy();
  const expired = await page.request.post("/api/v1/__test__/lifecycle/expire", {
    headers: await csrfHeaders(page.request, base),
    data: { as_of: due },
  });
  expect(expired.ok()).toBe(true);
  const after = (await money(page, projectId)).milestones.find((m) => m.name === SECOND);
  expect([after?.status, after?.payment_stage]).toEqual(["PAID", "PAID"]);

  // 5. On Frontend the lead proposes a split and a member objects: the escrow is frozen.
  await leader.page.goto(`/w/${projectId}/payments`);
  const frontend = leader.page.locator("[id^='payments-']").filter({ has: leader.page.getByRole("heading", { name: THIRD }) }); // prettier-ignore
  await frontend.getByRole("button", { name: "Propose split" }).click(LOAD);
  const editor = leader.page.getByRole("dialog");
  await editor.getByRole("button", { name: "Use the suggestion" }).click();
  expect(
    await act(leader.page, /\/split$/, () =>
      editor.getByRole("button", { name: "Propose split" }).click(),
    ),
  ).toBe(200);
  await expect(leader.page.getByText("Split proposed").first()).toBeVisible(LOAD);

  const split = (await (
    await leader.page.request.get(
      `/api/v1/milestones/${(await money(page, projectId)).milestones.find((m) => m.name === THIRD)?.milestone_id ?? ""}/split`,
    )
  ).json()) as { members: { name: string; is_lead: boolean }[] }; // prettier-ignore
  const objector = split.members.find((m) => !m.is_lead)?.name ?? memberName;
  const other = objector === memberName ? member : await person(browser, base, bidders, objector);
  await other.page.goto(`/w/${projectId}/payments`);
  const mine = other.page.locator("[id^='payments-']").filter({ has: other.page.getByRole("heading", { name: THIRD }) }); // prettier-ignore
  await mine.getByRole("button", { name: "Object to split" }).click(LOAD);
  const objection = other.page.getByRole("dialog");
  await objection
    .getByRole("textbox")
    .fill("I built most of the menu screens; this split gives me too little.");
  expect(
    await act(other.page, /\/object$/, () =>
      objection.getByRole("button", { name: "Object to split" }).click(),
    ),
  ).toBe(200);
  await expect(other.page.getByText("Objection sent; the payment is on hold").first()).toBeVisible(
    LOAD,
  );
  const frozen = (await money(page, projectId)).milestones.find((m) => m.name === THIRD);
  expect(frozen?.payment_stage).toBe("FROZEN");
  await page.goto(`/w/${projectId}/milestones`);
  await expect(card(page, THIRD).getByText("The escrow is frozen")).toBeVisible(LOAD);
  expect(await problems(page)).toEqual([]);

  for (const watch of [clientWatch, leadWatch, memberWatch]) {
    expect(watch.consoleErrors).toEqual([]);
    expect(watch.foreign).toEqual([]);
    expect(await watch.violations()).toEqual([]);
  }
});
