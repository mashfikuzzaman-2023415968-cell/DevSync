/** Shared steps for the Phase 12 walkthroughs (demo-2.spec.ts): money reads, API calls, a fresh
 * TOTP code without sleeping (D288), a split objection on screen, and an admin's decision with
 * step-up on screen. */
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
  expect(
    await act(page, /\/object$/, () =>
      dialog.getByRole("button", { name: "Object to split" }).click(),
    ),
  ).toBe(200);
}

/** The case page's decision card. */
export function decisionCard(page: Page) {
  return page.locator("section, div").filter({ has: page.getByRole("heading", { name: "Decision" }) }).last(); // prettier-ignore
}

/** Preview and decide on the case page; the server asks for a step-up and the code is entered
 * (the retry sends the same Idempotency-Key). */
export async function decideWithStepUp(
  page: Page,
  secret: string,
  reason: string,
  before?: (card: ReturnType<typeof decisionCard>) => Promise<void>,
): Promise<void> {
  const card = decisionCard(page);
  if (before) await before(card);
  await card.getByRole("textbox", { name: /Reason/ }).fill(reason);
  expect(
    await act(page, /\/preview$/, () =>
      card.getByRole("button", { name: "Preview the effect" }).click(),
    ),
  ).toBe(200);
  expect(
    await act(page, /\/resolve$/, () => card.getByRole("button", { name: "Decide" }).click()),
  ).toBe(403);
  const code = await freshCode(page, secret, null);
  await page
    .getByRole("textbox", { name: /Digit 1/ })
    .first()
    .click();
  await page.keyboard.type(code);
  expect(
    await act(page, /\/resolve$/, () =>
      card.getByRole("button", { name: "Confirm and decide" }).click(),
    ),
  ).toBe(200);
  await expect(page.getByText("Dispute decided").first()).toBeVisible(LOAD);
}
