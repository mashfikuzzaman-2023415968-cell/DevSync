/** Typed amounts and shares become integers or are refused (D199). */
import { describe, expect, it } from "vitest";
import { formatBp, parsePercentBp, parseTaka } from "./parse";

describe("parseTaka", () => {
  it.each([
    ["1,500.50", 150_050],
    ["1500.5", 150_050],
    ["৳12,500", 1_250_000],
    ["1,00,000", 10_000_000], // Bangladeshi grouping
    ["0.01", 1],
    ["100", 10_000],
    [" 75 ", 7_500],
  ])("%s → %i paisa", (text, paisa) => {
    expect(parseTaka(text)).toBe(paisa);
  });

  it.each(["", "abc", "1.234", "-5", "+5", "1e3", "1,5", "12..5", "١٢٣", "1 000", "."])(
    "refuses %j",
    (text) => {
      expect(parseTaka(text)).toBeNull();
    },
  );
});

describe("parsePercentBp", () => {
  it.each([
    ["33.33", 3333],
    ["50", 5000],
    ["50 %", 5000],
    ["0", 0],
    ["100", 10_000],
    ["12.5", 1250],
  ])("%s → %i bp", (text, bp) => {
    expect(parsePercentBp(text)).toBe(bp);
  });

  it.each(["", "100.01", "101", "-1", "33.333", "1e2", "x"])("refuses %j", (text) => {
    expect(parsePercentBp(text)).toBeNull();
  });

  it("formats basis points back", () => {
    expect([formatBp(3333), formatBp(5000), formatBp(1250), formatBp(5)]).toEqual([
      "33.33",
      "50",
      "12.50",
      "0.05",
    ]);
  });
});
