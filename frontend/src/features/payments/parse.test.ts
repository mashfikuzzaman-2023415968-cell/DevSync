/** Typed amounts and shares become integers or are refused (D199). */
import { describe, expect, it } from "vitest";
import { floorDecimalPaisa, formatBp, parsePercentBp, parseTaka, shortDecimal } from "./parse";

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

  it("floors a decimal of paisa to whole paisa without a float", () => {
    expect(floorDecimalPaisa("75854.4670594269214085371475")).toBe(75854);
    expect(floorDecimalPaisa("20136.99")).toBe(20136);
    expect(floorDecimalPaisa("0")).toBe(0);
    expect(floorDecimalPaisa("120000")).toBe(120000);
    for (const bad of ["", "-1", "1e3", "x", "1.", ".5"]) expect(floorDecimalPaisa(bad)).toBeNull();
  });

  it("cuts long decimals for display", () => {
    expect(shortDecimal("0.4965853037")).toBe("0.4965");
    expect(shortDecimal("0.075")).toBe("0.075");
    expect(shortDecimal("0.2500")).toBe("0.25");
    expect(shortDecimal("1")).toBe("1");
    expect(shortDecimal("1.0")).toBe("1");
    expect(shortDecimal("-0.123456", 2)).toBe("-0.12");
    expect(shortDecimal("n/a")).toBe("n/a");
  });
});
