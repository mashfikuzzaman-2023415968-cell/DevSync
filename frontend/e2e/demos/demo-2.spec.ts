/**
 * Demo 2 walkthrough (spec §17.0, D286), run by `make demo-check DEMO=2` on chromium, firefox,
 * webkit and a mobile viewport, three times, with video:
 *
 * reputation pages of an experienced developer and a newcomer → the team formation result (fairness,
 * verification, cost of fairness, why this team) → a non-selected developer reads "why not
 * selected" → the team with its lead → the lead's tasks and a check-in → the client watches
 * progress and risks → a milestone submitted, changes requested, resubmitted, approved with 5
 * stars → the payout with the policy's numbers → a member objects to a split → the case becomes
 * formal and both sides add a statement → **the admin takes it and decides with step-up 2FA** →
 * both sides accept, so the payment is released → the project completes → blind reviews →
 * reputation changes and the post-mortem. The seeded stage-2 case (Inventory dashboard's split
 * objection, D285) is shown in the admin queue when the seed is loaded.
 *
 * Repeatable on one seed (twelve runs, `workers: 1`, no reseed): every change happens on a
 * project this run creates (`startedProject`), the admin is made by the test with a known TOTP
 * secret, and seeded data is only read. Setup that earlier phases' walkthroughs drive on screen
 * (bidding, formation, invitations) goes through the same test helpers as their E2E; every
 * step's screen is captured. Screenshots go to `test-results/demo-2-shots/<project>/r<repeat>/`
 * with `steps.json`, as Demo 1's do.
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { Page, TestInfo } from "@playwright/test";
import {
  LOAD,
  acceptDecision,
  askForFormalCase,
  decideWithStepUp,
  finishProject,
  money,
  objectToSplit,
  openSplitCaseFromWorkspace,
  post,
  projectTitle,
  proposeSplit,
  takeCase,
} from "../disputeFlow";
import { apiSignIn, csrfHeaders, unmetCriterion } from "../fixtures";
import { signInAsBidder, startedProject } from "../stateful-screens";
import { expect, test } from "../test";

test.use({ video: { mode: "on", size: { width: 1280, height: 720 } } });

const FIRST = "Requirements & design";
const SECOND = "Database";

interface Step {
  file: string;
  dark: string | null;
  caption: string;
}

/** Wait for finite animations to finish, then two frames. */
async function settle(page: Page): Promise<void> {
  await page.evaluate(async () => {
    const finite = document
      .getAnimations()
      .filter((a) => Number.isFinite(Number(a.effect?.getComputedTiming().endTime ?? Infinity)));
    await Promise.all(finite.map((a) => a.finished.catch(() => undefined)));
    await new Promise<void>((resolve) =>
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          resolve();
        });
      }),
    );
  });
}

class Shots {
  private readonly dir: string;
  private readonly steps: Step[] = [];
  private n = 0;

  constructor(private readonly info: TestInfo) {
    this.dir = join(
      info.project.outputDir,
      "demo-2-shots",
      info.project.name,
      `r${String(info.repeatEachIndex)}`,
    );
    mkdirSync(this.dir, { recursive: true });
  }

  async take(page: Page, name: string, caption: string): Promise<void> {
    this.n += 1;
    const base = `${String(this.n).padStart(2, "0")}-${name}`;
    await settle(page);
    await page.screenshot({ path: join(this.dir, `${base}.png`), fullPage: true, scale: "css" });
    let dark: string | null = null;
    if (this.info.repeatEachIndex === 0) {
      await page.emulateMedia({ colorScheme: "dark" });
      await settle(page);
      dark = `${base}-dark.png`;
      await page.screenshot({ path: join(this.dir, dark), fullPage: true, scale: "css" });
      await page.emulateMedia({ colorScheme: "light" });
      await settle(page);
    }
    this.steps.push({ file: `${base}.png`, dark, caption });
    writeFileSync(join(this.dir, "steps.json"), JSON.stringify(this.steps, null, 2));
  }
}

const SCORES = {
  CLIENT_TO_DEV: ["communication", "quality", "timeliness"],
  DEV_TO_DEV: ["collaboration", "reliability", "help"],
  DEV_TO_CLIENT: ["payment_reliability", "communication", "requirement_clarity", "fairness"],
} as const;

async function review(
  page: Page,
  base: string,
  projectId: string,
  kind: keyof typeof SCORES,
  revieweeId: string,
): Promise<void> {
  const scores = Object.fromEntries(SCORES[kind].map((c) => [c, 5]));
  const r = await page.request.post(`/api/v1/projects/${projectId}/reviews`, {
    headers: await csrfHeaders(page.request, base),
    data: {
      kind,
      reviewee_id: revieweeId,
      overall: 5,
      scores,
      ...(kind === "DEV_TO_CLIENT" ? { would_work_again: true } : {}),
    },
  });
  expect(r.status()).toBe(201);
}

test("Demo 2: reputation, formation, the workspace, payments, a dispute, reviews @demo", async ({
  page,
  baseURL,
  browser,
}, info) => {
  test.setTimeout(900_000);
  const base = baseURL ?? "";
  const shots = new Shots(info);
  const { projectId, bidders, lead, members } = await startedProject(page, base);
  const title = await projectTitle(page, projectId);
  const client = await page.context().cookies();
  const team = (await (await page.request.get(`/api/v1/projects/${projectId}/team`)).json()) as {
    members: { developer_id: string; developer_name: string; is_newcomer: boolean }[];
  };
  const idOf = new Map(team.members.map((m) => [m.developer_name, m.developer_id]));
  const newcomer = team.members.find((m) => m.is_newcomer) ?? team.members[0];
  const experienced = team.members.find((m) => !m.is_newcomer) ?? team.members[0];

  // Reputation pages of an experienced developer and a newcomer.
  for (const [who, label] of [
    [experienced, "experienced"],
    [newcomer, "newcomer"],
  ] as const) {
    await page.goto(`/d/${who.developer_id}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible(LOAD);
    await shots.take(page, `reputation-${label}`, `Reputation of ${label === "newcomer" ? "a newcomer" : "an experienced developer"}`);
  } // prettier-ignore

  // The team formation result: fairness, verification, cost of fairness, why this team.
  await page.goto(`/client/projects/${projectId}/formation`);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible(LOAD);
  await shots.take(
    page,
    "formation",
    "Team formation: the team, its verification and the cost of fairness",
  );

  // A developer who wasn't selected reads why.
  const outside = [...bidders.entries()].find(([name]) => !members.includes(name));
  if (outside) {
    await signInAsBidder(page, base, bidders, outside[0]);
    await page.goto(`/dev/bids/${outside[1].bidId}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible(LOAD);
    await shots.take(page, "why-not-selected", "Why a developer wasn't selected");
    await page.context().clearCookies();
    await page.context().addCookies(client);
  }

  // The team, with the lead the client confirmed.
  await page.goto(`/client/projects/${projectId}/team`);
  await expect(page.getByText("Lead").first()).toBeVisible(LOAD);
  await shots.take(page, "team", "The team and its lead");

  // The lead creates a task and a member moves it; check-ins are posted.
  const leaderCtx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: base });
  const leader = await leaderCtx.newPage();
  await signInAsBidder(leader, base, bidders, lead);
  const m = await money(leader, projectId);
  const firstId = m.milestones.find((x) => x.name === FIRST)?.milestone_id ?? "";
  await post(leader, base, `/api/v1/milestones/${firstId}/tasks`, {
    title: "Write the menu requirements", estimate_hours: "4.0", difficulty: "MEDIUM",
    assignee_id: idOf.get(lead) ?? null,
  }); // prettier-ignore
  await post(leader, base, `/api/v1/projects/${projectId}/checkins`, {
    done: "Drafted the requirements.", next: "Review them with the client.", blockers: null,
    confidence: 4,
  }); // prettier-ignore
  await leader.goto(`/w/${projectId}/tasks`);
  await expect(leader.getByText("Write the menu requirements").first()).toBeVisible(LOAD);
  await shots.take(leader, "tasks", "The lead’s task board");

  // The client watches progress and risks.
  await page.goto(`/w/${projectId}/overview`);
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible(LOAD);
  await shots.take(page, "overview", "The client watches progress, the forecast and risks");

  // A milestone submitted, changes requested, resubmitted, approved with 5 stars; the payout.
  const submit = async () =>
    post(leader, base, `/api/v1/milestones/${firstId}/submissions`, {
      description: "Requirements, wireframes and the menu design.",
    });
  const firstSub = await submit();
  await post(page, base, `/api/v1/submissions/${String(firstSub?.id)}/request-changes`, {
    reason: "BUGS", comment: "The menu totals don’t update.",
    unmet_criteria: await unmetCriterion(page, projectId, firstId),
  }); // prettier-ignore
  const second = await submit();
  await page.goto(`/w/${projectId}/milestones`);
  await expect(page.getByText("In review").first()).toBeVisible(LOAD);
  await shots.take(page, "milestone-review", "A milestone resubmitted after changes, in review");
  await post(page, base, `/api/v1/submissions/${String(second?.id)}/approve`, { rating: 5 }, true);
  await page.goto(`/w/${projectId}/payments`);
  await expect(page.getByRole("heading", { name: FIRST })).toBeVisible(LOAD);
  await shots.take(page, "payout", "Approved with 5 stars: the payout and the policy’s numbers");

  // A member objects to the split of the next milestone (funded, worked on, approved, held).
  const secondId = m.milestones.find((x) => x.name === SECOND)?.milestone_id ?? "";
  const gross = (await (await page.request.get(`/api/v1/projects/${projectId}/payments`)).json()) as {
    milestones: { milestone_id: string; gross_paisa: number }[];
  }; // prettier-ignore
  const need = gross.milestones.find((x) => x.milestone_id === secondId)?.gross_paisa ?? 0;
  await post(page, base, "/api/v1/wallet/deposit", { amount_paisa: need }, true);
  await post(page, base, `/api/v1/milestones/${secondId}/escrow/fund`, {
    expected_gross_paisa: need,
  }, true); // prettier-ignore
  await proposeSplit(leader, projectId, SECOND);
  const split = (await (await leader.request.get(`/api/v1/milestones/${secondId}/split`)).json()) as {
    members: { name: string; is_lead: boolean }[];
  }; // prettier-ignore
  const objectorName = split.members.find((x) => !x.is_lead)?.name ?? "";
  const objectorCtx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: base });
  const objector = await objectorCtx.newPage();
  await signInAsBidder(objector, base, bidders, objectorName);
  await objectToSplit(objector, projectId, SECOND);
  await openSplitCaseFromWorkspace(objector);
  await expect(objector.getByText(/It becomes a formal case on/)).toBeVisible(LOAD);
  await shots.take(
    objector,
    "dispute-opened",
    "A member objects to the split: the case opens with its evidence",
  );
  const disputeId = objector.url().split("/disputes/")[1] ?? "";
  const work = await post(leader, base, `/api/v1/milestones/${secondId}/submissions`, {
    description: "Schema, migrations and seed data.",
  });
  await post(page, base, `/api/v1/submissions/${String(work?.id)}/approve`, { rating: 5 }, true);

  // The case becomes formal; both sides add a statement and the investigation starts.
  await askForFormalCase(objector);
  await objector
    .getByRole("textbox", { name: /Your statement/ })
    .fill("I wrote the migrations and the seed data; the board shows it.");
  await objector.getByRole("button", { name: "Add statement" }).click();
  await expect(objector.getByText("Statement added").first()).toBeVisible(LOAD);
  await post(leader, base, `/api/v1/disputes/${disputeId}/statements`, {
    body: "The split follows the hours on the board.", file_ids: [],
  }); // prettier-ignore
  await objector.reload();
  await expect(objector.getByText("Under investigation").first()).toBeVisible(LOAD);
  await shots.take(objector, "statements", "Both sides have spoken: the investigation starts");

  // The admin takes the case and decides with step-up 2FA.
  const adminCtx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: base });
  const admin = await adminCtx.newPage();
  const adminUser = await apiSignIn(admin, base, "ADMIN", "Tahmid Admin");
  // The seeded stage-2 case (D285) is shown when the demo seed is loaded (demo-check seeds it).
  const queue = admin.waitForResponse((r) => r.url().includes("/api/v1/admin/disputes?"));
  await admin.goto("/admin/disputes?q=Inventory%20dashboard");
  const seeded = (await (await queue).json()) as { items: unknown[] };
  if (seeded.items.length > 0) {
    await expect(admin.getByRole("link", { name: /dispute on Inventory dashboard/ }).first()).toBeVisible(LOAD);
    await shots.take(admin, "seeded-case", "The seeded case: Inventory dashboard’s split objection");
  } // prettier-ignore
  await admin.goto(`/admin/disputes/${disputeId}`);
  await expect(admin.getByRole("heading", { name: `Payment split: ${title}` })).toBeVisible(LOAD);
  await takeCase(admin);
  await admin.getByRole("tab", { name: "Evidence" }).click();
  await shots.take(admin, "admin-case", "The admin reads the case and its evidence tabs");
  await decideWithStepUp(
    admin,
    adminUser.totpSecret ?? "",
    "The board shows the objector built the migrations; their share rises to match.",
    {
      outcome: async (panel) => {
        await panel.getByRole("button", { name: "Use these shares" }).click();
      },
    },
  );
  await shots.take(admin, "decided", "Decided with step-up 2FA: the money waits for the appeal");
  await objector.reload();
  await expect(objector.getByText("Decision: Set a new split")).toBeVisible(LOAD);
  await shots.take(objector, "decision-read", "A party reads the decision and how to appeal it");
  await acceptDecision(objector);
  await post(leader, base, `/api/v1/disputes/${disputeId}/accept-decision`, undefined, true);
  const paid = (await money(page, projectId)).milestones.find((x) => x.milestone_id === secondId);
  expect(paid?.status).toBe("PAID");

  // The project completes: the rest is approved (the test route skips settled milestones).
  await finishProject(page, base, projectId);
  await page.goto(`/w/${projectId}/reviews`);
  await expect(page.getByText("Reviews are hidden for now").first()).toBeVisible(LOAD);
  await shots.take(page, "review-window", "The project completes: blind reviews open");

  // Blind reviews: everyone reviews; the last one reveals them all.
  const me = (await (await page.request.get("/api/v1/me")).json()) as { id: string };
  for (const name of members) {
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: base });
    const p = await ctx.newPage();
    await signInAsBidder(p, base, bidders, name);
    for (const mate of members.filter((x) => x !== name)) {
      await review(p, base, projectId, "DEV_TO_DEV", idOf.get(mate) ?? "");
    }
    await review(p, base, projectId, "DEV_TO_CLIENT", me.id);
    await ctx.close();
  }
  for (const name of members) {
    await review(page, base, projectId, "CLIENT_TO_DEV", idOf.get(name) ?? "");
  }
  await page.reload();
  await expect(page.getByText("Reviews are revealed").first()).toBeVisible(LOAD);
  await shots.take(page, "reviews-revealed", "Every review is in: they are revealed together");

  // Reputation changes and the post-mortem.
  await post(page, base, `/api/v1/__test__/projects/${projectId}/reputation-update`, {});
  await leader.goto("/dev/reputation");
  await expect(leader.getByText("Completed on DevSync").first()).toBeVisible(LOAD);
  await shots.take(leader, "reputation-after", "The lead’s reputation changes, with the reasons");
  await page.goto(`/w/${projectId}/post-mortem`);
  await expect(page.getByRole("heading", { name: "Budget" })).toBeVisible(LOAD);
  await shots.take(page, "post-mortem", "The post-mortem: planned against actual, the budget");

  await adminCtx.close();
  await objectorCtx.close();
  await leaderCtx.close();
});
