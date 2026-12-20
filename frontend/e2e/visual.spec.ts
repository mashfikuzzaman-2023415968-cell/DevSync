/**
 * Visual baselines (spec §13.14 #2, §16.5 step 15): homepage, auth screens, the app shell and
 * the Phase 3 profile and challenge screens, the Phase 4 planning screens, the Phase 5 bid
 * sheet and client Bids screen (with its "Why?" panel), and the screens that need state
 * (verification, the admin's second factor, the timed test, a public profile and project),
 * light and dark, at 390, 768 and 1440 px. Rendered with reduced motion (final states, poster
 * instead of the live scene) and a fixed clock so they are stable.
 * Update with `make visual-update` (runs in the pinned Playwright image).
 */
import type { Page } from "@playwright/test";
import { expect, optionChosen, resetLimits, test } from "./test";
import {
  addRoleResult,
  addSkillEvidence,
  apiSignIn,
  createOrderingProject,
  qualifyFor,
  setReputation,
} from "./fixtures";
import { openScreen, STATEFUL_SCREENS } from "./stateful-screens";

const WIDTHS = [390, 768, 1440] as const;
const CODING_OVERVIEW = {
  skills: [
    { skill_id: "00000000-0000-4000-8000-000000000001", skill: "FastAPI", available: true,
      next_allowed_at: null, last_score: null, last_at: null },
    { skill_id: "00000000-0000-4000-8000-000000000002", skill: "Node.js", available: true,
      next_allowed_at: "2026-11-01T04:00:00Z", last_score: "0.833",
      last_at: "2026-10-02T04:00:00Z" },
    { skill_id: "00000000-0000-4000-8000-000000000003", skill: "React", available: false,
      next_allowed_at: null, last_score: null, last_at: null },
  ],
  practice: [
    { id: "00000000-0000-4000-8000-000000000004", title: "Sum of a list", skill: "FastAPI",
      language_id: 71 },
    { id: "00000000-0000-4000-8000-000000000005", title: "Reverse the words", skill: "Node.js",
      language_id: 63 },
  ],
  open_session: null,
  rules_version: 1,
}; // prettier-ignore
const FIXED_NOW = new Date("2026-10-12T04:00:00Z"); // 10:00 in Dhaka → "Good morning"

async function prepare(page: Page, scheme: "light" | "dark", width: number) {
  await page.clock.setFixedTime(FIXED_NOW);
  await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
  await page.setViewportSize({ width, height: 900 });
}

/** Text that differs on every run (a seeded account's email and phone, ids, times) gets a fixed
 * stand-in before the capture. Masking alone isn't enough: the mask follows the element, and an
 * address with one digit more — or digits of different widths — wraps or widens differently. */
const VOLATILE_STAND_IN = "volatile";

async function snap(page: Page, name: string, mask: string[] = []) {
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready);
  if (mask.includes("[data-volatile]")) {
    await page.locator("[data-volatile]").evaluateAll((els, text) => {
      for (const el of els) el.textContent = text;
    }, VOLATILE_STAND_IN);
  }
  await expect(page).toHaveScreenshot(`${name}.png`, {
    fullPage: true,
    animations: "disabled",
    caret: "hide",
    mask: [
      ...mask.map((m) => page.locator(m)),
      ...(mask.includes("[data-volatile]") ? [page.locator("[data-volatile-box]")] : []),
    ],
  });
}

for (const scheme of ["light", "dark"] as const) {
  for (const width of WIDTHS) {
    test(`public screens ${scheme} ${String(width)} @visual`, async ({ page }) => {
      await prepare(page, scheme, width);
      // Homepage: the first screen plus each section on its own. A full-page capture stretches the
      // viewport, which distorts the scroll-driven "How it works" section (sized in vh).
      await resetLimits(page.request);
      await page.goto("/");
      await page.waitForLoadState("networkidle");
      await page.evaluate(() => document.fonts.ready);
      await expect(page).toHaveScreenshot(`homepage-${scheme}-${String(width)}.png`, {
        animations: "disabled",
        mask: [page.locator("[data-volatile]")],
      });
      for (const section of [
        "#features",
        "#for-clients",
        "#fairness",
        "#research",
        "#faq",
        "footer",
      ]) {
        const el = page.locator(
          section === "#for-clients" ? "section[aria-labelledby=audience-title]" : section,
        );
        await el.scrollIntoViewIfNeeded();
        await expect(el).toHaveScreenshot(
          `homepage-${section.replace("#", "")}-${scheme}-${String(width)}.png`,
          {
            animations: "disabled",
            // The sticky navbar and back-to-top button float over sections depending on scroll.
            mask: [
              page.locator("main").locator("xpath=preceding-sibling::header"),
              page.getByRole("button", { name: "Back to top" }),
            ],
          },
        );
      }
      for (const [name, path] of [
        ["login", "/login"],
        ["register", "/register"],
        ["register-details", "/register?role=client"],
        ["forgot-password", "/forgot-password"],
        ["reset-password", "/reset-password?token=example"],
        // The live list grows with every run, so the pixel baseline is the page around an
        // empty result; the list with a card is covered by the stateful screen, axe and the
        // responsive matrix.
        ["public-projects-empty", "/projects?q=zzzz-no-such-project"],
        ["not-found", "/missing"],
      ] as const) {
        await resetLimits(page.request);
        await page.goto(path);
        await snap(page, `${name}-${scheme}-${String(width)}`);
      }
    });

    test(`app shell ${scheme} ${String(width)} @visual`, async ({ page, baseURL }) => {
      await prepare(page, scheme, width);
      await apiSignIn(page, baseURL ?? "", "DEVELOPER", "Nadia Rahman");
      await page.goto("/dev");
      await snap(page, `developer-home-${scheme}-${String(width)}`);
      await page.goto("/settings");
      // The email and the device list change on every run.
      await snap(page, `settings-${scheme}-${String(width)}`, ["[data-volatile]"]);
      // Coding E2E runs add an active "Brackets <tag>" skill each (e2e/coding.ts); hide them.
      await page.route("**/api/v1/skills", async (route) => {
        const answer = await route.fetch();
        const skills = (await answer.json()) as { name: string }[];
        await route.fulfill({
          response: answer,
          json: skills.filter((s) => !/^Brackets \d{7}$/.test(s.name)),
        });
      });
      await page.goto("/dev/profile");
      await page.getByLabel("Headline").waitFor();
      await snap(page, `developer-profile-${scheme}-${String(width)}`);
      // Earlier runs leave their own skills and challenges, so this baseline shows fixed ones.
      await page.route("**/api/v1/coding-challenges", (route) =>
        route.fulfill({ json: CODING_OVERVIEW }),
      );
      await page.goto("/dev/challenges");
      await page.getByRole("heading", { name: "React skill test" }).waitFor();
      await snap(page, `skill-challenges-${scheme}-${String(width)}`);
    });

    test(`client planning ${scheme} ${String(width)} @visual`, async ({ page, baseURL }) => {
      await prepare(page, scheme, width);
      await apiSignIn(page, baseURL ?? "", "CLIENT", "Rahim Uddin");
      await page.goto("/client/projects");
      await page.getByText("No projects yet").waitFor();
      await snap(page, `client-projects-empty-${scheme}-${String(width)}`);
      await page.goto("/client/projects/new");
      await page.getByLabel("Project title").waitFor();
      await snap(page, `create-project-${scheme}-${String(width)}`);
      const id = await createOrderingProject(page, baseURL ?? "");
      await page.goto(`/client/projects/${id}/plan`);
      // Phones open the plan as a list (D158), wider screens as a Gantt; wait for the view shown.
      await (
        width < 768
          ? page.getByText("Planned 6 Nov 2026 to 14 Nov 2026; can slip 4 days.")
          : page.getByLabel("Frontend: days 4–13, slack 4 days")
      ).waitFor();
      await snap(page, `project-plan-${scheme}-${String(width)}`);
    });

    test(`bidding ${scheme} ${String(width)} @visual`, async ({ page, browser, baseURL }) => {
      const base = baseURL ?? "";
      await prepare(page, scheme, width);
      await apiSignIn(page, base, "CLIENT", "Rahim Uddin");
      const id = await createOrderingProject(page, base, { publish: true });

      // Two developers bid in their own contexts: a newcomer with an 85% React test and an
      // experienced developer who is too slow for the deadline.
      for (const [name, skill, price, days, experienced] of [
        ["Nadia Rahman", "React", "18000", "20", false],
        ["Shakib Hasan", "Testing", "18000", "31", true],
      ] as const) {
        const ctx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: base });
        const dev = await ctx.newPage();
        const user = await apiSignIn(dev, base, "DEVELOPER", name);
        await addSkillEvidence(dev.request, base, user.userId, skill, 0.85);
        if (experienced) await setReputation(dev.request, base, user.userId, 0.56, 0.59);
        else await addRoleResult(dev.request, base, user.userId, id, skill, "pass");
        await dev.goto(`/dev/projects/${id}`);
        await dev.getByRole("combobox").click();
        await dev.getByRole("option", { name: skill }).first().click();
        await optionChosen(dev);
        await dev.getByLabel(/Your price/).fill(price);
        await dev.getByLabel(/Days you need/).fill(days);
        await dev.getByRole("button", { name: "Place sealed bid" }).click();
        await dev.getByText("Bid placed").first().waitFor();
        await ctx.close();
      }

      // The bid sheet with its live eligibility preview, for a third developer.
      const ctx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: base });
      const sheet = await ctx.newPage();
      await prepare(sheet, scheme, width);
      const third = await apiSignIn(sheet, base, "DEVELOPER", "Tanvir Ahmed");
      await qualifyFor(sheet.request, base, third.userId, id, "FastAPI");
      await sheet.goto(`/dev/projects/${id}`);
      await sheet.getByRole("combobox").click();
      await sheet.getByRole("option", { name: "FastAPI" }).first().click();
      await optionChosen(sheet);
      await sheet.getByLabel(/Your price/).fill("22000");
      await sheet.getByLabel(/Days you need/).fill("18");
      await sheet.getByText("You meet every requirement.").waitFor();
      // No focus ring: the Role select restores focus to itself a moment after it closes, so
      // which field shows a ring depends on timing.
      await sheet.evaluate(() => {
        (document.activeElement as HTMLElement | null)?.blur();
      });
      // The assessment's "counts until" date moves with the day the test runs.
      await snap(sheet, `bid-sheet-${scheme}-${String(width)}`, ["[data-volatile]"]);
      await ctx.close();

      await page.goto(`/client/projects/${id}/bids`);
      await page.getByText("Not enough eligible bids yet").waitFor();
      await snap(page, `client-bids-${scheme}-${String(width)}`, ["[data-volatile]"]);
      await page
        .getByRole("button", { name: "Why eligible: Nadia Rahman" })
        .filter({ visible: true })
        .click();
      await page.getByText("How the filter decided").waitFor();
      const panel = page.getByRole("dialog", { name: "Nadia Rahman" });
      await expect(panel).toHaveScreenshot(`why-panel-${scheme}-${String(width)}.png`, {
        animations: "disabled",
        mask: [panel.locator("[data-volatile]")],
      });
    });

    // One test per stateful screen (Phase 6, D100): the same screenshots under the same names,
    // but a slow screen fails on its own and by name instead of exhausting a shared budget.
    for (const screen of STATEFUL_SCREENS) {
      test(`${screen.name} ${scheme} ${String(width)} @visual`, async ({ page, baseURL }) => {
        test.setTimeout(90_000);
        // A preparation step navigates and may sign a different person in, so the clock, the
        // colour scheme and the viewport are set again just before the screenshot.
        const reach = await screen.prepare(page, baseURL ?? "");
        await prepare(page, scheme, width);
        await openScreen(page, reach);
        // Opening it is the check for a screen whose own content is drawn at random; a pixel
        // baseline would differ on every run (see `randomContent`).
        if (screen.randomContent) return;
        // Emails, ids, countdowns and "active 3 minutes ago" differ on every run.
        await snap(page, `${screen.name}-${scheme}-${String(width)}`, ["[data-volatile]"]);
      });
    }
  }
}
