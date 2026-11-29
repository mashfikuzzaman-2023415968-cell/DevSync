/**
 * Parsing what people type into money and percentage fields (D199): integer paisa and basis
 * points only, never floats. "1,500.50" → 150050 paisa; "33.33" → 3333 bp. Anything else —
 * more than two decimals, a sign, an exponent, letters, an empty field — is refused (null), so
 * the form says what is wrong instead of rounding silently. Parsed by hand (no backtracking
 * regular expressions).
 */

const DIGITS = /^\d+$/;

function digits(text: string): boolean {
  return DIGITS.test(text);
}

/** "12", "1,500" or "1,00,000": the whole part, with commas between groups of 2–3 digits. */
function wholePart(text: string): string | null {
  if (!text.includes(",")) return digits(text) ? text : null;
  const groups = text.split(",");
  const [first = "", ...rest] = groups;
  if (!digits(first) || first.length > 3) return null;
  for (const g of rest) if (!digits(g) || g.length < 2 || g.length > 3) return null;
  return groups.join("");
}

/** Split "a.b" into a whole part and up to two decimals; null when malformed. */
function decimal(text: string): { whole: string; fraction: string } | null {
  const parts = text.split(".");
  if (parts.length > 2) return null;
  const [whole = "", fraction = ""] = parts;
  if (parts.length === 2 && (!digits(fraction) || fraction.length > 2)) return null;
  return { whole, fraction };
}

/** Taka with optional thousands separators (either grouping) and up to two decimals → paisa. */
export function parseTaka(text: string): number | null {
  let t = text.trim();
  if (t.startsWith("৳")) t = t.slice(1).trim();
  const d = decimal(t);
  if (!d) return null;
  const whole = wholePart(d.whole);
  if (whole === null) return null;
  const paisa = Number(whole) * 100 + Number(d.fraction.padEnd(2, "0"));
  return Number.isSafeInteger(paisa) ? paisa : null;
}

/** A percentage with up to two decimals, 0–100 → basis points (1 bp = 0.01 %). */
export function parsePercentBp(text: string): number | null {
  let t = text.trim();
  if (t.endsWith("%")) t = t.slice(0, -1).trim();
  const d = decimal(t);
  if (!d || !digits(d.whole) || d.whole.length > 3) return null;
  const bp = Number(d.whole) * 100 + Number(d.fraction.padEnd(2, "0"));
  return bp <= 10_000 ? bp : null;
}

/** Basis points as the field shows them: 3333 → "33.33", 5000 → "50". */
export function formatBp(bp: number): string {
  const whole = Math.trunc(bp / 100);
  const fraction = bp % 100;
  return fraction === 0 ? String(whole) : `${String(whole)}.${String(fraction).padStart(2, "0")}`;
}
