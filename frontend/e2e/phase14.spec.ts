/**
 * Phase 14 end to end (spec §25.16; D395). Each test makes its own people and projects.
 * 1. A developer seeded without a current acceptance meets the acceptance screen at sign-in and is
 *    refused a bid until they accept; then they read the client's profile and the agreement, and bid.
 * 2. An admin starts (or reopens) a policy draft, saves it and previews it; nothing is published,
 *    so no version becomes current on the real clock (§25.16, "Shared test database rule").
 * 3. On a started project: the team accepted the agreement with their invitations; the client asks
 *    for changes citing criteria until the included revisions are used; a change order is approved
 *    and funded; a Deliverable case: an offer declined, statements, an admin takes it with the
 *    declaration and decides from a template with step-up; the client appeals and a senior admin
 *    confirms, so the held release runs; then a developer reviews the client and the client answers.
 * The layout at three widths, axe and the strict CSP are checked on each new screen.
 */
import type { Browser, Locator, Page } from "@playwright/test";
import {
  act,
  askForFormalCase,
  finishProject,
  freshCode,
  LOAD,
  money,
  post,
  takeCase,
} from "./disputeFlow";
import {
  addSkillEvidence,
  apiSignIn,
  createOrderingProject,
  csrfHeaders,
  seedUser,
  setReputation,
  signIn,
  slotFor,
  unmetCriterion,
  watchPage,
} from "./fixtures";
import { problems } from "./screen-problems";
import { signInAsBidder, startedProject } from "./stateful-screens";
import { expect, resetLimits, test } from "./test";

const FIRST = "Requirements & design";
const LAST = "Testing & launch";
const ORDER = "Loyalty points";
const CLAIM =
  "The third round still has the same broken menu totals, and two agreed screens are missing from the design.";
const APPEAL =
  "The decision overlooked that two of the agreed screens were never delivered in any round.";

function card(page: Page, name: string): Locator {
  return page.locator("[id^='milestone-']").filter({ has: page.getByRole("heading", { name, exact: true }) });
} // prettier-ignore

/** Layout, axe and CSP on the open screen; then the per-user counters are cleared, as a11y.spec
 * does, because each width reloads the screen's data and one user walks through many screens. */
async function noProblems(page: Page): Promise<void> {
  expect(await problems(page)).toEqual([]);
  await resetLimits(page.request);
}

async function newPage(browser: Browser, baseURL: string): Promise<Page> {
  const page = await (await browser.newContext({ baseURL, ignoreHTTPSErrors: true })).newPage();
  await page.setViewportSize({ width: 1440, height: 900 });
  return page;
}

async function me(page: Page): Promise<string> {
  return ((await (await page.request.get("/api/v1/me")).json()) as { id: string }).id;
}

/** The parts of a decision record every decision and appeal needs, the text from a template. */
async function record(page: Page, panel: Locator, against: string): Promise<void> {
  const checks = panel.getByRole("group", { name: "I have reviewed" }).getByRole("checkbox");
  await expect(checks).toHaveCount(9);
  for (const box of await checks.all()) await box.click();
  for (const label of [/Records this rests on/, /Policy sections/]) {
    await panel.getByRole("combobox", { name: label }).click();
    await page.getByRole("option").first().click();
  }
  await panel.getByRole("combobox", { name: /template/ }).click();
  await page.getByRole("option", { name: /Payment dispute, client responsible/ }).click();
  await expect(panel.getByRole("textbox", { name: /Findings/ })).toHaveValue(
    "The milestone met the documented acceptance criteria.",
  );
  await panel
    .getByRole("group", { name: "Who the finding is against" })
    .getByRole("radio", { name: against, exact: true })
    .click();
}

/** The server asks for a step-up; the six-digit code is entered and the same request goes again. */
async function confirmWithCode(page: Page, secret: string, path: RegExp): Promise<void> {
  await expect(page.getByText(/Confirm with the six-digit code/)).toBeVisible(LOAD);
  await page
    .getByRole("textbox", { name: /Digit 1|Authenticator code/ })
    .first()
    .click();
  await page.keyboard.type(await freshCode(page, secret, null));
  expect(
    await act(page, path, () => page.getByRole("button", { name: "Confirm and decide" }).click()),
  ).toBe(200);
}

test("Phase 14: a developer accepts the policies at sign-in, reads the client and the agreement, then bids @e2e", async ({
  page,
  baseURL,
}) => {
  test.setTimeout(90_000);
  const base = baseURL ?? "";
  await page.setViewportSize({ width: 1440, height: 900 });
  await apiSignIn(page, base, "CLIENT", "Rahim Uddin");
  const clientId = await me(page);
  const projectId = await createOrderingProject(page, base, { publish: true });
  await page.context().clearCookies();
  const dev = await seedUser(page.request, base, "DEVELOPER", "Tanvir Ahmed", {
    acceptPolicies: false,
  });
  await addSkillEvidence(page.request, base, dev.userId, "React", 0.8);
  await setReputation(page.request, base, dev.userId, 0.8, 0.78);
  const watch = await watchPage(page, new URL(base).origin);

  await signIn(page, dev.email, dev.password);
  await expect(page).toHaveURL(/\/policies\/accept/, LOAD);
  const bid = {
    slot_id: await slotFor(page.request, projectId, "React"),
    price_paisa: 2_600_000,
    days_needed: 18,
  };
  const sendBid = async () =>
    page.request.post(`/api/v1/projects/${projectId}/bids`, {
      headers: await csrfHeaders(page.request, base),
      data: bid,
    });
  const refused = await sendBid();
  expect(refused.status()).toBe(403);
  expect(((await refused.json()) as { error: { code: string } }).error.code).toBe(
    "POLICY_ACCEPTANCE_REQUIRED",
  );
  const policyBox = page.getByRole("checkbox", { name: /I have read and understood/ });
  await expect(policyBox).toBeDisabled(LOAD);
  await noProblems(page);
  await page.getByRole("button", { name: /Read the rights and dispute/ }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByText(/pending review by a qualified lawyer/).first()).toBeVisible(LOAD);
  await sheet.getByRole("button", { name: "Close" }).click();
  await policyBox.click();
  await page.getByRole("checkbox", { name: /I acknowledge/ }).click();
  expect(
    await act(page, /\/me\/policy-acceptances$/, () =>
      page.getByRole("button", { name: "Accept and continue" }).click(),
    ),
  ).toBe(200);
  await expect(page).not.toHaveURL(/\/policies\/accept/, LOAD);

  // Before bidding: the client's record (a new client) and the agreement on offer.
  await page.goto(`/clients/${clientId}`);
  await expect(page.getByText("New client").first()).toBeVisible(LOAD);
  await noProblems(page);
  await page.goto(`/projects/${projectId}/agreement`);
  await expect(page.getByRole("heading", { name: "Project agreement" })).toBeVisible(LOAD);
  await expect(page.getByText(FIRST).first()).toBeVisible(LOAD);
  await noProblems(page);
  const placed = await sendBid();
  expect(placed.status(), await placed.text()).toBe(201);
  expect(watch.consoleErrors).toEqual([]);
  expect(await watch.violations()).toEqual([]);
});

test("Phase 14: an admin drafts a policy update and previews it without publishing @e2e", async ({
  page,
  baseURL,
}) => {
  test.setTimeout(60_000);
  const base = baseURL ?? "";
  await page.setViewportSize({ width: 1440, height: 900 });
  await apiSignIn(page, base, "ADMIN", "Farzana Haque");
  type Row = { id: string; kind: string; status: string; current: boolean };
  const rows = async () =>
    ((await (await page.request.get("/api/v1/admin/policies")).json()) as { items: Row[] }).items;
  const currentBefore = (await rows()).filter((r) => r.current).map((r) => r.id);

  await page.goto("/admin/policies");
  await expect(
    page.getByRole("heading", { name: "Rights and dispute policy" }).first(),
  ).toBeVisible(LOAD);
  await noProblems(page);
  const draft = (await rows()).find((r) => r.kind === "RIGHTS_POLICY" && r.status === "DRAFT");
  if (draft) await page.goto(`/admin/policies/${draft.id}`);
  // The rights policy's card comes first, so its button is the first one.
  else await page.getByRole("button", { name: "Start a draft" }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: /\(draft\)/ })).toBeVisible(LOAD);

  const what = `Clearer steps for an appeal (${String(Date.now()).slice(-6)}).`;
  await page.getByLabel("What changed").fill(what);
  const saved = page.waitForResponse(
    (r) => /\/admin\/policies\/[^/]+$/.test(r.url()) && r.request().method() === "PATCH",
  );
  await page.getByRole("button", { name: "Save draft" }).click();
  expect((await saved).status()).toBe(200);
  await page.getByRole("tab", { name: "Preview" }).click();
  await expect(page.getByRole("tabpanel", { name: "Preview" }).getByRole("heading").first()).toBeVisible(LOAD); // prettier-ignore
  await noProblems(page);

  // Saved, never published: the versions in effect are the ones from before.
  const after = await rows();
  expect(after.find((r) => r.kind === "RIGHTS_POLICY" && r.status === "DRAFT")).toBeTruthy();
  expect(after.filter((r) => r.current).map((r) => r.id)).toEqual(currentBefore);
});

test("Phase 14: work under the agreement, a case decided and appealed, and a review answered @e2e", async ({
  page,
  baseURL,
  browser,
}) => {
  test.setTimeout(240_000);
  const base = baseURL ?? "";
  await page.setViewportSize({ width: 1440, height: 900 });
  const { projectId, bidders, lead } = await startedProject(page, base);
  const clientId = await me(page);
  const leadPage = await newPage(browser, base);
  await signInAsBidder(leadPage, base, bidders, lead);

  // The team accepted the agreement with their invitations (§25.5.2).
  await page.goto(`/w/${projectId}/agreement`);
  await expect(page.getByText("Accepted by everyone").first()).toBeVisible(LOAD);
  await noProblems(page);

  // 1. Changes citing the agreed criteria, until the included revisions are used (§25.5.3).
  const milestones = (await money(page, projectId)).milestones;
  const first = milestones.find((m) => m.name === FIRST);
  const last = milestones.find((m) => m.name === LAST);
  if (!first || !last) throw new Error("the ordering plan changed");
  const submit = async () =>
    String(
      (
        await post(leadPage, base, `/api/v1/milestones/${first.milestone_id}/submissions`, {
          description: "Requirements, wireframes and the menu design.",
        })
      )?.id,
    );
  await submit();
  await page.goto(`/w/${projectId}/milestones`);
  const firstCard = card(page, FIRST);
  await firstCard.getByRole("button", { name: "Request changes" }).click(LOAD);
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
  // The count shows while a round waits for review; between rounds the card says "1 revision."
  await expect(firstCard.getByText(/1 revision\./)).toBeVisible(LOAD);
  const second = await submit();
  await page.reload();
  await expect(firstCard.getByText("1 of 2 included revisions used.")).toBeVisible(LOAD);
  const criteria = await unmetCriterion(page, projectId, first.milestone_id);
  const again = {
    reason: "BUGS",
    comment: "The totals are still wrong.",
    unmet_criteria: criteria,
  };
  await post(page, base, `/api/v1/submissions/${second}/request-changes`, again);
  const third = await submit();
  await page.reload();
  await expect(page.getByText("No included revisions are left")).toBeVisible(LOAD);
  const over = await page.request.post(`/api/v1/submissions/${third}/request-changes`, {
    headers: await csrfHeaders(page.request, base),
    data: again,
  });
  expect(over.status()).toBe(409);
  await noProblems(page);

  // 2. A change order: its own price, proposed by the lead, approved and funded by the client.
  await post(leadPage, base, `/api/v1/projects/${projectId}/plan-changes`, {
    kind: "CHANGE_ORDER", milestone_id: last.milestone_id, name: ORDER, duration_days: 3,
    extra_paisa: 1_500_000, description: "A loyalty page the client asked for after the plan.",
    added_deliverables: ["A loyalty page"], added_criteria: ["Points add up per order."],
  }); // prettier-ignore
  await page.goto(`/w/${projectId}/plan-changes`);
  await page.getByRole("button", { name: "Approve change" }).click(LOAD);
  const confirm = page.getByRole("alertdialog");
  expect(
    await act(page, /\/approve$/, () => confirm.getByRole("button", { name: /Approve/ }).click()),
  ).toBe(200);
  await noProblems(page);
  await post(page, base, "/api/v1/wallet/deposit", { amount_paisa: 1_500_000 }, true);
  await page.goto(`/w/${projectId}/milestones`);
  await card(page, ORDER).getByRole("button", { name: "Fund escrow" }).click(LOAD);
  const fund = page.getByRole("dialog");
  expect(
    await act(page, /\/escrow\/fund$/, () => fund.getByRole("button", { name: /^Fund ৳/ }).click()),
  ).toBe(200);
  await expect(page.getByText("Escrow funded").first()).toBeVisible(LOAD);

  // 3. A Deliverable case: the lead's offer is declined and the case becomes formal (§25.6.3).
  const today = new Date().toISOString().slice(0, 10);
  const did = String(
    (await post(page, base, "/api/v1/disputes", {
      category: "MILESTONE_QUALITY", project_id: projectId, milestone_id: first.milestone_id,
      description: CLAIM, events: [{ date: today, text: "The third round had the same faults." }],
      requested_outcome: "REFUND",
    }))?.id,
  ); // prettier-ignore
  const terms = { outcome: { kind: "PARTIAL", release_bp: 5000 } };
  const shown = await post(leadPage, base, `/api/v1/disputes/${did}/offers/preview`, terms);
  await post(leadPage, base, `/api/v1/disputes/${did}/offers`, {
    ...terms,
    message: "Half now, and we fix the totals.",
    preview_hash: shown?.preview_hash,
  });
  await page.goto(`/disputes/${did}`);
  expect(
    await act(page, /\/decline$/, () => page.getByRole("button", { name: "Decline offer" }).click(LOAD)),
  ).toBe(200); // prettier-ignore
  await noProblems(page);
  await askForFormalCase(page);
  await page.getByRole("textbox", { name: /Your statement/ }).fill(CLAIM);
  expect(
    await act(page, /\/statements$/, () => page.getByRole("button", { name: "Add statement" }).click()),
  ).toBe(201); // prettier-ignore
  await post(leadPage, base, `/api/v1/disputes/${did}/statements`, {
    body: "Every agreed screen is in the submission; the totals were fixed in round two.",
  });

  // An admin takes it with the no-conflict statement and decides from a template (§25.6.4).
  const adminPage = await newPage(browser, base);
  const admin = await apiSignIn(adminPage, base, "ADMIN", "Farzana Haque");
  await adminPage.goto(`/admin/disputes/${did}`);
  await takeCase(adminPage);
  await adminPage.getByRole("button", { name: "Write the decision" }).click(LOAD);
  const decide = adminPage.getByRole("tabpanel", { name: "Decide" });
  await decide.getByRole("radio", { name: "Release the full payment" }).click();
  await record(adminPage, decide, "The client");
  expect(
    await act(adminPage, /\/decision\/preview$/, () =>
      decide.getByRole("button", { name: "Preview the effect" }).click(),
    ),
  ).toBe(200);
  expect(
    await act(adminPage, /\/decision$/, () => decide.getByRole("button", { name: "Decide" }).click()),
  ).toBe(403); // prettier-ignore
  await confirmWithCode(adminPage, admin.totpSecret ?? "", /\/decision$/);
  await expect(adminPage.getByText("Dispute decided").first()).toBeVisible(LOAD);
  await noProblems(adminPage);

  // The money waits for the appeal; the client appeals the outcome (§25.6.5, §25.7).
  expect((await money(page, projectId)).milestones.find((m) => m.name === FIRST)?.status).not.toBe("PAID"); // prettier-ignore
  await page.reload();
  await expect(page.getByText(/They are not courts/).first()).toBeVisible(LOAD);
  await page.getByRole("button", { name: "Appeal the decision" }).click();
  const appeal = page.getByRole("dialog");
  await appeal.getByRole("checkbox", { name: "The outcome" }).click();
  await appeal.getByRole("textbox", { name: /Why the decision should change/ }).fill(APPEAL);
  expect(
    await act(page, /\/appeals$/, () => appeal.getByRole("button", { name: "File appeal" }).click()),
  ).toBe(201); // prettier-ignore
  await noProblems(page);

  // A senior admin with no part in the case confirms; the held release runs once.
  const seniorPage = await newPage(browser, base);
  const senior = await apiSignIn(seniorPage, base, "ADMIN", "Kamal Uddin", { senior: true });
  await seniorPage.goto(`/admin/disputes/${did}`);
  await seniorPage.getByRole("button", { name: "Take this appeal" }).click(LOAD);
  const claim = seniorPage.getByRole("dialog");
  await claim.getByRole("checkbox").click();
  expect(
    await act(seniorPage, /\/claim$/, () =>
      claim.getByRole("button", { name: "Take this appeal" }).click(),
    ),
  ).toBe(200);
  await seniorPage.getByRole("button", { name: "Decide the appeal" }).click(LOAD);
  const review = seniorPage.getByRole("tabpanel", { name: "Decide appeal" });
  await review.getByRole("radio", { name: "Confirmed" }).click();
  await record(seniorPage, review, "The client");
  expect(
    await act(seniorPage, /\/decision$/, () =>
      review.getByRole("button", { name: "Decide appeal" }).click(),
    ),
  ).toBe(403);
  await confirmWithCode(seniorPage, senior.totpSecret ?? "", /\/decision$/);
  await expect(seniorPage.getByText("Appeal decided").first()).toBeVisible(LOAD);
  await noProblems(seniorPage);
  await expect(async () => {
    const done = (await money(page, projectId)).milestones.find((m) => m.name === FIRST);
    expect(done?.status).toBe("PAID");
  }).toPass({ timeout: 20_000 });

  // 4. The project ends; a developer reviews the client (v2) and the client answers (§25.3).
  await finishProject(page, base, projectId);
  const team = (await (await page.request.get(`/api/v1/projects/${projectId}/team`)).json()) as {
    members: { developer_id: string; developer_name: string }[];
  };
  const send = async (on: Page, kind: string, reviewee: string, scores: string[]) =>
    post(on, base, `/api/v1/projects/${projectId}/reviews`, {
      kind, reviewee_id: reviewee, overall: 4,
      scores: Object.fromEntries(scores.map((c) => [c, 4])),
      ...(kind === "DEV_TO_CLIENT"
        ? { would_work_again: true, comment: "Clear criteria, and the decision was explained." }
        : {}),
    }); // prettier-ignore
  for (const m of team.members) {
    await signInAsBidder(leadPage, base, bidders, m.developer_name);
    for (const mate of team.members.filter((x) => x.developer_id !== m.developer_id))
      await send(leadPage, "DEV_TO_DEV", mate.developer_id, ["collaboration", "reliability", "help"]); // prettier-ignore
    await send(leadPage, "DEV_TO_CLIENT", clientId, [
      "payment_reliability", "communication", "requirement_clarity", "fairness",
    ]); // prettier-ignore
  }
  for (const m of team.members)
    await send(page, "CLIENT_TO_DEV", m.developer_id, ["communication", "quality", "timeliness"]);
  await page.goto(`/clients/${clientId}`);
  await page.getByRole("button", { name: "Respond" }).first().click(LOAD);
  const answer = page.getByRole("dialog");
  await answer
    .getByRole("textbox", { name: /Your response/ })
    .fill("Thank you. We will write the criteria earlier next time.");
  expect(
    await act(page, /\/response$/, () =>
      answer.getByRole("button", { name: "Publish response" }).click(),
    ),
  ).toBe(201);
  await expect(page.getByText("Thank you. We will write the criteria earlier next time.").first()).toBeVisible(LOAD); // prettier-ignore
  await noProblems(page);
  for (const p of [leadPage, adminPage, seniorPage]) await p.context().close();
});
