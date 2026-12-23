/** Statements are split into text and fenced code and stay text; outputs are compared as the server
 * does (D313, D326). */
import { describe, expect, it } from "vitest";
import { DIFF_LINES, diffLines, splitStatement } from "./statement";

describe("splitStatement", () => {
  it("keeps paragraphs and turns fences into code", () => {
    expect(splitStatement("One\n\nTwo\r\n```py\nx = 1\n\n  y\n```\nThree")).toEqual([
      { kind: "text", text: "One\n\nTwo" },
      { kind: "code", text: "x = 1\n\n  y" },
      { kind: "text", text: "Three" },
    ]);
  });
  it("shows an unclosed fence as code and drops empty parts", () => {
    expect(splitStatement("```\na")).toEqual([{ kind: "code", text: "a" }]);
    expect(splitStatement("```\n```")).toEqual([]);
    expect(splitStatement("<b>x</b>")).toEqual([{ kind: "text", text: "<b>x</b>" }]);
  });
});

describe("diffLines", () => {
  it("ignores line ends, trailing spaces and blank lines at the end only", () => {
    expect(diffLines("a\nb\n", "a \r\nb\n\n").every((d) => d.same)).toBe(true);
    expect(diffLines("a\n", " a").map((d) => d.same)).toEqual([false]);
  });
  it("shows a missing or extra line, and stops at a limit", () => {
    expect(diffLines("a\nb", "a")[1]).toEqual({
      line: 2,
      expected: "b",
      actual: null,
      same: false,
    });
    expect(diffLines("", "x\n".repeat(500))).toHaveLength(DIFF_LINES);
  });
});
