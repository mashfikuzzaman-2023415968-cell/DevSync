/** Shared steps for the Phase 12 walkthroughs (demo-2.spec.ts): money reads, API calls, a fresh
 * TOTP code without sleeping (D288), a split objection on screen, the case made formal, an admin
 * who takes it and writes the decision record with step-up, and a party who accepts it (§25.6). */
import type { Page } from "@playwright/test";
import { csrfHeaders } from "./fixtures";
import { expect } from "./test";

export const LOAD = { timeout: 20_000 };

export interface Money {
  milestones: { milestone_id: string; name: string; status: string; payment_stage: string;
                submission: { id: string } | null }[];
} // prettier-ignore

export async function money(page: Page, projectId: string): Promise<Money> {
  return (await (await page.request.get(`/api/v1/projects/${projectId}/payments`)).json()) as Money;
}

export async function post(
  page: Page,
  base: string,
  path: string,
  data?: unknown,
  key = false,
): Promise<Record<string, unknown> | null> {
  const headers = {
    ...(await csrfHeaders(page.request, base)),
    ...(key ? { "Idempotency-Key": crypto.randomUUID() } : {}),
  };
  const r = await page.request.post(path, { headers, data });
  if (!r.ok()) throw new Error(`${path} → ${String(r.status())} ${await r.text()}`);
  return r.status() === 204 ? null : ((await r.json()) as Record<string, unknown>);
}

export async function act(page: Page, path: RegExp, click: () => Promise<void>): Promise<number> {
  const done = page.waitForResponse((r) => path.test(r.url()) && r.request().method() === "POST");
  await click();
  return (await done).status();
}

/** The next step's code, different from `used` (a code is single use, §14.4). */
export async function freshCode(page: Page, secret: string, used: string | null): Promise<string> {
  let code = "";
  await expect(async () => {
    const r = await page.request.get(`/api/v1/__test__/totp?secret=${secret}&offset=1`);
    code = ((await r.json()) as { code: string }).code;
    expect(code).not.toBe(used);
  }).toPass({ timeout: 45_000, intervals: [1_000] });
  return code;
}

export async function projectTitle(page: Page, projectId: string): Promise<string> {
  const team = (await (await page.request.get(`/api/v1/projects/${projectId}/team`)).json()) as {
    project_title: string;
  };
  return team.project_title;
}

/** The lead proposes the suggested split of `milestone` on the Payments tab. */
export async function proposeSplit(
  page: Page,
  projectId: string,
  milestone: string,
): Promise<void> {
  await page.goto(`/w/${projectId}/payments`);
  const panel = page.locator("[id^='payments-']").filter({ has: page.getByRole("heading", { name: milestone }) }); // prettier-ignore
  await panel.getByRole("button", { name: "Propose split" }).click(LOAD);
  const editor = page.getByRole("dialog");
  await editor.getByRole("button", { name: "Use the suggestion" }).click();
  expect(
    await act(page, /\/split$/, () =>
      editor.getByRole("button", { name: "Propose split" }).click(),
    ),
  ).toBe(200);
}

/** A member objects to the split on the Payments tab. */
export async function objectToSplit(
  page: Page,
  projectId: string,
  milestone: string,
): Promise<void> {
  await page.goto(`/w/${projectId}/payments`);
  const mine = page.locator("[id^='payments-']").filter({ has: page.getByRole("heading", { name: milestone }) }); // prettier-ignore
  await mine.getByRole("button", { name: "Object to split" }).click(LOAD);
  const dialog = page.getByRole("dialog");
  await dialog
    .getByRole("textbox")
    .fill("I wrote most of the requirements; this split gives me too little.");
  // The page refetches the split after the objection; let it settle before anyone navigates
  // (a `goto` that cancels those requests left Playwright's locators on the old document).
  const refetched = page.waitForResponse(
    (r) => r.request().method() === "GET" && /\/milestones\/[^/]+\/split$/.test(r.url()),
  );
  expect(
    await act(page, /\/object$/, () =>
      dialog.getByRole("button", { name: "Object to split" }).click(),
    ),
  ).toBe(200);
  await expect(dialog).toBeHidden(LOAD);
  await refetched;
}

/** A party ends direct resolution on the case page (§25.6.3 stage 1). */
export async function askForFormalCase(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Ask for a formal case" }).click(LOAD);
  const confirm = page.getByRole("alertdialog");
  expect(
    await act(page, /\/escalate$/, () =>
      confirm.getByRole("button", { name: "Ask for a formal case" }).click(),
    ),
  ).toBe(200);
  await expect(page.getByRole("button", { name: "Add statement" })).toBeVisible(LOAD);
}

/** An admin takes the case with the no-conflict statement (stage 3). */
export async function takeCase(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Take this case" }).click(LOAD);
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("checkbox").click();
  expect(
    await act(page, /\/claim$/, () =>
      dialog.getByRole("button", { name: "Take this case" }).click(),
    ),
  ).toBe(200);
  await expect(page.getByText("You are handling this case.")).toBeVisible(LOAD);
}

/** The decision record's tab on the case page. */
export function decisionPanel(page: Page) {
  return page.getByRole("tabpanel", { name: "Decide" });
}

/** The first entry of a list to search in, e.g. a policy section. */
async function pickFirst(page: Page, label: RegExp): Promise<void> {
  await decisionPanel(page).getByRole("combobox", { name: label }).click();
  await page.getByRole("option").first().click();
}

/** Fill in the whole record, preview and decide; the server asks for a step-up, the code is
 * entered and the retry sends the same Idempotency-Key. `outcome` chooses the result. */
export async function decideWithStepUp(
  page: Page,
  secret: string,
  explanation: string,
  {
    outcome,
    used = null,
  }: {
    outcome: (panel: ReturnType<typeof decisionPanel>) => Promise<void>;
    /** A code this admin already used. */
    used?: string | null;
  },
): Promise<void> {
  await page.getByRole("button", { name: "Write the decision" }).click(LOAD);
  const panel = decisionPanel(page);
  await outcome(panel);
  const checks = panel.getByRole("group", { name: "I have reviewed" }).getByRole("checkbox");
  await expect(checks).toHaveCount(9);
  for (const box of await checks.all()) await box.click();
  await pickFirst(page, /Records this rests on/);
  await pickFirst(page, /Policy sections/);
  await panel
    .getByRole("textbox", { name: /Findings/ })
    .fill("The board shows who did which part.");
  await panel.getByRole("radio", { name: "Nobody" }).click();
  await panel
    .getByRole("textbox", { name: /Summary/ })
    .fill("The result below follows the records.");
  await panel.getByRole("textbox", { name: /Explanation/ }).fill(explanation);
  expect(
    await act(page, /\/decision\/preview$/, () =>
      panel.getByRole("button", { name: "Preview the effect" }).click(),
    ),
  ).toBe(200);
  const decide = panel.getByRole("button", { name: "Decide" });
  await expect(decide).toBeEnabled(LOAD);
  expect(await act(page, /\/decision$/, () => decide.click())).toBe(403);
  await expect(page.getByText(/Confirm with the six-digit code/)).toBeVisible(LOAD);
  const code = await freshCode(page, secret, used);
  await page
    .getByRole("textbox", { name: /Digit 1|Authenticator code/ })
    .first()
    .click();
  await page.keyboard.type(code);
  expect(
    await act(page, /\/decision$/, () =>
      panel.getByRole("button", { name: "Confirm and decide" }).click(),
    ),
  ).toBe(200);
  await expect(page.getByText("Dispute decided").first()).toBeVisible(LOAD);
}

/** A party gives up the appeal on the case page (stage 4). */
export async function acceptDecision(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Accept the decision" }).click(LOAD);
  const confirm = page.getByRole("alertdialog");
  expect(
    await act(page, /\/accept-decision$/, () =>
      confirm.getByRole("button", { name: "Accept the decision" }).click(),
    ),
  ).toBe(200);
}

/** From the workspace the person is in, opens the Disputes tab as they would (the tab bar,
 * no reload), then the payment split case. A full `goto` right after the objection sometimes
 * left Playwright's locators on the previous document for 20 s or more in the E2E container,
 * while the page itself had rendered the case (PROGRESS, 5 Dec). */
export async function openSplitCaseFromWorkspace(page: Page): Promise<void> {
  await page
    .getByRole("navigation", { name: "Workspace" })
    .getByRole("link", { name: /^Disputes/ })
    .click(LOAD);
  await expect(page).toHaveURL(/\/disputes$/);
  await openSplitCase(page);
}

/** Opens the payment split case from a Disputes list (the workspace tab or client Disputes). */
export async function openSplitCase(page: Page): Promise<void> {
  await page
    .getByRole("link", { name: /^Open the payment split dispute/ })
    .first()
    .click(LOAD);
}

/** Takes the project to its review window through the test route one milestone per call: each
 * milestone is funded, submitted and approved through the real services, and one call for a
 * whole long project can outlast the 10 s route timeout on a busy test database. */
export async function finishProject(page: Page, base: string, projectId: string): Promise<void> {
  for (let i = 0; i < 20; i += 1) {
    const r = await post(page, base, `/api/v1/__test__/projects/${projectId}/review-window`, {
      rating: 5,
      milestones: 1,
    });
    if (r?.status === "REVIEW_WINDOW") return;
    expect(r?.status).toBe("IN_PROGRESS");
  }
  throw new Error("The project did not reach its review window in 20 milestones.");
}
