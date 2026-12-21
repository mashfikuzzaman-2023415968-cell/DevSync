/**
 * Phase 11 end to end (spec §17 Phase 11 "E2E", the Demo 2 walkthrough §17.0; D224–D239): on a
 * started project —
 * 1. the forecast is evaluated two days past the first milestone's planned finish while it is
 *    still open (the test route's `as_of`), so a snapshot records the delay and its cause;
 * 2. every milestone is funded, submitted and approved through the real Phase 10 services (the
 *    test route, D239): the project moves to REVIEW_WINDOW and the window opens;
 * 3. members review each other and the client (one member through the screen with category
 *    stars, the rest through the API); reviews stay hidden from everyone but their reviewer;
 * 4. the client reviews through the screen; the last review reveals everything and completes
 *    the project at once;
 * 5. a revenge review after the reveal is impossible (§17's manual check, automated);
 * 6. the reputation update runs (the test route; the stack has no worker): the lead's reputation
 *    page shows the project as completed on DevSync, with reasons;
 * 7. the post-mortem shows the delay and the milestone that caused it;
 * 8. the lead contests the client's review of them.
 * Each request is awaited before the next step (D178); layout and axe run on the new screens;
 * star inputs are clicked by their labels (D222).
 */
import AxeBuilder from "@axe-core/playwright";
import type { Browser, BrowserContext, Page } from "@playwright/test";
import { csrfHeaders, watchPage } from "./fixtures";
import { layoutProblems } from "./layout-checks";
import { type Bidder, signInAsBidder, startedProject } from "./stateful-screens";
import { expect, test } from "./test";

const LOAD = { timeout: 20_000 };
const DAY_MS = 24 * 3_600_000;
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

const SCORES = {
  CLIENT_TO_DEV: ["communication", "quality", "timeliness"],
  DEV_TO_DEV: ["collaboration", "reliability", "help"],
  DEV_TO_CLIENT: ["payment_reliability", "communication", "requirement_clarity", "fairness"],
} as const;

/** Send one review through the API as the signed-in person; returns the status. */
async function review(
  page: Page,
  base: string,
  projectId: string,
  kind: keyof typeof SCORES,
  revieweeId: string,
  stars = 4,
): Promise<number> {
  const scores = Object.fromEntries(SCORES[kind].map((c) => [c, stars]));
  const res = await page.request.post(`/api/v1/projects/${projectId}/reviews`, {
    headers: await csrfHeaders(page.request, base),
    data: {
      kind,
      reviewee_id: revieweeId,
      overall: stars,
      scores,
      ...(kind === "DEV_TO_CLIENT" ? { would_work_again: true } : {}),
    },
  });
  return res.status();
}

/** Write a review through the Reviews tab: every star group, the check step, then send. */
async function reviewOnScreen(page: Page, name: string, stars: string): Promise<void> {
  await page.getByRole("button", { name: `Review ${name}` }).click(LOAD);
  const dialog = page.getByRole("dialog");
  for (const group of await dialog.getByRole("group").all()) {
    // A person clicks the star (the radio's label), as in Phase 10's flow; the native radio
    // and its name are visually hidden under the icon.
    // `has` is resolved inside each label, so it starts from the page, not from `group`.
    const star = page.getByRole("radio", { name: stars, exact: true });
    const yes = group.getByRole("radio", { name: "Yes", exact: true });
    if (await yes.count()) {
      await yes.click(); // “Would you work with … again?” (§25.3.1)
      continue;
    }
    await group.locator("label").filter({ has: star }).click();
    await expect(group.getByRole("radio", { name: stars, exact: true })).toBeChecked();
  }
  await dialog.getByRole("button", { name: "Check review" }).click();
  await expect(dialog.getByText(/can’t change a review/)).toBeVisible();
  const sent = page.waitForResponse(
    (r) => /\/reviews$/.test(r.url()) && r.request().method() === "POST",
  );
  await dialog.getByRole("button", { name: "Submit review" }).click();
  expect((await sent).status()).toBe(201);
  await expect(page.getByText("Review submitted").first()).toBeVisible(LOAD);
  await expect(dialog).toBeHidden(LOAD);
}

test("Phase 11: blind reviews, reveal and completion, reputation and post-mortem @e2e", async ({
  page,
  baseURL,
  browser,
}) => {
  test.setTimeout(600_000);
  const base = baseURL ?? "";
  const origin = new URL(base).origin;
  const { projectId, bidders, lead, members } = await startedProject(page, base);
  const me = (await (await page.request.get("/api/v1/me")).json()) as { id: string };
  const team = (await (await page.request.get(`/api/v1/projects/${projectId}/team`)).json()) as {
    members: { developer_id: string; developer_name: string }[];
  };
  const idOf = new Map(team.members.map((m) => [m.developer_name, m.developer_id]));

  // 1. Two days past the first milestone's planned finish, it is still open: the forecast
  // records the slip and its cause (D151).
  const plan = (await (await page.request.get(`/api/v1/projects/${projectId}/plan`)).json()) as {
    forecast: { start_date: string | null; nodes: { forecast_ef: number }[] } | null;
  }; // prettier-ignore
  const firstEf = Math.min(...(plan.forecast?.nodes.map((n) => n.forecast_ef) ?? [3]));
  const start = Date.parse(
    `${plan.forecast?.start_date ?? new Date().toISOString().slice(0, 10)}T06:00:00Z`,
  );
  const evaluated = await page.request.post(
    `/api/v1/__test__/projects/${projectId}/monitoring/evaluate`,
    {
      headers: await csrfHeaders(page.request, base),
      data: { as_of: new Date(start + (firstEf + 2) * DAY_MS).toISOString() },
    },
  );
  expect(evaluated.ok()).toBe(true);

  // 2. Every milestone funded, submitted and approved through the services: REVIEW_WINDOW.
  const finished = await page.request.post(`/api/v1/__test__/projects/${projectId}/review-window`, {
    headers: await csrfHeaders(page.request, base),
    data: { rating: 5 },
  });
  expect(finished.ok()).toBe(true);
  expect(((await finished.json()) as { status: string }).status).toBe("REVIEW_WINDOW");

  // 3. The members review. The lead does it on screen; the others through the API.
  const leader = await person(browser, base, bidders, lead);
  const leadWatch = await watchPage(leader.page, origin);
  await leader.page.goto(`/w/${projectId}/reviews`);
  await expect(leader.page.getByText("Reviews are hidden for now")).toBeVisible(LOAD);
  expect(await problems(leader.page)).toEqual([]);
  for (const name of members.filter((m) => m !== lead)) {
    await reviewOnScreen(leader.page, name, "5 stars");
  }
  expect(await review(leader.page, base, projectId, "DEV_TO_CLIENT", me.id, 5)).toBe(201);
  for (const name of members.filter((m) => m !== lead)) {
    const other = await person(browser, base, bidders, name);
    for (const mate of members.filter((m) => m !== name)) {
      expect(await review(other.page, base, projectId, "DEV_TO_DEV", idOf.get(mate) ?? "")).toBe(
        201,
      );
    }
    expect(await review(other.page, base, projectId, "DEV_TO_CLIENT", me.id)).toBe(201);
    // Blind: nothing about anyone is visible yet, not even the reviews about them.
    const seen = (await (await other.page.request.get(`/api/v1/projects/${projectId}/reviews`)).json()) as {
      revealed: boolean; items: { mine: boolean }[];
    }; // prettier-ignore
    expect(seen.revealed).toBe(false);
    expect(seen.items.every((i) => i.mine)).toBe(true);
    await other.ctx.close();
  }

  // 4. The client reviews every developer on screen; the last one reveals everything.
  const clientWatch = await watchPage(page, origin);
  // A page in the background barely renders in the E2E container (PROGRESS, 5 Dec).
  await page.bringToFront();
  await page.goto(`/w/${projectId}/reviews`);
  for (const name of members) {
    await reviewOnScreen(page, name, "4 stars");
  }
  await page.reload();
  await expect(page.getByText("Reviews are revealed")).toBeVisible(LOAD);
  await expect(page.getByRole("heading", { name: "All reviews" })).toBeVisible();
  expect(await problems(page)).toEqual([]);

  // 5. No revenge review once the other side is visible.
  expect(await review(leader.page, base, projectId, "DEV_TO_CLIENT", me.id, 1)).toBe(409);

  // 6. The reputation update; the lead's page names the project with reasons.
  const updated = await page.request.post(
    `/api/v1/__test__/projects/${projectId}/reputation-update`,
    { headers: await csrfHeaders(page.request, base), data: {} },
  );
  expect(updated.ok()).toBe(true);
  await leader.page.goto("/dev/reputation");
  await expect(leader.page.getByText("Completed on DevSync").first()).toBeVisible(LOAD);
  await expect(
    leader.page.getByRole("link", { name: "Read the post-mortem" }).first(),
  ).toBeVisible();

  // 7. The post-mortem: the delay and the milestone that caused it.
  await page.goto(`/w/${projectId}/post-mortem`);
  await expect(
    page.getByText(new RegExp(`\\+\\d+ days? because ${FIRST} finished late`)).first(),
  ).toBeVisible(LOAD);
  await expect(page.getByRole("heading", { name: "Budget" })).toBeVisible();
  expect(await problems(page)).toEqual([]);

  // 8. The lead contests the client's review of them.
  await leader.page.goto(`/w/${projectId}/reviews`);
  const aboutLead = leader.page.getByRole("article", { name: /about / }).filter({
    has: leader.page.getByRole("button", { name: "Contest review" }),
  });
  await aboutLead.first().getByRole("button", { name: "Contest review" }).click(LOAD);
  const dialog = leader.page.getByRole("dialog");
  await dialog
    .getByRole("textbox")
    .fill("The first milestone slipped because the scope changed twice.");
  const sent = leader.page.waitForResponse(
    (r) => /\/contest$/.test(r.url()) && r.request().method() === "POST",
  );
  await dialog.getByRole("button", { name: "Contest review" }).click();
  expect((await sent).status()).toBe(201);
  await expect(leader.page.getByText("Contest sent").first()).toBeVisible(LOAD);

  for (const watch of [clientWatch, leadWatch]) {
    expect(watch.consoleErrors).toEqual([]);
    expect(watch.foreign).toEqual([]);
    expect(await watch.violations()).toEqual([]);
  }
  await leader.ctx.close();
});
