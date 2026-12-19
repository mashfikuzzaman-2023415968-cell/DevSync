import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { layoutProblems } from "./layout-checks";

async function settled(page: Page): Promise<void> {
  await page.waitForFunction(() =>
    document
      .getAnimations()
      .every(
        (a) => a.playState !== "running" || a.effect?.getComputedTiming().iterations === Infinity,
      ),
  );
}

/** Layout problems at three widths, and serious axe findings, on the screen that is open. */
export async function problems(page: Page): Promise<string[]> {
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
