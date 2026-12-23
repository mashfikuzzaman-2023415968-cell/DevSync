/** One vocabulary (D328): the words here are the backend's (`app/core/coding_labels.py`), with the
 * UI's curly apostrophes. */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  JUDGE_BUSY,
  languageName,
  limitsText,
  NO_POOL,
  RUN_GOING,
  SESSION,
  statusText,
  VERDICT,
  type CodingStatus,
} from "./labels";

const STATUSES: CodingStatus[] = [
  "IN_PROGRESS",
  "QUEUED",
  "RUNNING",
  "PASSED",
  "COMPILE_ERROR",
  "ERROR",
];
/** Python joins adjacent string literals, so the wrapped ones are joined here too. */
const words = readFileSync("../backend/app/core/coding_labels.py", "utf-8").replace(
  /"\s*\n\s*"/g,
  "",
);

describe("the coding vocabulary", () => {
  it.each([
    ...Object.values(VERDICT),
    ...Object.values(SESSION),
    ...STATUSES.map((s) => statusText(s, null, null)),
    "{n} of {m} tests passed",
    NO_POOL,
    RUN_GOING,
    JUDGE_BUSY,
  ])("is the backend’s: %s", (text) => {
    expect(words).toContain(`"${text.replaceAll("’", "'")}"`);
  });

  it("fills in the numbers, the limits and the languages", () => {
    expect(statusText("FAILED", 2, 3)).toBe("2 of 3 tests passed");
    expect(statusText("FAILED", null, null)).toBe("0 of 0 tests passed");
    expect(limitsText(2000, 131072)).toBe("2 s, 128 MB per test");
    expect(languageName(63)).toBe("Node.js 12");
    expect(languageName(1)).toBe("Unknown language");
  });
});
